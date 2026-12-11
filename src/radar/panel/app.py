"""Panel local (fase 7): FastAPI + Jinja2, solo en 127.0.0.1 y con token.

Seguridad, porque el panel enseña datos personales:
- Solo escucha en 127.0.0.1 y rechaza peticiones con otra cabecera Host (evita que una web ajena
  llegue al panel cambiando su DNS a 127.0.0.1).
- Token aleatorio en la URL que imprime `radar panel`. La primera visita lo cambia por una cookie
  HttpOnly y SameSite=Strict y quita el token de la barra de direcciones.
- Los formularios (POST) se rechazan si vienen de otro origen; la cookie Strict tampoco viaja desde
  otra web.
- Solo lectura, salvo exclusiones, revisiones manuales, el estudio de redes, las webs encontradas a mano,
  exportar y el enriquecimiento de un lote (todo el pipeline; lo que gasta créditos, solo con su tope y la casilla
  de confirmación) (docs/04).
- La extensión de Instagram habla con /api/extension/... con su propio token en la cabecera Authorization
  (no la cookie): un navegador no la manda solo, así que otra web no puede usarla.

Los formularios se leen a mano (application/x-www-form-urlencoded), sin python-multipart: importar
exclusiones es pegar el CSV en un cuadro de texto.
"""

import json
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from radar import enriquecimiento
from radar.config import cargar_ficha, contacto, ruta_bd
from radar.db import conectar
from radar.errores import ErrorRadar
from radar.exclusion import TIPOS, anadir, importar_csv
from radar.verificadores import VERIFICADORES
from radar.panel import datos

CARPETA = Path(__file__).parent
API_EXTENSION = "/api/extension/"
MAX_JSON_EXTENSION = 1024 * 1024  # la página de la Biblioteca de anuncios (extensión de Meta) es larga
CARPETA_EXTENSION = CARPETA.parents[2] / "extension-instagram"
CARPETA_EXTENSION_MAPS = CARPETA.parents[2] / "extension-maps"
CARPETA_EXTENSION_META = CARPETA.parents[2] / "extension-meta"
FILAS_POR_PAGINA = 200  # empresas por página en la tabla del lote
COOKIE = "radar_panel"
MAX_FORMULARIO = 2 * 1024 * 1024  # 2 MB: de sobra para pegar un CSV de exclusiones
MAX_CSV = 30 * 1024 * 1024  # 30 MB: un CSV de empresas que se sube desde la página de lotes
GRUPOS = ("A", "B", "C", "descartada")
_ARCHIVO_CSV = re.compile(r"^[\w.-]+\.csv$")


def _igual(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _host(valor: str | None) -> str:
    """Nombre del host sin el puerto (admite [::1]:8765)."""
    if not valor:
        return ""
    return (urlsplit("//" + valor).hostname or "").lower()


def _volver(valor: str | None, defecto: str = "/") -> str:
    """Solo rutas del propio panel ("/..."), nunca otra web."""
    if valor and valor.startswith("/") and not valor.startswith("//") and "\\" not in valor:
        return valor
    return defecto


@contextmanager
def _bd():
    con = conectar(ruta_bd())
    try:
        yield con
    finally:
        con.close()


async def _formulario(request: Request) -> dict[str, str]:
    demasiado = ErrorRadar("El formulario es demasiado grande (máximo 2 MB)")
    longitud = request.headers.get("content-length", "")
    if longitud.isdigit() and int(longitud) > MAX_FORMULARIO:
        raise demasiado
    cuerpo = bytearray()
    async for trozo in request.stream():
        cuerpo += trozo
        if len(cuerpo) > MAX_FORMULARIO:
            raise demasiado
    cuerpo = bytes(cuerpo)
    campos = parse_qs(cuerpo.decode("utf-8", "replace"), keep_blank_values=True)
    return {k: v[-1] for k, v in campos.items()}


def numero_es(valor, decimales: int = 0) -> str:
    """1234.5 → "1.234,5" (sin decimales a cero); "—" si no hay dato."""
    if valor is None:
        return "—"
    from radar.instagram_metricas import _num

    return _num(float(valor), decimales)


def crear_app(token: str, hosts: tuple[str, ...] = ("127.0.0.1", "localhost"), automatico: bool = False) -> FastAPI:
    """El panel. Con `automatico`, arranca también el modo automático (src/radar/automatico.py): solo `radar panel`;
    las pruebas no lo arrancan."""
    app = FastAPI(title="Radar", docs_url=None, redoc_url=None, openapi_url=None)
    if automatico:
        from radar.automatico import motor

        motor().arrancar()
    plantillas = Jinja2Templates(directory=str(CARPETA / "templates"))
    plantillas.env.filters["num"] = numero_es
    plantillas.env.filters["enlace"] = lambda url: datos.enlace_seguro(url) or "#"
    app.mount("/static", StaticFiles(directory=str(CARPETA / "static")), name="static")
    avisos: dict[str, tuple[str, str]] = {}  # id → (tipo, texto): mensajes tras un formulario

    def avisar(url: str, texto: str, tipo: str = "ok") -> RedirectResponse:
        clave = secrets.token_urlsafe(8)
        if len(avisos) > 100:
            avisos.clear()
        avisos[clave] = (tipo, texto)
        return RedirectResponse(url + ("&" if "?" in url else "?") + f"aviso={clave}", status_code=303)

    def pagina(request: Request, plantilla: str, **contexto) -> HTMLResponse:
        aviso = avisos.pop(request.query_params.get("aviso", ""), None)
        return plantillas.TemplateResponse(request, plantilla, {"aviso": aviso, **contexto})

    @app.middleware("http")
    async def proteger(request: Request, call_next):
        if _host(request.headers.get("host")) not in hosts:
            return PlainTextResponse("Host no permitido.", status_code=400)
        if request.url.path.startswith(API_EXTENSION):
            from radar.instagram_extension import token as token_extension

            cabecera = request.headers.get("authorization", "")
            if not cabecera.startswith("Bearer ") or not _igual(cabecera[7:].strip(), token_extension()):
                return JSONResponse({"error": "Token de la extensión no válido: cópialo de la página Extensión"
                                              " del panel."}, status_code=401)
            respuesta = await call_next(request)
            respuesta.headers.setdefault("Cache-Control", "no-store")
            respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
            return respuesta
        t = request.query_params.get("t")
        if t is not None and _igual(t, token):
            # El token pasa a una cookie y desaparece de la URL (y del historial).
            destino = request.url.path
            consulta = request.url.remove_query_params("t").query
            if consulta:
                destino += "?" + consulta
            respuesta = RedirectResponse(destino, status_code=303)
            respuesta.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")
            return respuesta
        if not _igual(request.cookies.get(COOKIE, ""), token):
            return PlainTextResponse(
                "Acceso no autorizado. Abre Radar con doble clic en «Abrir Radar.bat» (o la dirección que muestra `radar panel`)"
                " (lleva el token).", status_code=403)
        if request.method not in ("GET", "HEAD"):
            # El origen tiene que ser exactamente este panel (host y puerto): otra web servida en
            # 127.0.0.1 con otro puerto cuenta como "mismo sitio" para la cookie, pero no pasa de aquí.
            origen = request.headers.get("origin")
            if origen and urlsplit(origen).netloc.lower() != (request.headers.get("host") or "").lower():
                return PlainTextResponse("Origen no permitido.", status_code=403)
        respuesta = await call_next(request)
        respuesta.headers.setdefault("Cache-Control", "no-store")
        respuesta.headers.setdefault("X-Frame-Options", "DENY")
        # same-origin y no no-referrer: con no-referrer el navegador manda "Origin: null" en los formularios
        # del propio panel y la comprobación de origen los rechazaría. A otras webs no se manda nada.
        respuesta.headers.setdefault("Referrer-Policy", "same-origin")
        respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
        return respuesta

    @app.exception_handler(ErrorRadar)
    async def error_radar(request: Request, error: ErrorRadar):
        return plantillas.TemplateResponse(request, "error.html", {"aviso": None, "error": str(error)},
                                           status_code=404 if "No existe" in str(error) else 400)

    # 1. Lotes -------------------------------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def ver_lotes(request: Request):
        from radar.config import carpeta_clientes

        clientes = sorted(r.stem for r in carpeta_clientes().glob("*.yaml"))
        with _bd() as con:
            return pagina(request, "lotes.html", lotes=datos.lotes(con), clientes=clientes, seccion="lotes")

    @app.post("/lotes/importar")
    async def importar_lote(request: Request, cliente: str = "", lote: str = "", archivo: str = ""):
        """El CSV llega tal cual en el cuerpo (lo manda la página con fetch): así se detectan su codificación y su
        separador igual que con `radar importar`. Se escribe en datos/importados/, se importa y se borra: no queda
        ninguna copia (podría tener datos de personas que «Borrar a una persona» no limpiaría)."""
        longitud = request.headers.get("content-length", "")
        if longitud.isdigit() and int(longitud) > MAX_CSV:
            return JSONResponse({"error": "El archivo es demasiado grande (máximo 30 MB)"}, status_code=413)
        cuerpo = bytearray()
        async for trozo in request.stream():
            cuerpo += trozo
            if len(cuerpo) > MAX_CSV:
                return JSONResponse({"error": "El archivo es demasiado grande (máximo 30 MB)"}, status_code=413)
        return await run_in_threadpool(_importar_lote, bytes(cuerpo), cliente, lote, archivo)

    def _importar_lote(cuerpo: bytes, cliente: str, lote: str, archivo: str):

        from radar.config import carpeta_datos, cargar_ficha
        from radar.importar import importar_csv

        lote = " ".join(lote.split())
        try:
            if not cuerpo.strip():
                raise ErrorRadar("El archivo está vacío")
            if not lote or len(lote) > 60:
                raise ErrorRadar("Pon un nombre al lote (como mucho 60 letras)")
            if cargar_ficha(cliente) is None:
                raise ErrorRadar(f"No existe la ficha del cliente «{cliente}» en clientes/")
            carpeta = carpeta_datos() / "importados"
            carpeta.mkdir(parents=True, exist_ok=True)
            base = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(archivo or "lote.csv").name).strip("-.") or "lote"
            ruta = carpeta / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{base[:80]}"
            if ruta.suffix.lower() != ".csv":
                ruta = ruta.with_name(ruta.name + ".csv")
            ruta.write_bytes(cuerpo)
            try:
                with _bd() as con:
                    r = importar_csv(con, ruta, cliente.strip().lower(), lote)
                    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = ?", (r.lote,)).fetchone()[0]
            finally:
                ruta.unlink(missing_ok=True)
        except ErrorRadar as error:
            return JSONResponse({"error": str(error)}, status_code=400)
        texto = (f"Lote «{r.lote}»: {r.filas} filas · {r.empresas_con_web} con web ({r.empresas_nuevas} nuevas,"
                 f" {r.empresas_reutilizadas} ya conocidas) · {r.sin_web} sin web · {r.excluidas} excluidas"
                 f" · {r.duplicadas_en_archivo} repetidas en el archivo"
                 + (f" · {r.ya_en_lote} ya estaban en el lote" if r.ya_en_lote else "")
                 + ". Ahora pásale el enriquecimiento.")
        return {"ok": True, "destino": avisar(f"/lotes/{lote_id}", texto).headers["location"]}

    # 2. Empresas del lote ------------------------------------------------------------------------
    @app.get("/lotes/{lote_id}", response_class=HTMLResponse)
    def ver_lote(request: Request, lote_id: int, grupo: list[str] = Query([]), senal: list[str] = Query([]),
                 email: list[str] = Query([]), municipio: list[str] = Query([]), servicio: list[str] = Query([]),
                 provincia: list[str] = Query([]), zona: str = "", tipo: list[str] = Query([]),
                 contacto: list[str] = Query([]), plantilla: list[str] = Query([]), senal_modo: str = "alguna",
                 buscar: str = "", pagina_tabla: int = Query(1, alias="pagina")):
        # Cada filtro puede llevar varios valores (?grupo=A&grupo=B): basta con uno; entre filtros, todos.
        elegidos = {"grupo": grupo, "senal": senal, "email": email, "municipio": municipio, "servicio": servicio,
                    "provincia": provincia, "tipo": tipo, "contacto": contacto, "plantilla": plantilla}
        elegidos = {k: datos.valores(v) for k, v in elegidos.items()}
        senal_modo = senal_modo if senal_modo in datos.MODOS_SENAL else "alguna"
        with _bd() as con:
            tabla = datos.tabla_lote(con, lote_id, zona=zona, senal_modo=senal_modo, buscar=buscar, **elegidos)
            metricas = datos.metricas_lote(con, tabla)
        # La tabla se enseña por páginas: con miles de empresas, la página entera pesa decenas de MB y el navegador no
        # deja usar los filtros hasta leerla toda. Métricas, mapa y filtros cuentan todas las del filtro.
        paginas = max(1, -(-len(tabla.filas) // FILAS_POR_PAGINA))
        pagina_tabla = min(max(1, pagina_tabla), paginas)
        sin_pagina = "&".join(p for p in request.url.query.split("&") if p and not p.startswith("pagina="))
        return pagina(request, "lote.html", t=tabla, seccion="lotes",
                      desde=(pagina_tabla - 1) * FILAS_POR_PAGINA, por_pagina=FILAS_POR_PAGINA,
                      pagina_tabla=pagina_tabla, paginas=paginas, consulta_sin_pagina=sin_pagina, grupos=GRUPOS, estados=datos.ESTADOS_EMAIL,
                      mapa=datos.datos_mapa(tabla), metricas=metricas, consulta=request.url.query, contactos=datos.CONTACTOS, opciones=datos.opciones_filtros(tabla),
                      filtro=elegidos | {"zona": zona if tabla.zona else "", "senal_modo": senal_modo,
                                         "buscar": buscar.strip()})

    # 3. Ficha de empresa -------------------------------------------------------------------------
    @app.get("/empresas/{empresa_id}", response_class=HTMLResponse)
    def ver_empresa(request: Request, empresa_id: int, lote: str = ""):
        with _bd() as con:
            ficha = datos.ficha_empresa(con, empresa_id, int(lote) if lote.isdigit() else None)
        return pagina(request, "empresa.html", f=ficha, seccion="lotes")

    @app.post("/empresas/{empresa_id}/revision")
    async def guardar_revision(request: Request, empresa_id: int):
        campos = await _formulario(request)
        return await run_in_threadpool(_guardar_revision, empresa_id, campos)

    def _guardar_revision(empresa_id: int, campos: dict[str, str]):
        volver = f"/empresas/{empresa_id}"
        lote = campos.get("lote", "")
        with _bd() as con:
            fila = con.execute("SELECT l.id, l.cliente FROM lote_empresas le JOIN lotes l ON l.id = le.lote_id"
                               " WHERE le.empresa_id = ? ORDER BY (CAST(l.id AS TEXT) = ?) DESC, l.creado_en DESC,"
                               " l.id DESC LIMIT 1", (empresa_id, lote)).fetchone()
            if fila is not None:
                volver += f"?lote={fila['id']}"
            try:
                datos.revisar(con, empresa_id, campos.get("campo", ""), campos.get("valor", ""),
                              campos.get("nota", ""), datos.campos_revision(cargar_ficha(fila["cliente"]) if fila else None))
            except ErrorRadar as error:
                return avisar(volver, str(error), "error")
        return avisar(volver, "Revisión guardada. El grupo ya la tiene en cuenta.")

    # Extensión de Instagram -----------------------------------------------------------------------
    @app.get("/extension", response_class=HTMLResponse)
    def ver_extension(request: Request):
        from radar.instagram_extension import token as token_extension

        with _bd() as con:
            return pagina(request, "extension.html", token=token_extension(), carpeta=str(CARPETA_EXTENSION),
                          lotes=datos.lotes(con), panel=str(request.base_url).rstrip("/"), seccion="extension",
                          ext=_estado_extension("instagram"))

    estado_extensiones: dict[str, dict] = {}  # lo último que contó cada extensión (se pierde al cerrar el panel)

    @app.post(API_EXTENSION + "estado")
    async def extension_estado(request: Request):
        leido = await _json_extension(request)
        if isinstance(leido, JSONResponse):
            return leido
        nombre = leido.get("extension")
        if nombre not in ("instagram", "maps", "meta"):
            return JSONResponse({"error": "Extensión desconocida"}, status_code=400)

        def entero(clave: str) -> int:
            valor = leido.get(clave)
            return valor if isinstance(valor, int) and not isinstance(valor, bool) and 0 <= valor < 10**7 else 0

        def texto(valor, maximo: int = 300) -> str:
            return " ".join(valor.split())[:maximo] if isinstance(valor, str) else ""

        registro = leido.get("registro") if isinstance(leido.get("registro"), list) else []
        estado_extensiones[nombre] = {
            "corriendo": leido.get("corriendo") is True, "indice": entero("indice"), "total": entero("total"),
            "hechos": entero("hechos"), "errores": entero("errores"), "aviso": texto(leido.get("aviso")),
            "reanuda": texto(leido.get("reanuda"), 40),
            "registro": [texto(r) for r in registro[:8] if isinstance(r, str)],
            "visto": datetime.now().strftime("%H:%M:%S"), "visto_ts": time.time()}
        return {"ok": True}

    def _estado_extension(nombre: str) -> dict | None:
        e = estado_extensiones.get(nombre)
        if e is None:
            return None
        minutos = int((time.time() - e["visto_ts"]) // 60)
        # Si lleva más de 5 minutos sin contar nada mientras «corría», Chrome se cerró o la extensión se paró.
        return {**e, "minutos": minutos, "callada": e["corriendo"] and minutos >= 5}

    @app.get(API_EXTENSION + "orden")
    def extension_orden():
        """Lo que preguntan las extensiones cada minuto: si hay modo automático y con qué lote."""
        from radar.automatico import orden

        with _bd() as con:
            return orden(con)

    @app.get(API_EXTENSION + "lotes")
    def extension_lotes():
        with _bd() as con:
            return {"lotes": [{"id": f["id"], "nombre": f["nombre"]}
                              for f in con.execute("SELECT id, nombre FROM lotes ORDER BY creado_en DESC, id DESC")]}

    @app.get(API_EXTENSION + "cola")
    def extension_cola(lote: int):
        from radar.instagram_extension import tareas

        with _bd() as con:
            datos.lote_por_id(con, lote)
            return {"lote": lote, "perfiles": tareas(con, lote)}

    @app.post(API_EXTENSION + "instagram")
    async def extension_guardar(request: Request):
        longitud = request.headers.get("content-length", "")
        cuerpo = await request.body()
        if (longitud.isdigit() and int(longitud) > MAX_JSON_EXTENSION) or len(cuerpo) > MAX_JSON_EXTENSION:
            return JSONResponse({"error": "Demasiados datos"}, status_code=413)
        try:
            leido = json.loads(cuerpo)
            empresa_id, usuario = int(leido["empresa_id"]), str(leido["usuario"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "JSON no válido"}, status_code=400)
        return await run_in_threadpool(_extension_guardar, empresa_id, usuario, leido)

    @app.post(API_EXTENSION + "instagram/busqueda")
    async def extension_busqueda(request: Request):
        cuerpo = await request.body()
        if len(cuerpo) > MAX_JSON_EXTENSION:
            return JSONResponse({"error": "Demasiados datos"}, status_code=413)
        try:
            leido = json.loads(cuerpo)
            empresa_id = int(leido["empresa_id"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "JSON no válido"}, status_code=400)
        return await run_in_threadpool(_extension_busqueda, empresa_id, leido)

    def _extension_busqueda(empresa_id: int, leido: dict):
        from radar.instagram_busqueda import guardar_busqueda

        try:
            with _bd() as con:
                resumen, leer = guardar_busqueda(con, empresa_id, leido)
                # Cuántas encajaron: la extensión solo busca el nombre de la web si no encajó ninguna.
                encajan = con.execute("SELECT encajan FROM instagram_busquedas WHERE empresa_id = ?"
                                      " ORDER BY id DESC LIMIT 1", (empresa_id,)).fetchone()[0]
                return {"ok": True, "resumen": resumen, "leer": leer, "encajan": encajan}
        except ErrorRadar as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    def _extension_guardar(empresa_id: int, usuario: str, leido: dict):
        from radar.instagram_extension import guardar

        try:
            with _bd() as con:
                return {"ok": True, "resumen": guardar(con, empresa_id, usuario, leido)}
        except ErrorRadar as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    # Extensión de Meta (docs/05; src/radar/meta_extension.py) -------------------------------------
    @app.get(API_EXTENSION + "meta/siguiente")
    def extension_meta_siguiente(lote: int):
        from radar.anuncios_meta import pendientes
        from radar.meta_extension import siguiente

        with _bd() as con:
            datos.lote_por_id(con, lote)
            return {"lote": lote, "tarea": siguiente(con, lote), "quedan": len(pendientes(con, lote))}

    @app.post(API_EXTENSION + "meta/busqueda")
    async def extension_meta_busqueda(request: Request):
        return await _extension_meta(request, "busqueda")

    @app.post(API_EXTENSION + "meta/cifras")
    async def extension_meta_cifras(request: Request):
        return await _extension_meta(request, "cifras")

    async def _extension_meta(request: Request, tipo: str):
        leido = await _json_extension(request)
        if isinstance(leido, JSONResponse):
            return leido
        try:
            empresa_id = int(leido["empresa_id"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "JSON no válido"}, status_code=400)

        def guardar_meta():
            from radar import meta_extension

            try:
                with _bd() as con:
                    if tipo == "cifras":
                        return {"ok": True, "resumen": meta_extension.cifras(con, empresa_id, leido)}
                    return {"ok": True, **meta_extension.busqueda(con, empresa_id, leido)}
            except ErrorRadar as error:
                return JSONResponse({"error": str(error)}, status_code=400)

        return await run_in_threadpool(guardar_meta)

    # Extensión de Google Maps (docs/05; src/radar/maps.py) ---------------------------------------
    @app.get(API_EXTENSION + "maps/cola")
    def extension_maps_cola(lote: int | None = None):
        from radar.automatico import orden
        from radar.maps import tareas as tareas_maps

        with _bd() as con:
            if lote is not None:
                datos.lote_por_id(con, lote)
            # Con el modo automático encendido para ese lote, primero se barre la zona y después sus fichas.
            primero = orden(con)["lote"] == lote and lote is not None
            return {"lote": lote, "tareas": tareas_maps(con, lote, busquedas_primero=primero)}

    async def _json_extension(request: Request) -> dict | JSONResponse:
        longitud = request.headers.get("content-length", "")
        cuerpo = await request.body()
        if (longitud.isdigit() and int(longitud) > MAX_JSON_EXTENSION) or len(cuerpo) > MAX_JSON_EXTENSION:
            return JSONResponse({"error": "Demasiados datos"}, status_code=413)
        try:
            leido = json.loads(cuerpo)
        except ValueError:
            return JSONResponse({"error": "JSON no válido"}, status_code=400)
        return leido if isinstance(leido, dict) else JSONResponse({"error": "JSON no válido"}, status_code=400)

    @app.post(API_EXTENSION + "maps/ficha")
    async def extension_maps_ficha(request: Request):
        leido = await _json_extension(request)
        if isinstance(leido, JSONResponse):
            return leido
        try:
            empresa_id = int(leido["empresa_id"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "JSON no válido"}, status_code=400)
        return await run_in_threadpool(_extension_maps, "ficha", empresa_id, leido)

    @app.post(API_EXTENSION + "maps/busqueda")
    async def extension_maps_busqueda(request: Request):
        leido = await _json_extension(request)
        if isinstance(leido, JSONResponse):
            return leido
        try:
            busqueda_id = int(leido["busqueda_id"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "JSON no válido"}, status_code=400)
        return await run_in_threadpool(_extension_maps, "busqueda", busqueda_id, leido)

    def _extension_maps(tipo: str, ident: int, leido: dict):
        from radar.maps import guardar_busqueda as guardar_busqueda_maps, guardar_ficha

        try:
            with _bd() as con:
                guardar = guardar_ficha if tipo == "ficha" else guardar_busqueda_maps
                return {"ok": True, "resumen": guardar(con, ident, leido)}
        except ErrorRadar as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    @app.get("/maps", response_class=HTMLResponse)
    def ver_maps(request: Request):
        from radar.config import carpeta_clientes
        from radar.maps import resumen as resumen_maps

        from radar.instagram_extension import token as token_extension

        clientes = sorted(r.stem for r in carpeta_clientes().glob("*.yaml"))
        with _bd() as con:
            return pagina(request, "maps.html", r=resumen_maps(con), clientes=clientes, lotes=datos.lotes(con),
                          token=token_extension(), carpeta=str(CARPETA_EXTENSION_MAPS),
                          panel=str(request.base_url).rstrip("/"), seccion="maps", ext=_estado_extension("maps"))

    @app.post("/maps/busquedas")
    async def crear_busquedas_maps(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_crear_busquedas_maps, campos)

    def _crear_busquedas_maps(campos: dict[str, str]):
        from radar.maps import crear_busquedas

        try:
            radio, paso = float(campos.get("radio", "").replace(",", ".")), float(campos.get("paso", "").replace(",", "."))
        except ValueError:
            return avisar("/maps", "El radio y la separación tienen que ser números (en km).", "error")
        consultas = re.split(r"[\r\n,;]+", campos.get("tipos", ""))
        with _bd() as con:
            try:
                nuevas, ya, ciudad = crear_busquedas(con, consultas, campos.get("ciudad", ""),
                                                     campos.get("provincia", "").strip() or None, radio, paso)
            except ErrorRadar as error:
                return avisar("/maps", str(error), "error")
        return avisar("/maps", f"{nuevas} búsquedas preparadas en {ciudad}" + (f" ({ya} ya estaban)" if ya else "")
                      + ". Abre la extensión de Maps y pulsa Empezar.")

    @app.post("/maps/busquedas/quitar")
    async def quitar_busquedas_maps(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_quitar_busquedas_maps, campos)

    def _quitar_busquedas_maps(campos: dict[str, str]):
        with _bd() as con, con:
            quitadas = con.execute("DELETE FROM maps_busquedas WHERE estado = 'pendiente' AND consulta = ?"
                                   " AND ciudad = ?", (campos.get("consulta", ""), campos.get("ciudad", ""))).rowcount
        return avisar("/maps", f"{quitadas} búsquedas pendientes quitadas. Lo ya encontrado sigue en la base.")

    @app.get("/maps/nuevos.csv")
    def descargar_nuevos_maps(consulta: str | None = None, ciudad: str | None = None):
        from radar.maps import csv_de, negocios_nuevos

        with _bd() as con:
            texto = csv_de(negocios_nuevos(con, consulta or None, ciudad or None))
        return PlainTextResponse("﻿" + texto, media_type="text/csv; charset=utf-8",  # BOM: Excel lee bien las tildes
                                 headers={"Content-Disposition": 'attachment; filename="negocios_nuevos_maps.csv"'})

    @app.post("/maps/lote")
    async def crear_lote_maps(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_crear_lote_maps, campos)

    def _crear_lote_maps(campos: dict[str, str]):
        from radar.maps import crear_lote

        with _bd() as con:
            try:
                r, ruta = crear_lote(con, campos.get("nombre", ""), campos.get("cliente", ""),
                                     campos.get("consulta") or None, campos.get("ciudad") or None)
                lote_id = con.execute("SELECT id FROM lotes WHERE nombre = ?", (r.lote,)).fetchone()[0]
            except ErrorRadar as error:
                return avisar("/maps", str(error), "error")
        return avisar(f"/lotes/{lote_id}", f"Lote «{r.lote}»: {r.empresas_nuevas} empresas nuevas, {r.sin_web} sin web,"
                      f" {r.empresas_reutilizadas} que ya estaban en Radar. El CSV está en {ruta.as_posix()}."
                      " Ahora pásale el enriquecimiento.")

    # Herramientas: índice del BORME y derecho de supresión (lo que antes solo se hacía con comandos) -----
    @app.get("/herramientas", response_class=HTMLResponse)
    def ver_herramientas(request: Request):
        from radar import tarea_borme
        from radar.fuentes.boe import cobertura
        from radar.zonas import nombre_provincia

        with _bd() as con:
            indexadas = [f[0] for f in con.execute("SELECT DISTINCT provincia FROM borme_revisados ORDER BY 1")]
            coberturas = [(p, cobertura(con, p)) for p in indexadas if nombre_provincia(p)]
            return pagina(request, "herramientas.html", tarea=tarea_borme.actual(), coberturas=coberturas,
                          lotes=datos.lotes(con), seccion="herramientas")

    @app.get("/herramientas/borme/estado")
    def estado_indice_borme():
        from radar import tarea_borme

        t = tarea_borme.actual()
        if t is None:
            return {"estado": None}
        return {"estado": t.estado, "resumen": t.resumen, "avisos": t.avisos[-40:], "inicio": t.inicio, "fin": t.fin}

    @app.post("/herramientas/borme")
    async def indexar_borme_panel(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_indexar_borme_panel, campos)

    def _indexar_borme_panel(campos: dict[str, str]):
        from datetime import date

        from radar import tarea_borme

        try:
            try:
                desde = date.fromisoformat(campos.get("desde") or "2009-01-01")
                hasta = date.fromisoformat(campos["hasta"]) if campos.get("hasta") else None
                por_segundo = float((campos.get("por_segundo") or "1").replace(",", "."))
            except ValueError:
                raise ErrorRadar("Las fechas van como AAAA-MM-DD y las peticiones por segundo, como número") from None
            lote = campos.get("lote") or ""
            with _bd() as con:
                provincias = tarea_borme.provincias_de(con, campos.get("provincias", ""),
                                                       int(lote) if lote.isdigit() else None)
                t = tarea_borme.empezar(con, provincias, desde, hasta, por_segundo)
        except ErrorRadar as error:
            return avisar("/herramientas", str(error), "error")
        return avisar("/herramientas", f"Indexando el BORME de {', '.join(t.provincias)}: {t.dias} días por revisar,"
                      f" {t.duracion()}. Puedes cerrar esta página; no cierres el panel.")

    @app.post("/herramientas/borme/parar")
    async def parar_indice_borme():
        from radar import tarea_borme

        t = tarea_borme.actual()
        if t is not None and t.estado == "en_curso":
            t.parar.set()
        return avisar("/herramientas", "Parando el índice del BORME: termina el día que está leyendo y se para."
                      " Lo indexado queda guardado.")

    @app.post("/herramientas/fusionar")
    async def fusionar_panel(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_fusionar_panel, campos)

    def _fusionar_panel(campos: dict[str, str]):
        from radar.fusion import fusionar

        origen, destino = campos.get("origen", ""), campos.get("destino", "")
        if not (origen.isdigit() and destino.isdigit()):
            return avisar("/herramientas", "Elige los dos lotes.", "error")
        if campos.get("confirmo") != "si":
            return avisar("/herramientas", "Marca la casilla de confirmación: el lote de origen se queda vacío.",
                          "error")
        try:
            with _bd() as con:
                nuevas, ya = fusionar(con, int(origen), int(destino))
        except ErrorRadar as error:
            return avisar("/herramientas", str(error), "error")
        return avisar(f"/lotes/{int(destino)}", f"Fusionados: {nuevas} empresas nuevas en este lote"
                      + (f" ({ya} ya estaban)" if ya else "") + ". El lote de origen queda vacío.")

    # Modo automático --------------------------------------------------------------------------------
    def _datos_automatico(con) -> dict:
        from radar import automatico
        from radar.anuncios_meta import pendientes as meta_pendientes

        c = automatico.config(con)
        m = automatico.motor()
        principal = con.execute("SELECT * FROM lotes WHERE id = ?", (c["lote_id"],)).fetchone() if c["lote_id"] else None
        meta = None
        if principal is not None:
            total = con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?", (principal["id"],)).fetchone()[0]
            b = con.execute("SELECT COUNT(*) AS buscadas, COALESCE(SUM(b.resultado = 'con_anuncios'), 0) AS con,"
                            " COALESCE(SUM(b.resultado = 'error'), 0) AS errores FROM anuncios_meta_busquedas b"
                            " JOIN lote_empresas le ON le.empresa_id = b.empresa_id WHERE le.lote_id = ?",
                            (principal["id"],)).fetchone()
            meta = {"total": total, "buscadas": b["buscadas"] - b["errores"], "con_anuncios": b["con"],
                    "errores": b["errores"], "pendientes": len(meta_pendientes(con, principal["id"]))}
        return {
            "config": c, "principal": dict(principal) if principal else None,
            "maps": automatico.estado_maps(con, c["consulta"]), "meta": meta,
            "partes": {"meta": vars(m.meta) | {}, "barrido": vars(m.barrido) | {}},
            "avisos": m.avisos[:60], "ext_instagram": _estado_extension("instagram"),
            "ext_maps": _estado_extension("maps"), "ext_meta": _estado_extension("meta"),
            "arrancado": bool(m._hilos),
        }

    @app.get("/automatico", response_class=HTMLResponse)
    def ver_automatico(request: Request):
        from radar import automatico
        from radar.instagram_extension import tareas as tareas_instagram

        with _bd() as con:
            d = _datos_automatico(con)
            instagram = len(tareas_instagram(con, d["principal"]["id"])) if d["principal"] else None
            esperando = automatico.esperando(con) if d["principal"] else []
            lotes_principales = [dict(f) for f in con.execute(
                                     "SELECT id, nombre, cliente, (SELECT COUNT(*) FROM lote_empresas le"
                                     " WHERE le.lote_id = lotes.id) AS empresas FROM lotes"
                                     " ORDER BY creado_en DESC, id DESC")
                                 if f["id"] != d["config"]["barrido_id"]
                                 and not f["nombre"].endswith(automatico.SUFIJO_BARRIDO)]
            # Sin lote elegido todavía, se propone el más grande (el principal suele serlo).
            elegido = d["config"]["lote_id"] or max(lotes_principales, key=lambda l: l["empresas"],
                                                    default={"id": None})["id"]
            return pagina(request, "automatico.html", a=d, instagram_pendientes=instagram, esperando=esperando,
                          carpeta_meta=str(CARPETA_EXTENSION_META),
                          lotes=lotes_principales, elegido=elegido, seccion="automatico")

    @app.get("/automatico/estado")
    def estado_automatico():
        with _bd() as con:
            d = _datos_automatico(con)
        return {"partes": d["partes"], "avisos": d["avisos"][:30], "maps": d["maps"], "meta": d["meta"],
                "ext_instagram": d["ext_instagram"], "ext_maps": d["ext_maps"]}

    @app.post("/automatico/activar")
    async def activar_automatico(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_activar_automatico, campos)

    def _activar_automatico(campos: dict[str, str]):
        from radar import automatico

        lote = campos.get("lote", "")
        try:
            if not lote.isdigit():
                raise ErrorRadar("Elige el lote principal")
            try:
                min_poblacion = int(campos.get("min_poblacion") or 20000)
                cada = int(campos.get("cada") or 200)
            except ValueError:
                raise ErrorRadar("La población mínima y la fusión van en números enteros") from None
            with _bd() as con:
                texto = automatico.activar(con, int(lote), campos.get("consulta") or "inmobiliaria", min_poblacion,
                                           cada)
        except ErrorRadar as error:
            return avisar("/automatico", str(error), "error")
        return avisar("/automatico", texto + " Deja el panel y el navegador abiertos.")

    @app.post("/automatico/parar")
    async def parar_automatico():
        from radar import automatico

        with _bd() as con:
            automatico.desactivar(con)
        return avisar("/automatico", "Modo automático apagado. Meta termina la empresa que está leyendo; las"
                      " extensiones terminan su cola y ya no vuelven a empezar solas.")

    @app.post("/herramientas/olvidar")
    async def olvidar_panel(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_olvidar_panel, campos)

    def _olvidar_panel(campos: dict[str, str]):
        from radar.config import carpeta_datos
        from radar.descarga.cache import Cache
        from radar.olvidar import olvidar as olvidar_email

        email = campos.get("email", "").strip().lower()
        if "@" not in email or len(email) > 254:
            return avisar("/herramientas", "Escribe el email completo de la persona.", "error")
        if campos.get("confirmo") != "si":
            return avisar("/herramientas", "Marca la casilla de confirmación: el borrado no se puede deshacer.", "error")
        with _bd() as con:
            r = olvidar_email(con, Cache(carpeta_datos()), email)
        partes = [(f"Borrado: {r.personas} persona(s), {r.emails} email(s), {r.observaciones} observaciones de"
                   f" contacto y {r.paginas} página(s) en caché"
                   + (f"; {r.candidatos} dato(s) de otras fuentes" if r.candidatos else ""))
                  if r.encontrado else "Ese email no estaba en la base de datos",
                  f"corregidos {len(r.archivos)} CSV exportados",
                  "el email ya estaba en la lista de exclusión" if r.ya_excluido
                  else "el email queda en la lista de exclusión: no se volverá a contactar"]
        if r.portada_borrada:
            partes.append("la portada de su empresa también salió de la caché: repite su perfil en el enriquecimiento")
        partes.append("si ya se subió a Smartlead u otra herramienta, bórralo también allí")
        return avisar("/herramientas", ". ".join(p[0].upper() + p[1:] for p in partes) + ".")

    # 4. Estudio de redes ------------------------------------------------------------------------
    @app.get("/redes", response_class=HTMLResponse)
    def ver_redes(request: Request):
        with _bd() as con:
            return pagina(request, "redes_lotes.html", lotes=datos.lotes(con), seccion="redes")

    @app.get("/lotes/{lote_id}/redes", response_class=HTMLResponse)
    def ver_cola_redes(request: Request, lote_id: int):
        with _bd() as con:
            return pagina(request, "redes.html", c=datos.cola_redes(con, lote_id), seccion="redes")

    @app.get("/lotes/{lote_id}/redes/{empresa_id}", response_class=HTMLResponse)
    def ver_redes_empresa(request: Request, lote_id: int, empresa_id: int):
        with _bd() as con:
            return pagina(request, "redes_empresa.html", f=datos.formulario_redes(con, lote_id, empresa_id),
                          seccion="redes")

    @app.post("/lotes/{lote_id}/redes/{empresa_id}")
    async def guardar_redes(request: Request, lote_id: int, empresa_id: int):
        campos = await _formulario(request)
        return await run_in_threadpool(_guardar_redes, request, lote_id, empresa_id, campos)

    def _guardar_redes(request: Request, lote_id: int, empresa_id: int, campos: dict[str, str]):
        with _bd() as con:
            try:
                nombre = con.execute("SELECT COALESCE(nombre, dominio) FROM empresas WHERE id = ?",
                                     (empresa_id,)).fetchone()
                siguiente = datos.guardar_redes(con, lote_id, empresa_id, campos)
            except ErrorRadar as error:
                if "No existe" in str(error):
                    raise
                # Se vuelve a enseñar el formulario con lo escrito, para no tener que repetirlo.
                respuesta = pagina(request, "redes_empresa.html", aviso=("error", str(error)), seccion="redes",
                                   f=datos.formulario_redes(con, lote_id, empresa_id, campos))
                respuesta.status_code = 400
                return respuesta
        hecho = f"Guardado el estudio de {nombre[0] if nombre else 'la empresa'}."
        if siguiente is None:
            return avisar(f"/lotes/{lote_id}/redes", hecho + " No quedan empresas por revisar en este lote: ya se"
                          " puede puntuar y exportar.")
        return avisar(f"/lotes/{lote_id}/redes/{siguiente.empresa_id}", hecho + " Siguiente:"
                      f" {siguiente.nombre or siguiente.dominio}.")

    # 4b. Webs que no venían en el CSV ------------------------------------------------------------
    @app.get("/lotes/{lote_id}/webs", response_class=HTMLResponse)
    def ver_webs(request: Request, lote_id: int):
        with _bd() as con:
            return pagina(request, "webs.html", c=datos.cola_webs(con, lote_id), seccion="lotes")

    @app.post("/lotes/{lote_id}/webs/{empresa_id}")
    async def guardar_web(request: Request, lote_id: int, empresa_id: int):
        campos = await _formulario(request)
        return await run_in_threadpool(_guardar_web, lote_id, empresa_id, campos)

    def _guardar_web(lote_id: int, empresa_id: int, campos: dict[str, str]):
        volver = f"/lotes/{lote_id}/webs"
        marca = campos.get("como") == "marca"
        with _bd() as con:
            try:
                web = datos.guardar_web(con, lote_id, empresa_id, campos.get("web", ""), marca=marca)
            except ErrorRadar as error:
                return avisar(volver, str(error), "error")
        if marca:
            return avisar(volver, f"Guardada la web de su marca: {web}. No se perfila (es la de la central).")
        return avisar(volver, f"Web guardada: {web}. Queda pendiente de perfil (radar perfil).")

    @app.post("/lotes/{lote_id}/instagram/{empresa_id}")
    async def decidir_instagram(request: Request, lote_id: int, empresa_id: int):
        campos = await _formulario(request)
        return await run_in_threadpool(_decidir_instagram, lote_id, empresa_id, campos)

    def _decidir_instagram(lote_id: int, empresa_id: int, campos: dict[str, str]):
        volver = f"/lotes/{lote_id}/webs"
        with _bd() as con:
            try:
                texto = datos.decidir_instagram(con, lote_id, empresa_id, campos.get("usuario", ""),
                                                campos.get("accion") == "confirmar")
            except ErrorRadar as error:
                return avisar(volver, str(error), "error")
        return avisar(volver, texto)

    # 5. Exclusiones ------------------------------------------------------------------------------
    @app.get("/exclusiones", response_class=HTMLResponse)
    def ver_exclusiones(request: Request, buscar: str = ""):
        with _bd() as con:
            filas, total = datos.exclusiones(con, buscar)
        return pagina(request, "exclusiones.html", filas=filas, total=total, buscar=buscar, tipos=TIPOS,
                      seccion="exclusiones")

    @app.post("/exclusiones")
    async def anadir_exclusion(request: Request):
        campos = await _formulario(request)
        return await run_in_threadpool(_anadir_exclusion, campos)

    def _anadir_exclusion(campos: dict[str, str]):
        volver = _volver(campos.get("volver"), "/exclusiones")
        with _bd() as con:
            try:
                nueva = anadir(con, campos.get("tipo", ""), campos.get("valor", ""),
                               campos.get("motivo", "").strip() or None, "panel")
            except ErrorRadar as error:
                return avisar(volver, str(error), "error")
        return avisar(volver, "Exclusión añadida." if nueva else "Ya estaba en la lista de exclusión.")

    @app.post("/exclusiones/importar")
    async def importar_exclusiones(request: Request):
        try:
            texto = (await _formulario(request)).get("csv", "")
        except ErrorRadar as error:
            return avisar("/exclusiones", str(error), "error")
        if not texto.strip():
            return avisar("/exclusiones", "Pega el CSV (columnas tipo, valor y motivo).", "error")
        return await run_in_threadpool(_importar_exclusiones, texto)

    def _importar_exclusiones(texto: str):
        with tempfile.TemporaryDirectory() as carpeta, _bd() as con:
            ruta = Path(carpeta) / "exclusiones.csv"
            ruta.write_text(texto, encoding="utf-8")
            try:
                r = importar_csv(con, ruta, origen="panel")
            except ErrorRadar as error:
                return avisar("/exclusiones", str(error), "error")
        texto = f"Importadas {r.nuevas} exclusiones nuevas; {r.repetidas} ya estaban."
        if r.invalidas:
            texto += f" {len(r.invalidas)} filas no válidas: " + "; ".join(r.invalidas[:5])
            texto += "…" if len(r.invalidas) > 5 else ""
        return avisar("/exclusiones", texto, "error" if r.invalidas else "ok")

    # 6. Créditos ---------------------------------------------------------------------------------
    @app.get("/creditos", response_class=HTMLResponse)
    def ver_creditos(request: Request):
        with _bd() as con:
            return pagina(request, "creditos.html", c=datos.creditos(con), seccion="creditos")

    # 7. Exportar ---------------------------------------------------------------------------------
    @app.get("/exportar", response_class=HTMLResponse)
    def ver_exportar(request: Request):
        from radar.exportar import _nombre_carpeta, carpeta_exportaciones

        with _bd() as con:
            lotes = datos.lotes(con)
        for lote in lotes:
            carpeta = carpeta_exportaciones() / _nombre_carpeta(lote["nombre"])
            archivos = sorted(carpeta.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True) \
                if carpeta.is_dir() else []
            lote["archivos"] = [{"nombre": p.name, "bytes": p.stat().st_size,
                                 "fecha": datos.fecha_archivo(p)} for p in archivos]
        return pagina(request, "exportar.html", lotes=lotes, seccion="exportar")

    @app.post("/lotes/{lote_id}/exportar")
    async def exportar_lote(request: Request, lote_id: int):
        campos = await _formulario(request)
        return await run_in_threadpool(_exportar_lote, lote_id, campos)

    def _exportar_lote(lote_id: int, campos: dict[str, str]):
        from radar.exportar import exportar

        with _bd() as con:
            try:
                lote = datos.lote_por_id(con, lote_id)
                nombre = lote["nombre"]
                ficha = cargar_ficha(lote["cliente"])
                if ficha is None:
                    raise ErrorRadar(f"El cliente {lote['cliente']} no tiene ficha en clientes/.")
                r = exportar(con, lote_id, nombre, ficha, lote["cliente"], repetir=campos.get("repetir") == "1")
            except ErrorRadar as error:
                return avisar("/exportar", str(error), "error")
        texto = (f"{nombre}: smartlead.csv con {r.filas_smartlead} contactos, completo.csv con {r.empresas} empresas"
                 f" y descartes.csv con {r.descartadas}.")
        if r.filas_alternativa is not None:
            texto += f" Plan B: smartlead_generico.csv con {r.filas_alternativa} empresas."
        if r.ya_exportados:
            texto += f" {r.ya_exportados} contactos ya exportados antes no se repiten."
        if r.sin_plantilla:
            texto += f" {r.sin_plantilla} filas sin plantilla (ninguna de la ficha encaja)."
        if r.anterior:
            texto += f" El smartlead.csv anterior se guardó como {r.anterior}."
        return avisar("/exportar", texto)

    @app.get("/lotes/{lote_id}/archivos/{archivo}")
    def descargar(lote_id: int, archivo: str):
        from radar.exportar import _nombre_carpeta, carpeta_exportaciones

        with _bd() as con:
            nombre = datos.lote_por_id(con, lote_id)["nombre"]
        carpeta = (carpeta_exportaciones() / _nombre_carpeta(nombre)).resolve()
        ruta = (carpeta / archivo).resolve()
        if not _ARCHIVO_CSV.match(archivo) or ruta.parent != carpeta or not ruta.is_file():
            raise ErrorRadar("No existe ese archivo")
        return FileResponse(ruta, media_type="text/csv", filename=archivo)

    # 7. Enriquecimiento de un lote -----------------------------------------------------------------
    @app.get("/lotes/{lote_id}/enriquecer", response_class=HTMLResponse)
    def ver_enriquecer(request: Request, lote_id: int):
        from radar.perfil import empresas_pendientes

        with _bd() as con:
            lote = dict(datos.lote_por_id(con, lote_id))
            filas = enriquecimiento.instantanea(con, lote_id)
            pendientes = empresas_pendientes(con, lote_id)
        trabajo = enriquecimiento.trabajo_de(lote_id)
        otro = enriquecimiento.en_curso()
        return pagina(request, "enriquecer.html", seccion="lotes", lote=lote, filas=list(filas.values()),
                      campos=enriquecimiento.CAMPOS, pasos=enriquecimiento.PASOS, hay_contacto=bool(contacto()),
                      perfil_pendientes=len(pendientes.empresas), perfil_recientes=pendientes.recientes,
                      con_web=pendientes.con_web, trabajo=trabajo, verificadores=VERIFICADORES,
                      otro=otro if otro is not None and otro.lote_id != lote_id else None,
                      ficha=cargar_ficha(lote["cliente"]) is not None)

    @app.post("/lotes/{lote_id}/enriquecer")
    async def empezar_enriquecer(request: Request, lote_id: int):
        campos = await _formulario(request)
        return await run_in_threadpool(_empezar_enriquecer, lote_id, campos)

    def _empezar_enriquecer(lote_id: int, campos: dict[str, str]):
        destino = f"/lotes/{lote_id}/enriquecer"
        with _bd() as con:
            datos.lote_por_id(con, lote_id)  # 404 si no existe
        limite = campos.get("limite", "").strip()
        if limite and (not limite.isdigit() or int(limite) < 1):
            return avisar(destino, "El número de empresas tiene que ser un entero mayor que 0.", "error")
        topes = {}
        for servicio in enriquecimiento.SERVICIOS_DE_PAGO:
            texto = campos.get(f"tope_{servicio}", "").strip().replace(",", ".") or "0"
            try:
                topes[servicio] = float(texto)
            except ValueError:
                topes[servicio] = -1
            if not 0 <= topes[servicio] < 1_000_000:
                return avisar(destino, "Cada tope de créditos tiene que ser un número de 0 en adelante.", "error")
        if any(topes.values()) and campos.get("gastar") != "1":
            return avisar(destino, "Has puesto topes de créditos: marca la casilla que confirma que se gastan créditos"
                          " reales (como mucho esos topes).", "error")
        try:
            enriquecimiento.empezar(lote_id, con_red=campos.get("red") == "1", limite=int(limite) if limite else None,
                                    topes=topes, verificador=campos.get("verificador", "reoon"),
                                    borme=campos.get("borme") == "1", renderizar=campos.get("renderizar") == "1")
        except ErrorRadar as error:
            return avisar(destino, str(error), "error")
        return RedirectResponse(destino, status_code=303)

    @app.get("/lotes/{lote_id}/enriquecer/estado")
    def estado_enriquecer(lote_id: int, avisos: int = 0, cambios: int = 0):
        trabajo = enriquecimiento.trabajo_de(lote_id)
        if trabajo is None:
            return JSONResponse({"estado": "ninguno"})
        return JSONResponse(trabajo.estado_desde(max(avisos, 0), max(cambios, 0)),
                            headers={"Cache-Control": "no-store"})

    @app.post("/lotes/{lote_id}/enriquecer/parar")
    async def parar_enriquecer(request: Request, lote_id: int):
        await _formulario(request)
        trabajo = enriquecimiento.trabajo_de(lote_id)
        if trabajo is None or trabajo.estado != "en_curso":
            return avisar(f"/lotes/{lote_id}/enriquecer", "No hay ningún enriquecimiento en marcha en este lote.",
                          "error")
        trabajo.parar.set()
        return avisar(f"/lotes/{lote_id}/enriquecer", "Se para al terminar el paso que está en marcha (una fase"
                      " a medias dejaría datos a medias).")

    return app
