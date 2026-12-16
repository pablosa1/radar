"""Enriquecimiento desde el panel: el pipeline entero de `radar todo`, con un botón, sobre un lote; anota qué cambia
en cada empresa para enseñarlo en pantalla (docs/04, "Panel local", Enriquecimiento).

Pasos, en el orden de `radar todo`: buscar webs con su nombre → [buscador de pago] → perfil de la web → señales →
decisores y emails (y otra vez las señales, que HIRING_ROLE lee la página de empleo) → direcciones → [BORME con el
índice propio] → [LibreBOR] → [Hunter] → [verificar emails] → puntuación → exportar. Son las mismas funciones que los
comandos.

Lo que gasta créditos (buscador, LibreBOR, Hunter, verificar) solo entra con un tope mayor que 0 en el formulario y la
casilla de confirmación marcada; el tope corta igual que `--max-creditos` (decidido por el usuario el 2026-12-07:
antes el panel solo hacía las fases gratuitas). La búsqueda de Instagram por el nombre no está aquí: la hace la
extensión, en el navegador.

El trabajo corre en un hilo con su propia conexión a la base de datos. El panel solo lee su estado en memoria
(`Trabajo.estado_desde`): pasos, avisos y cambios. Uno a la vez, en todo el panel: las descargas van a su ritmo
(docs/05) y SQLite prefiere un solo escritor.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from radar.config import cargar_ficha, carpeta_datos, contacto, ruta_bd
from radar.db import ahora, conectar
from radar.errores import ErrorRadar

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Paso:
    id: str
    nombre: str
    descripcion: str
    red: bool  # True si usa internet (webs de las empresas, BOE o una API)
    pago: str = ""  # servicio que gasta créditos (serpapi, instagram, librebor, hunter, verificar); solo con tope
    opcion: str = ""  # solo si se marca esa casilla en el formulario: borme (índice propio) o renderizar


PASOS: tuple[Paso, ...] = (
    Paso("buscar_web", "Buscar webs",
         "Para las empresas que llegaron sin web, prueba dominios formados con su nombre y los cruza con su fila"
         " (teléfono, nombre). Gratis.", True),
    Paso("buscador", "Buscador (SerpApi)",
         "Para las que siguen sin web, una búsqueda de pago por empresa (nombre y municipio) y se cruzan las webs que"
         " propone con su fila. Un crédito por búsqueda, como mucho el tope.", True, pago="serpapi"),
    Paso("perfil", "Perfil de la web",
         "Descarga la portada, robots.txt, el sitemap y el GTM de cada web. Las que tienen perfil reciente se"
         " reutilizan.", True),
    Paso("renderizar", "Webs con JavaScript",
         "Abre con un navegador sin ventana (Chromium) las portadas que casi no tienen texto porque se pintan con"
         " JavaScript, y guarda lo que enseñan; así las señales y los decisores tienen algo que leer. Gratis; hace"
         " falta tener Playwright instalado (README).", True, opcion="renderizar"),
    Paso("senales", "Señales",
         "Busca en lo descargado píxeles de anuncios, vídeo, redes, tienda, sector… Sin peticiones.", False),
    Paso("decisores", "Decisores y emails",
         "Lee hasta 6 páginas internas (equipo, contacto, aviso legal, empleo) para encontrar quién decide y"
         " deducir su email. Después vuelve a mirar las señales con esas páginas.", True),
    Paso("direcciones", "Direcciones",
         "Saca la dirección física de las páginas ya descargadas (schema.org, mapas, texto). Sin peticiones.",
         False),
    Paso("instagram", "Instagram con buscador (SerpApi)",
         "Para las empresas sin Instagram conocido que la extensión aún no ha buscado, una búsqueda de pago por"
         " empresa; las cuentas que encajan con el nombre quedan propuestas y las lee la extensión de Instagram. Un"
         " crédito por búsqueda, como mucho el tope.", True, pago="instagram"),
    Paso("borme", "BORME (índice propio)",
         "Busca en el índice propio del BORME (datos abiertos del BOE) a los administradores de las sociedades sin"
         " persona. Gratis; hace falta haber indexado sus provincias (página Herramientas).", True, opcion="borme"),
    Paso("librebor", "BORME (LibreBOR)",
         "Administradores de las sociedades sin persona, por CIF o razón social. Un crédito por empresa con resultado,"
         " como mucho el tope.", True, pago="librebor"),
    Paso("hunter", "Hunter",
         "Personas y emails publicados del dominio de las empresas sin persona. Un crédito por búsqueda con"
         " resultado, como mucho el tope.", True, pago="hunter"),
    Paso("verificar", "Verificar emails",
         "Comprueba los emails de persona con el verificador elegido (los ya comprobados hace menos de 90 días no se"
         " repiten). Como mucho el tope de créditos.", True, pago="verificar"),
    Paso("puntuar", "Puntuación",
         "Grupo (A, B, C o descartada, por el potencial), tipo de negocio y estado del contacto según la ficha del"
         " cliente, con las métricas de Instagram que haya leído la extensión. Se guarda (la tabla se recalcula sola"
         " con cada dato nuevo).", False),
    Paso("exportar", "Exportar",
         "Genera smartlead.csv (solo emails verificados), completo.csv y descartes.csv en la carpeta del lote.", False),
)
SERVICIOS_DE_PAGO = ("serpapi", "instagram", "librebor", "hunter", "verificar")  # instagram también es SerpApi
PASOS_POR_ID = {p.id: p for p in PASOS}

# Columnas de la tabla de enriquecimiento: lo que se compara antes y después de cada paso.
CAMPOS: tuple[tuple[str, str], ...] = (
    ("web", "Web"), ("senales", "Señales"), ("persona", "Persona"), ("email", "Email"),
    ("direccion", "Dirección"), ("tipo", "Tipo"), ("contacto", "Contacto"), ("grupo", "Grupo"),
)
MAX_AVISOS = 2000  # los más antiguos se descartan: es para ver qué pasa, no un registro


# --- Instantánea de un lote ---------------------------------------------------------------------------

def instantanea(con: sqlite3.Connection, lote_id: int, ids: list[int] | None = None) -> dict[int, dict]:
    """Lo que la tabla enseña de cada empresa: id → {nombre, dominio, web, senales, persona, email, direccion, tipo,
    contacto, grupo}.

    Grupo, tipo y contacto se calculan al momento con la ficha (src/radar/motor.py): cambian en cuanto cambia un dato,
    sin esperar al paso de puntuar.
    """
    from radar.config import cargar_ficha
    from radar.panel.datos import estado_email, mejor_email, texto_direccion
    from radar.puntuacion import CONTACTOS, cargar_empresas, presente, puntuar_empresa

    cliente = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()
    ficha = cargar_ficha(cliente["cliente"]) if cliente else None
    filas: dict[int, dict] = {}
    for e in cargar_empresas(con, lote_id, ids):
        # Las señales observadas, antes de puntuar (que pone el sector según el tipo de negocio, su propia columna).
        senales = sorted({s.nombre for s in e.senales.values() if presente(s.valor) and s.id != "TIPO_NEGOCIO"},
                         key=str.lower)
        p = puntuar_empresa(e, ficha) if ficha is not None else None
        f = e.fila
        m = mejor_email(e)
        persona = e.personas.get(m.persona_id) if m and m.persona_id else None
        if persona is None and e.personas:
            persona = min(e.personas.values(), key=lambda p: (p["prioridad_cargo"] or 99, p["id"]))
        if not f["dominio"]:
            web = "web de su marca" if f.get("web_marca") else "sin web"
        elif e.excluida:
            web = "excluida"
        else:
            web = f.get("estado_perfil") or "pendiente"
        filas[e.id] = {
            "id": e.id,
            "nombre": f.get("nombre") or f["dominio"] or "(sin nombre)",
            "dominio": f["dominio"] or "",
            "web": web,
            "senales": senales,
            "persona": (persona["nombre_completo"] + (f" · {persona['cargo']}" if persona["cargo"] else ""))
            if persona else "",
            "email": f"{m.email} ({estado_email(m).replace('_', ' ')})" if m else "",
            "direccion": texto_direccion(e.direccion),
            "tipo": (p.tipo or "") if p else "",
            "contacto": CONTACTOS.get(p.contacto, p.contacto) if p else "",
            "grupo": p.grupo if p else "",
        }
    return filas


def comparar(antes: dict[int, dict], despues: dict[int, dict], paso: str) -> list[dict]:
    """Cambios de cada campo entre dos instantáneas, en el orden de la tabla."""
    cambios = []
    for empresa_id, nueva in despues.items():
        vieja = antes.get(empresa_id, {})
        for campo, _titulo in CAMPOS:
            vacio = [] if campo == "senales" else ""
            if vieja.get(campo, vacio) != nueva.get(campo, vacio):
                cambios.append({"paso": paso, "empresa": empresa_id, "campo": campo,
                                "antes": vieja.get(campo, vacio), "despues": nueva.get(campo, vacio)})
    return cambios


# --- Trabajo ------------------------------------------------------------------------------------------

@dataclass
class EstadoPaso:
    id: str
    nombre: str
    descripcion: str
    red: bool
    estado: str = "pendiente"  # pendiente | en_curso | hecho | saltado | error
    resumen: str = ""
    cambios: int = 0
    empresas: int = 0  # empresas con algún cambio en este paso
    inicio: str | None = None
    fin: str | None = None


@dataclass
class Trabajo:
    lote_id: int
    pasos: list[EstadoPaso]
    limite: int | None = None
    topes: dict[str, float] = field(default_factory=dict)  # servicio de pago → créditos como mucho
    verificador: str = "reoon"
    estado: str = "en_curso"  # en_curso | terminado | parado | error
    error: str = ""
    inicio: str = field(default_factory=ahora)
    fin: str | None = None
    avisos: list[dict] = field(default_factory=list)
    descartados: int = 0  # avisos antiguos que ya no se guardan
    cambios: list[dict] = field(default_factory=list)
    filas: dict[int, dict] = field(default_factory=dict)
    parar: threading.Event = field(default_factory=threading.Event)
    candado: threading.Lock = field(default_factory=threading.Lock)

    # --- Lo que escribe el hilo ---
    def avisar(self, paso: str, texto: str) -> None:
        with self.candado:
            self.avisos.append({"paso": paso, "texto": texto, "hora": time.strftime("%H:%M:%S")})
            if len(self.avisos) > MAX_AVISOS:
                del self.avisos[:500]
                self.descartados += 500

    def anotar(self, cambios: list[dict], nuevas: dict[int, dict]) -> None:
        with self.candado:
            self.cambios.extend(cambios)
            self.filas.update(nuevas)

    # --- Lo que lee el panel ---
    def estado_desde(self, avisos: int = 0, cambios: int = 0) -> dict:
        """Estado para el navegador: pasos, y los avisos y cambios nuevos desde esas posiciones."""
        with self.candado:
            desde = max(avisos - self.descartados, 0)
            nuevos = self.cambios[cambios:]
            return {
                "estado": self.estado, "error": self.error, "inicio": self.inicio, "fin": self.fin,
                "limite": self.limite, "topes": self.topes,
                "pasos": [asdict(p) for p in self.pasos],
                "avisos": self.avisos[desde:], "n_avisos": self.descartados + len(self.avisos),
                "cambios": nuevos, "n_cambios": len(self.cambios),
            }


_trabajos: dict[int, Trabajo] = {}  # lote → último trabajo (en curso o terminado)
_candado = threading.Lock()


def trabajo_de(lote_id: int) -> Trabajo | None:
    return _trabajos.get(lote_id)


def en_curso() -> Trabajo | None:
    return next((t for t in _trabajos.values() if t.estado == "en_curso"), None)


def pasos_posibles(con_red: bool, topes: dict[str, float] | None = None, borme: bool = False,
                   renderizar: bool = False) -> list[Paso]:
    """Los pasos de un trabajo: sin internet, solo los que no lo usan; los de pago, solo con tope; el BORME propio y
    las webs con JavaScript, si se piden."""
    topes = topes or {}
    marcadas = {"borme": borme, "renderizar": renderizar}
    return [p for p in PASOS
            if (con_red or not p.red) and (not p.pago or topes.get(p.pago, 0) > 0) and (not p.opcion or marcadas[p.opcion])]


def _comprobar_servicios(topes: dict[str, float], verificador: str) -> None:
    """Antes de empezar: que cada servicio de pago con tope tenga su clave (ErrorRadar con la que falta)."""
    from radar.fuentes import crear_hunter, crear_librebor, crear_serpapi
    from radar.verificadores import crear_verificador

    crear = {"serpapi": crear_serpapi, "instagram": crear_serpapi, "librebor": crear_librebor, "hunter": crear_hunter,
             "verificar": lambda: crear_verificador(verificador)}
    for servicio in SERVICIOS_DE_PAGO:
        if topes.get(servicio, 0) > 0:
            crear[servicio]().cerrar()  # solo lee la clave de .env; no llama a nadie


def empezar(lote_id: int, *, con_red: bool = True, limite: int | None = None, topes: dict[str, float] | None = None,
            verificador: str = "reoon", borme: bool = False, renderizar: bool = False, exportar: bool = True,
            ejecutar_en_hilo: bool = True) -> Trabajo:
    """Crea el trabajo y lo lanza en un hilo. ErrorRadar si ya hay otro en marcha, falta RADAR_CONTACTO o falta la
    clave de un servicio de pago con tope. Sin `exportar`, se salta el último paso (el lote de barrido del modo
    automático no se exporta: sus empresas pasan al lote principal)."""
    topes = {s: float(n) for s, n in (topes or {}).items() if s in SERVICIOS_DE_PAGO and n and n > 0}
    if con_red and not contacto():
        raise ErrorRadar("Falta RADAR_CONTACTO en .env (el email o la URL que identifica a RadarBot): sin él no se"
                         " descarga nada. Puedes hacer solo los pasos sin internet.")
    if topes and not con_red:
        raise ErrorRadar("Los servicios de pago usan internet: marca \"Usar internet\" o deja sus topes a 0.")
    _comprobar_servicios(topes, verificador)
    with _candado:
        otro = en_curso()
        if otro is not None:
            raise ErrorRadar("Ya hay un enriquecimiento en marcha"
                             + (" en este lote." if otro.lote_id == lote_id else f" (lote {otro.lote_id}).")
                             + " Espera a que termine o páralo.")
        trabajo = Trabajo(lote_id, [EstadoPaso(p.id, p.nombre, p.descripcion, p.red)
                                    for p in pasos_posibles(con_red, topes, borme, renderizar)
                                    if exportar or p.id != "exportar"], limite=limite,
                          topes=topes,
                          verificador=verificador)
        _trabajos[lote_id] = trabajo
    if ejecutar_en_hilo:
        threading.Thread(target=ejecutar, args=(trabajo,), name=f"enriquecer-{lote_id}", daemon=True).start()
    else:
        ejecutar(trabajo)
    return trabajo


# --- Ejecución ----------------------------------------------------------------------------------------

def _dominio_a_id(filas: dict[int, dict]) -> dict[str, int]:
    return {f["dominio"]: i for i, f in filas.items() if f["dominio"]}


def ejecutar(trabajo: Trabajo, abrir: Callable[[], sqlite3.Connection] | None = None) -> None:
    """Pasa los pasos del trabajo uno a uno. Nunca lanza: los errores quedan en el trabajo."""
    con = None
    try:
        con = (abrir or (lambda: conectar(ruta_bd())))()
        trabajo.anotar([], instantanea(con, trabajo.lote_id))
        for paso in trabajo.pasos:
            if trabajo.parar.is_set():
                paso.estado, paso.resumen = "saltado", "parado antes de empezar"
                continue
            _ejecutar_paso(con, trabajo, paso)
            if paso.estado == "error":
                break
        for paso in trabajo.pasos:
            if paso.estado == "pendiente":
                paso.estado, paso.resumen = "saltado", "no se llegó por el error anterior"
        if any(p.estado == "error" for p in trabajo.pasos):
            trabajo.estado = "error"
        elif trabajo.parar.is_set():
            trabajo.estado = "parado"
        else:
            trabajo.estado = "terminado"
    except Exception as error:  # noqa: BLE001  (el hilo no tiene a quién avisar más que al trabajo)
        log.exception("Error en el enriquecimiento del lote %s", trabajo.lote_id)
        trabajo.estado, trabajo.error = "error", f"Error interno de Radar: {error}"
    finally:
        trabajo.fin = ahora()
        if con is not None:
            con.close()


def _ejecutar_paso(con: sqlite3.Connection, trabajo: Trabajo, paso: EstadoPaso) -> None:
    with trabajo.candado:
        paso.estado, paso.inicio = "en_curso", ahora()
    trabajo.avisar(paso.id, f"Empieza: {paso.nombre}")
    ids = _dominio_a_id(trabajo.filas)

    def avisar(dominio: str, mensaje) -> None:
        """Aviso de una empresa: se enseña y, si ya ha cambiado algo suyo, se anota en el momento."""
        if hasattr(mensaje, "estado"):  # perfil avisa con su resultado
            texto = mensaje.estado + (f" ({mensaje.detalle})" if getattr(mensaje, "detalle", None) else "")
        else:
            texto = str(mensaje)
        trabajo.avisar(paso.id, f"{dominio}: {texto}")
        empresa_id = ids.get(dominio)
        if empresa_id is None:
            return
        try:
            nueva = instantanea(con, trabajo.lote_id, [empresa_id])
            trabajo.anotar(comparar({empresa_id: trabajo.filas[empresa_id]}, nueva, paso.id), nueva)
        except Exception:  # noqa: BLE001  (enseñar el cambio no puede parar la fase)
            log.exception("No se pudo leer el cambio de %s", dominio)

    try:
        resumen, estado = FASES[paso.id](con, trabajo, avisar), "hecho"
    except ErrorRadar as error:
        resumen, estado = str(error), "error"
        trabajo.error = f"{paso.nombre}: {error}"
    except Exception as error:  # noqa: BLE001
        log.exception("Error en el paso %s", paso.id)
        resumen, estado = f"error interno de Radar: {error}", "error"
        trabajo.error = f"{paso.nombre}: error interno de Radar ({error})"
    # Lo que no se anotó empresa a empresa (las fases sin avisos) sale al comparar con lo de antes del paso.
    nuevas = instantanea(con, trabajo.lote_id)
    trabajo.anotar(comparar(trabajo.filas, nuevas, paso.id), nuevas)
    with trabajo.candado:  # el panel lee el paso entero, nunca a medias
        con_cambios = [c for c in trabajo.cambios if c["paso"] == paso.id]
        paso.cambios = len(con_cambios)
        paso.empresas = len({c["empresa"] for c in con_cambios})
        paso.resumen, paso.estado, paso.fin = resumen, estado, ahora()


# --- Fases: las mismas funciones que los comandos ----------------------------------------------------

Avisar = Callable[[str, object], None]


def _cache():
    from radar.descarga.cache import Cache

    return Cache(carpeta_datos())


def _cliente_descarga():
    from radar.descarga.cliente import ClienteDescarga

    return ClienteDescarga(contacto())


def _web_buscada(avisar: Avisar):
    """Aviso de buscar-web: lo que se encontró de cada empresa."""
    def resultado(e, pruebas) -> None:
        final = next((p for p in pruebas if p.resultado in ("encontrada", "marca")), None) \
            or next((p for p in pruebas if p.resultado == "por_confirmar"), None)
        como = {"encontrada": "asignada", "marca": "web de su marca"}.get(getattr(final, "resultado", ""),
                                                                          "por confirmar")
        avisar(e.nombre, f"{final.dominio} ({como})" if final else "no encontrada")

    return resultado


def _parada(r, servicio: str) -> str:
    """Como en la línea de comandos: sin créditos o con errores, el trabajo para; si solo llegó al tope, sigue."""
    if r.parada and (r.errores or "sin créditos" in r.parada):
        raise ErrorRadar(f"{servicio} paró: {r.parada}. Quedan {r.sin_hacer} sin hacer.")
    return f" · parada: {r.parada} (quedan {r.sin_hacer})" if r.parada else ""


def _ficha(con: sqlite3.Connection, lote_id: int) -> dict:
    cliente = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = cargar_ficha(cliente)
    if ficha is None:
        raise ErrorRadar(f"el cliente {cliente} no tiene ficha en clientes/")
    return ficha


def _fase_buscar_web(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.buscar_web import comprobar_propuestas, ejecutar_busqueda, proponer_por_maps_y_telefono, sin_web

    lote_id, limite = t.lote_id, t.limite
    previas = proponer_por_maps_y_telefono(con, lote_id)
    partes = []
    if previas["asignadas"] or previas["propuestas"]:
        partes.append(f"{previas['asignadas']} webs de su ficha de Maps · {previas['propuestas']} propuestas de Maps"
                      " o del mismo teléfono")
    empresas = sin_web(con, lote_id)[:limite] if limite else sin_web(con, lote_id)
    if empresas:
        r = ejecutar_busqueda(con, lote_id, empresas, _cliente_descarga(), avisar=_web_buscada(avisar))
        partes.append(f"{r.procesadas} empresas · {r.encontradas} con web asignada · {r.marcas} con la web de su"
                      f" marca · {r.por_confirmar} por confirmar · {r.peticiones} peticiones")
    c = comprobar_propuestas(con, lote_id, _cliente_descarga(),
                             avisar=lambda e, dominio, texto: avisar(e.nombre or "", f"{dominio}: {texto}"),
                             limite=limite)
    if c["empresas"]:
        partes.append(f"comprobadas solas {c['empresas']}: {c['asignada']} asignadas, {c['marca']} de su marca,"
                      f" {c['no coincide']} descartadas, {c['por confirmar']} siguen por confirmar")
    return " · ".join(partes) or "ninguna empresa sin web por buscar con su nombre"


def _fase_perfil(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.perfil import ejecutar_perfil, empresas_pendientes

    lote_id, limite = t.lote_id, t.limite
    pendientes = empresas_pendientes(con, lote_id, limite=limite)
    if not pendientes.empresas:
        return f"nada que descargar ({pendientes.recientes} con perfil reciente, {pendientes.excluidas} excluidas)"
    r = ejecutar_perfil(con, lote_id, pendientes.empresas, _cliente_descarga(), _cache(), avisar=avisar)
    partes = ", ".join(f"{estado} {n}" for estado, n in sorted(r.por_estado.items()))
    return (f"{r.procesadas} webs ({partes}) · {r.peticiones} peticiones"
            + (f" · {pendientes.recientes} reutilizadas" if pendientes.recientes else ""))


def _fase_senales(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.senales.ejecucion import ejecutar_senales

    lote_id, limite = t.lote_id, t.limite
    r = ejecutar_senales(con, lote_id, _cache(), limite=limite)
    return (f"{r.procesadas} empresas · {r.nuevas} observaciones nuevas o cambiadas"
            + (f" · {r.sin_perfil} sin perfil" if r.sin_perfil else ""))


def _fase_decisores(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.decisores import ejecutar_decisores
    from radar.senales.ejecucion import ejecutar_senales

    lote_id, limite = t.lote_id, t.limite
    cache = _cache()
    r = ejecutar_decisores(con, lote_id, _cliente_descarga(), cache, limite=limite, avisar=avisar)
    ejecutar_senales(con, lote_id, cache, limite=limite)  # HIRING_ROLE lee la página de empleo
    return (f"{r.personas} personas en {r.con_persona} empresas · {r.emails_publicados + r.deducidos} emails de"
            f" persona ({r.deducidos} deducidos) · {r.peticiones} peticiones")


def _fase_direcciones(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.direcciones import ejecutar_direcciones

    lote_id, limite = t.lote_id, t.limite
    r = ejecutar_direcciones(con, lote_id, _cache(), limite=limite, avisar=avisar)
    return f"{r.con_direccion} con dirección ({r.con_calle} con calle, {r.exactas} con coordenadas)"


def _fase_buscador(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.buscar_web import ejecutar_buscador, sin_web
    from radar.fuentes import crear_serpapi

    empresas = sin_web(con, t.lote_id, metodo="buscador")
    empresas = empresas[:t.limite] if t.limite else empresas
    if not empresas:
        return "ninguna empresa sin web por buscar: no se ha gastado nada"
    api = crear_serpapi()
    try:
        r = ejecutar_buscador(con, t.lote_id, empresas, api, _cliente_descarga(), max_creditos=t.topes["serpapi"],
                              avisar=_web_buscada(avisar))
    finally:
        api.cerrar()
    return (f"{r.consultas} búsquedas · {r.creditos:g} créditos · {r.encontradas} con web asignada · {r.marcas} con"
            f" la web de su marca · {r.por_confirmar} por confirmar" + _parada(r, "El buscador"))


def _fase_borme(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.descarga.cliente import ClienteDescarga
    from radar.fuentes.boe import MAX_BYTES
    from radar.fuentes.ejecucion import ejecutar_boe, preparar

    plan = preparar(con, t.lote_id, _ficha(con, t.lote_id), "boe", todas=False, forzar=False, limite=t.limite)
    if not plan.objetivos:
        return "nada que consultar" + (" (sus provincias no están indexadas: página Herramientas)"
                                       if plan.sin_indice else "")
    cliente = ClienteDescarga(contacto(), max_bytes=MAX_BYTES)
    r = ejecutar_boe(con, t.lote_id, plan, cliente, _cache(), avisar=lambda m: avisar("BORME", m))
    if r.parada:
        raise ErrorRadar(f"El BORME paró: {r.parada}. Quedan {r.sin_hacer} sin consultar.")
    return (f"{r.consultadas} consultadas · {r.con_personas} con alguien que decide · {r.emails_nuevos} emails"
            f" nuevos · {cliente.peticiones} peticiones al BOE")


def _fase_fuente(servicio: str):
    """LibreBOR o Hunter, con su tope."""
    def fase(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
        from radar.fuentes import crear_hunter, crear_librebor
        from radar.fuentes.ejecucion import ejecutar, preparar

        ficha = _ficha(con, t.lote_id)
        plan = preparar(con, t.lote_id, ficha, servicio, todas=False, forzar=False, limite=t.limite)
        if not plan.objetivos:
            return "nada que consultar: no se ha gastado nada"
        cliente = crear_librebor() if servicio == "librebor" else crear_hunter()
        try:
            r = ejecutar(con, t.lote_id, plan, cliente, _cache(), max_creditos=t.topes[servicio], ficha=ficha,
                         avisar=lambda m: avisar(servicio, m))
        finally:
            cliente.cerrar()
        return (f"{r.consultadas} consultadas · {r.creditos:g} créditos · {r.con_personas} con alguien que decide ·"
                f" {r.emails_nuevos} emails nuevos" + _parada(r, "LibreBOR" if servicio == "librebor" else "Hunter"))

    return fase


def _fase_verificar(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.verificacion import ejecutar_verificacion, preparar
    from radar.verificadores import crear_verificador

    ficha = _ficha(con, t.lote_id)
    plan = preparar(con, t.lote_id, genericos=False, forzar=False, limite=t.limite,
                    alternativa=bool(ficha.get("alternativa_generico")))
    if not plan.pendientes:
        return "nada que verificar: no se ha gastado nada"
    v = crear_verificador(t.verificador)
    try:
        r = ejecutar_verificacion(con, t.lote_id, v, plan, max_creditos=t.topes["verificar"],
                                  avisar=lambda m: avisar(v.nombre, m))
    finally:
        v.cerrar()
    estados = " · ".join(f"{e} {r.estados[e]}" for e in ("verificado", "arriesgado", "invalido", "desconocido")
                         if r.estados.get(e))
    return (f"{r.comprobados} comprobados" + (f" ({estados})" if estados else "") + f" · {r.creditos:g} créditos"
            + _parada(r, v.nombre))


def _fase_exportar(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.exportar import exportar

    lote = con.execute("SELECT nombre, cliente FROM lotes WHERE id = ?", (t.lote_id,)).fetchone()
    r = exportar(con, t.lote_id, lote["nombre"], _ficha(con, t.lote_id), lote["cliente"], repetir=False)
    return (f"{r.filas_smartlead} contactos en smartlead.csv (solo verificados) · {r.empresas} empresas en"
            f" completo.csv · {r.descartadas} en descartes.csv · carpeta {r.carpeta}")


def _fase_puntuar(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.puntuacion import puntuar

    lote_id, limite = t.lote_id, t.limite
    cliente = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = _ficha(con, lote_id)
    grupos: dict[str, int] = {}
    for r in puntuar(con, lote_id, ficha, cliente):
        grupos[r.grupo] = grupos.get(r.grupo, 0) + 1
    return " · ".join(f"{g} {grupos[g]}" for g in ("A", "B", "C", "descartada") if grupos.get(g)) or "sin empresas"


def _fase_renderizar(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    import asyncio

    from radar.descarga.cliente import user_agent
    from radar.navegador import chromium, empresas_web_js, renderizar

    cache = _cache()
    pendientes = empresas_web_js(con, cache, t.lote_id, limite=t.limite)
    if not pendientes.empresas:
        return "ninguna portada hecha con JavaScript por pintar" + (
            f" ({pendientes.ya_renderizadas} ya pintadas)" if pendientes.ya_renderizadas else "")

    async def todo():
        async with chromium(user_agent(contacto())) as pintar:
            return await renderizar(con, cache, pendientes.empresas, pintar, avisar=avisar)

    try:
        r = asyncio.run(todo())
    except ImportError:
        return ("no se hizo: falta Playwright en este equipo (README, «Webs con JavaScript»); el resto del"
                " enriquecimiento sigue")
    except ErrorRadar as error:  # p. ej., Chromium sin instalar: es un paso opcional, no para lo demás
        return f"no se hizo: {error}; el resto del enriquecimiento sigue"
    return f"{r.pintadas} pintadas ({r.con_texto} ya con texto) · {r.fallidas} fallidas · {r.prohibidas} prohibidas por robots.txt"


def _fase_instagram(con: sqlite3.Connection, t: Trabajo, avisar: Avisar) -> str:
    from radar.fuentes import crear_serpapi
    from radar.instagram_busqueda import buscar_con_buscador, por_buscar_con_buscador

    empresas = por_buscar_con_buscador(con, t.lote_id)
    empresas = empresas[:t.limite] if t.limite else empresas
    if not empresas:
        return "ninguna empresa sin Instagram conocido por buscar: no se ha gastado nada"
    api = crear_serpapi()
    try:
        r = buscar_con_buscador(con, t.lote_id, empresas, api, max_creditos=t.topes["instagram"], avisar=avisar)
    finally:
        api.cerrar()
    if r["parada"] and (r["errores"] or "sin créditos" in r["parada"]):
        raise ErrorRadar(f"El buscador de Instagram paró: {r['parada']}. Quedan {r['sin_hacer']} sin buscar.")
    return (f"{r['consultas']} búsquedas · {r['creditos']:g} créditos · {r['con_propuesta']} con cuenta propuesta"
            " (las lee la extensión de Instagram)"
            + (f" · parada: {r['parada']} (quedan {r['sin_hacer']})" if r["parada"] else ""))


FASES: dict[str, Callable[[sqlite3.Connection, Trabajo, Avisar], str]] = {
    "renderizar": _fase_renderizar, "instagram": _fase_instagram,
    "buscar_web": _fase_buscar_web, "buscador": _fase_buscador, "perfil": _fase_perfil, "senales": _fase_senales,
    "decisores": _fase_decisores, "direcciones": _fase_direcciones, "borme": _fase_borme,
    "librebor": _fase_fuente("librebor"), "hunter": _fase_fuente("hunter"), "verificar": _fase_verificar,
    "puntuar": _fase_puntuar, "exportar": _fase_exportar,
}
assert set(FASES) == {p.id for p in PASOS}
