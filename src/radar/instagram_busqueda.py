"""Buscar el Instagram de las empresas sin web por su nombre, con la extensión de Instagram.

Decidido por el usuario el 2026-12-07 (docs/05, pendiente del abogado). Para las empresas del lote sin web
propia y sin Instagram conocido, la extensión abre la búsqueda de Instagram con el nombre de la tabla y manda
al panel las cuentas que salen (usuario y nombre de la cuenta). Aquí solo se guardan las que encajan con el
nombre de la empresa (`encaja`): quedan propuestas y la extensión lee enseguida la mejor. Del resto de
cuentas no se guarda nada.

- Si el teléfono de la tabla sale en el perfil (bio o teléfono de contacto), la cuenta se confirma sola.
- Si no, una persona la confirma o la descarta en el panel (lote → Buscar webs). Mientras, sus cifras no
  cuentan en las señales ni en las medianas del lote.
- Si la cuenta enlaza una web: con la cuenta confirmada se asigna como su web (si nadie más la tiene); si
  no, queda por confirmar en Buscar webs.
"""

import json
import re
import sqlite3
from datetime import date

from radar.buscar_web import (_VACIAS, _palabras, asignar_web, de_otra_empresa, motivo_no_valido, telefono_en)
from radar.db import ahora
from radar.dominios import normalizar_dominio, plataforma_de
from radar.errores import ErrorRadar
from radar.instagram_extension import USUARIO_VALIDO
from radar.nombres import sin_tildes

MAX_CUENTAS = 200  # cuentas que se aceptan de una búsqueda
MAX_PROPUESTAS = 3  # cuentas que se guardan por empresa
MAX_RESULTADOS = 3  # solo se miran los 3 primeros resultados de cada búsqueda (decidido por el usuario el 2026-12-09)
MAX_CONSULTA = 80
# Palabras que no distinguen a una empresa de otra: para encajar hacen falta las demás.
GENERICAS = frozenset({
    "inmobiliaria", "inmobiliarias", "inmobiliario", "inmo", "inmuebles", "agencia", "agencias", "servicios",
    "gestion", "gestiones", "grupo", "real", "estate", "realestate", "casa", "casas", "pisos", "viviendas",
    "propiedades", "ofertas", "venta", "ventas", "alquiler", "alquileres", "consulting", "asesores", "asesoria",
    "oficina", "fincas", "hogar", "home", "homes", "properties", "property", "inversiones", "promociones",
    "construcciones", "administracion", "administraciones", "clinica", "dental", "estudio", "centro", "spain",
    "espana", "sociedad", "limitada", "the",
})


def palabras(nombre: str | None) -> list[str]:
    """Las palabras con las que se compara un nombre: sin tildes, sin forma jurídica ni palabras vacías."""
    return [p for p in _palabras(nombre or "") if p not in _VACIAS and len(p) >= 3]


def nombre_principal(nombre: str | None) -> str:
    """El nombre sin lo que va tras un guion, una barra o un paréntesis, que suele ser la oficina
    ("LÓPEZ de inmuebles - centro" → "LÓPEZ de inmuebles"). Si no queda nada, el entero."""
    principal = re.split(r"\s+[-–—|·]\s+|\s*[(|·]", nombre or "")[0].strip()
    return principal if palabras(principal) else (nombre or "")


def consulta(nombre: str | None) -> str:
    """Lo que se escribe en la búsqueda de Instagram: el nombre de la tabla, sin forma jurídica ni oficina."""
    texto = " ".join(" ".join(_palabras(nombre_principal(nombre))).split())
    return texto[:MAX_CONSULTA].strip()


def marca_web(dominio: str | None) -> str | None:
    """El nombre de su web, para la segunda búsqueda: "pisos-ejemplo.com" → "pisosejemplo". None si es corto
    o es una palabra suelta del sector o genérica (inmobiliaria.es, pisos.com): encajaría con cualquier cuenta."""
    from radar import emails as em
    from radar.decisores import _marca

    marca = re.sub(r"[^a-z0-9]", "", _marca(dominio).lower()) if dominio else ""
    if len(marca) < 5 or marca in set(em.palabras_sector()) | GENERICAS:
        return None
    return marca


def encaja_con_la_web(dominio: str | None, usuario: str, nombre_cuenta: str | None) -> int | None:
    """1 si el nombre de su web sale entero en el usuario o en el nombre de la cuenta (@pisosejemplo,
    «Pisos Ejemplo»); None si no."""
    marca = marca_web(dominio)
    if marca is None:
        return None
    junto_usuario = re.sub(r"[^a-z0-9]", "", sin_tildes(usuario or "").lower())
    junto_cuenta = re.sub(r"[^a-z0-9]", "", sin_tildes(nombre_cuenta or "").lower())
    return 1 if marca in junto_usuario or marca in junto_cuenta else None


def encaja(nombre: str | None, usuario: str, nombre_cuenta: str | None) -> int | None:
    """Puntos si la cuenta encaja con el nombre de la empresa; None si no.

    Encaja si salen todas sus palabras distintivas (las que no están en GENERICAS; si todas lo son, todas),
    y todas en el mismo sitio: dentro del usuario ("solvia" en @solvia_alicante) o como palabras del nombre de
    la cuenta. Repartidas no vale: con «Locales Murcia», @murcia_underground («Locales de Ensayo…») no es
    (2026-12-09). Los puntos son cuántas de sus palabras salen, y uno más si el usuario o el nombre de la cuenta
    es el nombre entero (@franco_inmobiliaria gana a @francoinmobiliariaortiz). La oficina (lo que va tras un
    guion o un paréntesis) no hace falta que salga, pero suma puntos: entre varias cuentas de una franquicia,
    gana la de esa oficina."""
    principales = palabras(nombre_principal(nombre))
    todas = palabras(nombre)
    if not principales:
        return None
    clave = [p for p in principales if p not in GENERICAS] or principales
    usuario = sin_tildes(usuario or "").lower()
    trozos_usuario = set(re.split(r"[._]+", usuario))
    junto_usuario = re.sub(r"[^a-z0-9]", "", usuario)
    de_la_cuenta = set(palabras(nombre_cuenta))
    junto_cuenta = "".join(_palabras(nombre_cuenta or ""))

    def en_el_usuario(p: str) -> bool:
        return p in trozos_usuario or (len(p) >= 4 and p in junto_usuario)

    def en_la_cuenta(p: str) -> bool:
        return p in de_la_cuenta or (len(p) >= 4 and p in junto_cuenta)

    if not (all(en_el_usuario(p) for p in clave) or all(en_la_cuenta(p) for p in clave)):
        return None
    entero = "".join(_palabras(nombre_principal(nombre)))
    exacto = len(entero) >= 4 and entero in (junto_usuario, junto_cuenta)
    return sum(en_el_usuario(p) or en_la_cuenta(p) for p in todas) + exacto


# --- Cola -----------------------------------------------------------------------------------------

def por_buscar(con: sqlite3.Connection, lote_id: int) -> list[dict]:
    """Empresas del lote sin Instagram conocido y con nombre. Primero las que no tienen web propia o cuya web
    bloquea a Radar con un antibots (decidido por el usuario el 2026-12-07); después, las que tienen web pero no
    enlaza ningún Instagram (2026-12-08, para no pagar SerpApi; solo si ya se calculó REDES_ENLAZADAS: sin ella
    no se sabe si lo enlaza). Una cuenta enlazada que no existe cuenta como ninguna (2026-12-09).

    Se busca el nombre (sin la oficina); si esa búsqueda no dio ninguna cuenta que encaje y la empresa tiene web,
    una segunda vez con el nombre de su web (pisosejemplo). La tarea lleva esa segunda consulta en "alternativa"
    para que la extensión la haga justo después si la primera no encaja."""
    from radar.instagram_extension import cuentas_inexistentes, usuario_de, usuario_vivo
    from radar.puntuacion import cargar_empresas
    from radar.senales.descarte import fichas_sin_negocio

    ids = [f[0] for f in con.execute(
        "SELECT e.id FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND (e.dominio IS NULL OR e.estado_perfil IN ('bloqueada_antibots', 'ok'))"
        " AND TRIM(COALESCE(e.nombre, '')) != '' ORDER BY e.id",
        (lote_id,))]
    if not ids:
        return []
    hechas: dict[int, list[tuple[str, int]]] = {}
    for f in con.execute("SELECT empresa_id, consulta, encajan FROM instagram_busquedas ORDER BY id"):
        hechas.setdefault(f[0], []).append((f[1] or "", f[2] or 0))
    con_cuenta = {f[0] for f in con.execute(
        "SELECT DISTINCT empresa_id FROM instagram_candidatos WHERE resultado != 'descartada'")}
    inexistentes = cuentas_inexistentes(con)
    sin_negocio = fichas_sin_negocio(con, lote_id)  # fichas vacías o de edificios: no hay cuenta que buscar
    sin_web, con_web = [], []
    for e in cargar_empresas(con, lote_id, ids):
        if e.excluida or e.id in sin_negocio or e.id in con_cuenta or usuario_vivo(e, inexistentes) is not None:
            continue
        web_legible = e.fila.get("dominio") and e.fila.get("estado_perfil") == "ok"
        if web_legible and usuario_de(e) is None:  # si enlaza una que no existe, ya se sabe lo que enlaza
            redes = e.senales.get("REDES_ENLAZADAS")
            if redes is None or not isinstance(redes.valor, list):
                continue  # su web aún no se ha mirado (o no se pudo): quizá lo enlaza
        texto = siguiente_consulta(e.fila.get("nombre"), e.fila.get("dominio"), hechas.get(e.id, []))
        if texto:
            tarea = {"tipo": "buscar", "empresa_id": e.id, "nombre": e.fila.get("nombre") or "", "consulta": texto}
            # Si la primera no encaja, la extensión busca enseguida el nombre de su web.
            alternativa = siguiente_consulta(e.fila.get("nombre"), e.fila.get("dominio"),
                                             hechas.get(e.id, []) + [(texto, 0)])
            if alternativa:
                tarea["alternativa"] = alternativa
            (con_web if web_legible else sin_web).append(tarea)
    return sin_web + con_web


def siguiente_consulta(nombre: str | None, dominio: str | None, hechas: list[tuple[str, int]]) -> str | None:
    """Qué buscar ahora: el nombre si no se ha buscado nada; el nombre de su web si lo anterior no dio ninguna
    cuenta que encaje y aún no se buscó; si no, nada (como mucho dos búsquedas por empresa)."""
    if not hechas:
        return consulta(nombre) or marca_web(dominio)
    marca = marca_web(dominio)
    ya = {re.sub(r"[^a-z0-9]", "", sin_tildes(c).lower()) for c, _n in hechas}
    if any(n for _c, n in hechas) or marca is None or len(hechas) >= 2:
        return None
    if any(marca in c for c in ya):  # la primera ya fue el nombre de la web (o lo contenía)
        return None
    return marca


def candidata(con: sqlite3.Connection, empresa_id: int) -> str | None:
    """La cuenta propuesta o confirmada por la búsqueda (primero la confirmada)."""
    fila = con.execute(
        "SELECT usuario FROM instagram_candidatos WHERE empresa_id = ? AND resultado IN ('confirmada', 'propuesta')"
        " ORDER BY resultado = 'confirmada' DESC, id LIMIT 1", (empresa_id,)).fetchone()
    return fila[0] if fila else None


def estado_candidata(con: sqlite3.Connection, empresa_id: int, usuario: str) -> str | None:
    """propuesta, confirmada o descartada si la cuenta salió de la búsqueda por el nombre; None si no."""
    fila = con.execute("SELECT resultado FROM instagram_candidatos WHERE empresa_id = ? AND LOWER(usuario) = LOWER(?)",
                       (empresa_id, usuario)).fetchone()
    return fila[0] if fila else None


# --- Lo que manda la extensión ------------------------------------------------------------------------

def _cuentas(cuerpo: dict) -> list[dict]:
    cuentas = cuerpo.get("cuentas")
    if not isinstance(cuentas, list) or len(cuentas) > MAX_CUENTAS:
        raise ErrorRadar("Dato no válido: cuentas")
    salida, vistas = [], set()
    for c in cuentas:
        if not isinstance(c, dict):
            raise ErrorRadar("Dato no válido: cuenta")
        usuario = str(c.get("usuario") or "").lstrip("@")
        nombre = c.get("nombre")
        if not USUARIO_VALIDO.fullmatch(usuario) or (nombre is not None and not isinstance(nombre, str)):
            raise ErrorRadar("Dato no válido: cuenta")
        if usuario.lower() in vistas:
            continue
        vistas.add(usuario.lower())
        salida.append({"usuario": usuario, "nombre": " ".join((nombre or "").split())[:120] or None})
    return salida


def guardar_busqueda(con: sqlite3.Connection, empresa_id: int, cuerpo: dict) -> tuple[str, list[dict]]:
    """Guarda las cuentas que encajan con el nombre (como mucho MAX_PROPUESTAS). Devuelve (resumen, perfiles
    que la extensión debe leer ahora: la mejor propuesta)."""
    if cuerpo.get("estado") != "resultados":
        raise ErrorRadar("Estado no válido")
    empresa = con.execute("SELECT nombre, dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if empresa is None:
        raise ErrorRadar("No existe esa empresa")
    cuentas = _cuentas(cuerpo)[:MAX_RESULTADOS]  # solo deciden los primeros resultados, en su orden
    texto = " ".join(str(cuerpo.get("consulta") or "").split())[:200] or consulta(empresa["nombre"])
    puntuadas = [(puntos, i, c) for i, c in enumerate(cuentas)
                 if (puntos := encaja(empresa["nombre"], c["usuario"], c["nombre"])
                     or encaja_con_la_web(empresa["dominio"], c["usuario"], c["nombre"])) is not None]
    mejores = [c for _p, _i, c in sorted(puntuadas, key=lambda x: (-x[0], x[1]))][:MAX_PROPUESTAS]
    with con:
        con.execute("INSERT INTO instagram_busquedas (empresa_id, consulta, cuentas, encajan, buscada_en)"
                    " VALUES (?, ?, ?, ?, ?)", (empresa_id, texto, len(cuentas), len(mejores), ahora()))
        for c in mejores:
            con.execute("INSERT OR IGNORE INTO instagram_candidatos (empresa_id, usuario, nombre, resultado, detalle,"
                        " creado_en) VALUES (?, ?, ?, 'propuesta', ?, ?)",
                        (empresa_id, c["usuario"], c["nombre"], f"encaja con su nombre (búsqueda «{texto}»)",
                         ahora()))
    leer = [{"tipo": "perfil", "empresa_id": empresa_id, "usuario": c["usuario"]} for c in mejores
            if estado_candidata(con, empresa_id, c["usuario"]) == "propuesta"][:1]
    resumen = f"{len(cuentas)} cuentas en la búsqueda · {len(mejores)} encajan con el nombre"
    if leer:
        resumen += f" · se lee @{leer[0]['usuario']}"
    return resumen, leer


def _misma_web(web: str | None, dominio: str | None) -> bool:
    """True si la web que enlaza el perfil es el dominio de la empresa (o un subdominio suyo)."""
    enlazada = normalizar_dominio(web) if web else None
    return bool(enlazada and dominio and (enlazada == dominio or enlazada.endswith("." + dominio)))


def confirmar_si_coincide(con: sqlite3.Connection, empresa_id: int, usuario: str, datos: dict | None,
                          telefono_leido: str | None) -> str | None:
    """Tras leer una cuenta propuesta: la confirma si el teléfono de la tabla sale en su perfil o si enlaza la web
    de la empresa (las que tienen web con antibots). Devuelve el motivo, o None si no la confirma."""
    fila = con.execute("SELECT telefono, dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    textos = [(datos or {}).get("biografia") or "", telefono_leido or ""]
    tel = next((t for texto in textos if (t := telefono_en(texto, fila["telefono"] if fila else None))), None)
    if tel is not None:
        motivo, detalle = "su teléfono sale en el perfil", f"su teléfono {tel} sale en su perfil"
    elif fila is not None and _misma_web((datos or {}).get("web"), fila["dominio"]):
        motivo = detalle = f"enlaza su web {fila['dominio']}"
    else:
        return None
    with con:
        con.execute("UPDATE instagram_candidatos SET resultado = 'confirmada', detalle = ? WHERE empresa_id = ?"
                    " AND LOWER(usuario) = LOWER(?)", (detalle, empresa_id, usuario))
        con.execute("UPDATE instagram_candidatos SET resultado = 'descartada', detalle = 'se confirmó otra cuenta'"
                    " WHERE empresa_id = ? AND LOWER(usuario) != LOWER(?) AND resultado = 'propuesta'",
                    (empresa_id, usuario))
    return motivo


def proponer_web(con: sqlite3.Connection, empresa_id: int, usuario: str, web: str | None, fiable: bool) -> str | None:
    """La web que enlaza su Instagram, para una empresa sin web. Con una cuenta fiable (confirmada o anotada)
    se asigna sola si nadie más la tiene; si no, queda por confirmar. Devuelve qué se hizo, o None."""
    fila = con.execute("SELECT dominio, web_marca FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    dominio = normalizar_dominio(web) if web else None
    if fila is None or fila["dominio"] is not None or fila["web_marca"] is not None or dominio is None:
        return None
    if plataforma_de(dominio) or con.execute(
            "SELECT 1 FROM webs_buscadas WHERE empresa_id = ? AND metodo = 'instagram' AND dominio = ?",
            (empresa_id, dominio)).fetchone():
        return None
    detalle = f"la enlaza su Instagram @{usuario} "
    if fiable and motivo_no_valido(con, dominio, empresa_id) is None:
        asignar_web(con, empresa_id, dominio, "instagram", detalle)
        return f"web asignada: {dominio}"
    if motivo := motivo_no_valido(con, dominio, empresa_id, compartida=True):
        resultado, detalle = "rechazada", f"{detalle}; {motivo}"
    else:
        otra = de_otra_empresa(con, dominio, empresa_id)
        resultado, detalle = "por_confirmar", detalle + (f" ({otra}: ¿la web de su marca?)" if otra else "")
    with con:
        con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en,"
                    " url) VALUES (?, ?, ?, ?, ?, 'instagram', ?, ?)",
                    (empresa_id, dominio, resultado, "media" if resultado == "por_confirmar" else None, detalle[:300],
                     ahora(), web[:500]))
    return f"web por confirmar: {dominio}" if resultado == "por_confirmar" else None


# --- Panel -----------------------------------------------------------------------------------------

def confirmar(con: sqlite3.Connection, empresa_id: int, usuario: str) -> str:
    """Una persona confirma en el panel que la cuenta es de la empresa: sus cifras pasan a contar."""
    from radar.instagram_extension import guardar_revision_de

    if estado_candidata(con, empresa_id, usuario) is None:
        raise ErrorRadar("Esa cuenta no está propuesta para esta empresa")
    with con:
        con.execute("UPDATE instagram_candidatos SET resultado = 'confirmada', detalle = 'confirmada a mano en el"
                    " panel' WHERE empresa_id = ? AND LOWER(usuario) = LOWER(?)", (empresa_id, usuario))
        con.execute("UPDATE instagram_candidatos SET resultado = 'descartada', detalle = 'se confirmó otra cuenta'"
                    " WHERE empresa_id = ? AND LOWER(usuario) != LOWER(?) AND resultado = 'propuesta'",
                    (empresa_id, usuario))
    texto = f"@{usuario} es su Instagram."
    lectura = con.execute("SELECT resultado, datos_json, leida_en FROM instagram_lecturas WHERE empresa_id = ?"
                          " AND LOWER(usuario) = LOWER(?) ORDER BY leida_en DESC, id DESC LIMIT 1",
                          (empresa_id, usuario)).fetchone()
    if lectura is not None and lectura["resultado"] in ("leida", "privada") and lectura["datos_json"]:
        datos = json.loads(lectura["datos_json"])
        guardar_revision_de(con, empresa_id, lectura["resultado"], datos, date.fromisoformat(lectura["leida_en"][:10]))
        if hecho := proponer_web(con, empresa_id, usuario, datos.get("web"), True):
            texto += f" {hecho[0].upper()}{hecho[1:]}."
    else:
        texto += " La extensión la leerá en su próxima vuelta."
    return texto


def descartar(con: sqlite3.Connection, empresa_id: int, usuario: str) -> str:
    """Una persona dice que la cuenta no es de la empresa: se borra lo leído de ella."""
    if estado_candidata(con, empresa_id, usuario) != "propuesta":
        raise ErrorRadar("Esa cuenta no está propuesta para esta empresa")
    with con:
        con.execute("UPDATE instagram_candidatos SET resultado = 'descartada', detalle = 'descartada a mano en el"
                    " panel' WHERE empresa_id = ? AND LOWER(usuario) = LOWER(?)", (empresa_id, usuario))
        con.execute("DELETE FROM instagram_lecturas WHERE empresa_id = ? AND LOWER(usuario) = LOWER(?)",
                    (empresa_id, usuario))
        con.execute("UPDATE webs_buscadas SET resultado = 'rechazada', detalle = detalle || ' (cuenta descartada)'"
                    " WHERE empresa_id = ? AND metodo = 'instagram' AND resultado = 'por_confirmar'"
                    " AND INSTR(LOWER(detalle) || ' ', ?) > 0", (empresa_id, f"@{usuario.lower()} "))
    return f"@{usuario} descartada: no es su Instagram."


# --- Con un buscador (SerpApi, docs/06 ampliación 12) -------------------------------------------------
# Para las empresas con nombre y sin Instagram conocido (su web no lo enlaza o no tienen web), una búsqueda de
# pago en SerpApi («site:instagram.com nombre municipio», 1 crédito). De los resultados solo cuentan los perfiles
# (instagram.com/<usuario>/) y, de ellos, los que encajan con el nombre, como en la búsqueda de la extensión:
# quedan propuestos y la extensión los lee. Radar no abre instagram.com: solo lee la respuesta de SerpApi.

NO_SON_PERFILES = frozenset({"p", "reel", "reels", "explore", "stories", "accounts", "tv", "direct", "about",
                             "developer", "legal", "web", "popular", "directory"})
_TITULO = re.compile(r"^(.*?)\s*\(@([A-Za-z0-9._]{1,30})\)")


def consulta_buscador(nombre: str | None, municipio: str | None) -> str:
    """Lo que se busca en SerpApi: el nombre (sin forma jurídica) y el municipio."""
    texto = consulta(nombre)
    return " ".join(x for x in ("site:instagram.com", texto, (municipio or "").strip()) if x) if texto else ""


def cuentas_de_resultados(enlaces: list[dict]) -> list[dict]:
    """Perfiles de Instagram de los resultados del buscador, en su orden: {usuario, nombre}."""
    from urllib.parse import urlsplit

    cuentas = []
    for enlace in enlaces:
        partes = urlsplit(str(enlace.get("link") or ""))
        host = (partes.hostname or "").removeprefix("www.")
        tramos = [t for t in partes.path.split("/") if t]
        if host != "instagram.com" or not tramos or tramos[0].lower() in NO_SON_PERFILES:
            continue
        usuario = tramos[0]
        if not USUARIO_VALIDO.fullmatch(usuario):
            continue
        titulo = _TITULO.match(str(enlace.get("title") or ""))
        nombre = titulo.group(1) if titulo and titulo.group(2).lower() == usuario.lower() else None
        cuentas.append({"usuario": usuario, "nombre": nombre or None})
    return cuentas


def por_buscar_con_buscador(con: sqlite3.Connection, lote_id: int) -> list[dict]:
    """Empresas del lote con nombre, sin Instagram conocido (o con uno enlazado que no existe), sin cuenta
    propuesta y sin buscar todavía."""
    from radar.instagram_extension import cuentas_inexistentes, usuario_vivo
    from radar.puntuacion import cargar_empresas
    from radar.senales.descarte import fichas_sin_negocio

    inexistentes = cuentas_inexistentes(con)
    sin_negocio = fichas_sin_negocio(con, lote_id)  # fichas vacías o de edificios: no gastar créditos en ellas

    ids = [f[0] for f in con.execute(
        "SELECT e.id FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND TRIM(COALESCE(e.nombre, '')) != '' ORDER BY e.id", (lote_id,))
        if f[0] not in sin_negocio]
    if not ids:
        return []
    buscadas = {f[0] for f in con.execute("SELECT DISTINCT empresa_id FROM instagram_busquedas")}
    con_cuenta = {f[0] for f in con.execute(
        "SELECT DISTINCT empresa_id FROM instagram_candidatos WHERE resultado != 'descartada'")}
    municipios = {f["id"]: f["municipio"] for f in con.execute(
        f"SELECT id, municipio FROM empresas WHERE id IN ({', '.join('?' * len(ids))})", ids)}
    salida = []
    for e in cargar_empresas(con, lote_id, ids):
        if e.excluida or e.id in buscadas or e.id in con_cuenta or usuario_vivo(e, inexistentes) is not None:
            continue
        texto = consulta_buscador(e.fila.get("nombre"), municipios.get(e.id))
        if texto:
            salida.append({"empresa_id": e.id, "nombre": e.fila.get("nombre") or "", "consulta": texto})
    return salida


def buscar_con_buscador(con: sqlite3.Connection, lote_id: int, empresas: list[dict], api, *, max_creditos: float,
                        avisar=lambda *_: None) -> dict:
    """Una búsqueda por empresa hasta `max_creditos`; guarda las cuentas que encajan (guardar_busqueda)."""
    from radar.fuentes.cliente import ErrorFuente, SinCreditos, TiempoAgotado

    resumen = {"consultas": 0, "creditos": 0.0, "con_propuesta": 0, "errores": 0, "parada": None, "sin_hacer": 0}
    for i, e in enumerate(empresas):
        if resumen["creditos"] + 1 > max_creditos:
            resumen["parada"] = f"se alcanzó el límite de {max_creditos:g} créditos"
            resumen["sin_hacer"] = len(empresas) - i
            break
        try:
            resultado = api.buscar(e["consulta"])
            creditos, enlaces = resultado.creditos, resultado.enlaces
        except TiempoAgotado as error:  # pudo cobrarse
            creditos, enlaces = 1.0, None
            resumen["errores"] += 1
            avisar(e["nombre"], str(error))
        except ErrorFuente as error:
            resumen["parada"] = f"sin créditos: {error}" if isinstance(error, SinCreditos) else str(error)
            resumen["errores"] += not isinstance(error, SinCreditos)
            resumen["sin_hacer"] = len(empresas) - i
            break
        resumen["consultas"] += 1
        resumen["creditos"] += creditos
        if creditos:
            with con:
                con.execute("INSERT INTO creditos (verificador, email_id, cantidad, lote_id, gastado_en)"
                            " VALUES ('serpapi', NULL, ?, ?, ?)", (creditos, lote_id, ahora()))
        if enlaces is None:
            continue
        texto, _leer = guardar_busqueda(con, e["empresa_id"], {
            "estado": "resultados", "consulta": f"SerpApi: {e['consulta']}", "cuentas": cuentas_de_resultados(enlaces)})
        propuesta = candidata(con, e["empresa_id"])
        resumen["con_propuesta"] += propuesta is not None
        avisar(e["nombre"], f"{texto}" + (f" · propuesta @{propuesta}" if propuesta else ""))
    return resumen
