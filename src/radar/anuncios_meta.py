"""Biblioteca de anuncios de Meta (`radar anuncios-meta`; docs/05 y docs/08).

Para cada empresa del lote busca en facebook.com/ads/library (España, todos los anuncios, activos e inactivos) por
su nombre y, si ninguno de los resultados es suyo, por el nombre de su web. Solo guarda los anuncios cuyo anunciante
es la empresa, con su estado, fechas, texto y, si tienen la sección «Transparencia de la UE», el alcance y el
desglose por ubicación, edad y sexo. Va a una empresa cada 10 segundos, sin sesión, y se para si Facebook pide
iniciar sesión o verificar la cuenta.

El robots.txt de facebook.com prohíbe esa ruta a todos los robots; el permiso del abogado (docs/05, 2026-12-09)
cubre solo esta ruta. Las funciones de texto de este módulo no tocan la red: se prueban con fixtures.
"""

import asyncio
import json
import random
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlsplit

BIBLIOTECA = "https://www.facebook.com/ads/library/"
PAUSA_MIN, PAUSA_MAX = 10.0, 10.0  # segundos entre una empresa y la siguiente (10 justos desde el 2026-12-09)
MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
         "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}
RE_ID = re.compile(r"Identificador de la biblioteca:\s*(\d+)")
RE_FECHA = re.compile(r"(\d{1,2}) (ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)\.? (\d{4})")
RE_EDAD = re.compile(r"^(\d{2}-\d{2}|\d{2}\+)$")
ESTADOS = {"Activo": "activo", "Inactivo": "inactivo"}
SEXOS = {"Hombre", "Mujer", "Desconocido"}
# Líneas que cierran el texto de un anuncio dentro de su tarjeta.
CIERRA_TEXTO = ("Ver detalles", "Transparencia de la UE", "Plataformas", "Categorías", "Abrir menú desplegable",
                "usan este contenido", "Este anuncio tiene varias versiones", "En circulación desde")
PANTALLAS_DE_CUENTA = ("login", "checkpoint", "recover", "two_step")


def url_busqueda(nombre: str, activos_solo: bool = False) -> str:
    """Búsqueda por palabra clave en España, con los mismos filtros que usa una persona."""
    parametros = {
        "active_status": "active" if activos_solo else "all",
        "ad_type": "all", "country": "ES", "is_targeted_country": "false", "media_type": "all",
        "q": nombre, "search_type": "keyword_unordered",
        "sort_data[direction]": "desc", "sort_data[mode]": "total_impressions",
    }
    return BIBLIOTECA + "?" + urlencode(parametros, quote_via=quote)


def url_anuncio(biblioteca_id: str) -> str:
    return BIBLIOTECA + "?" + urlencode({"id": biblioteca_id})


def es_de_biblioteca(url: str) -> bool:
    """Lo único que se visita en facebook.com: la Biblioteca de anuncios."""
    ruta = urlsplit(url)
    return ruta.hostname in ("www.facebook.com", "facebook.com") and ruta.path.startswith("/ads/library")


def fechas(texto: str) -> list[date]:
    """Todas las fechas de una línea («31 mar 2026 - 25 abr 2026» → dos; «6 may. 2026» con punto también)."""
    return [date(int(a), MESES[m], int(d)) for d, m, a in RE_FECHA.findall(texto)]


def _lineas(texto: str) -> list[str]:
    """Líneas sin espacios ni el carácter invisible que Meta pone entre bloques."""
    limpias = (l.replace("​", "").strip() for l in texto.splitlines())
    return [l for l in limpias if l]


@dataclass
class Tarjeta:
    biblioteca_id: str
    estado: str                       # 'activo' | 'inactivo'
    inicio: date | None = None
    fin: date | None = None
    transparencia_ue: bool = False
    anunciante: str | None = None     # la página que paga el anuncio, justo antes de «Publicidad»
    texto: str = ""                   # el texto del anuncio tal como sale en su tarjeta


def tarjetas(texto: str) -> list[Tarjeta]:
    """Anuncios de una página de resultados, a partir del texto que pinta (una tarjeta empieza en «Activo» o
    «Inactivo», seguido de su «Identificador de la biblioteca», las fechas, el anunciante y el texto)."""
    salida: list[Tarjeta] = []
    actual: dict | None = None
    anterior = ""
    en_texto = False

    def cerrar() -> None:
        if actual and actual["id"]:
            salida.append(Tarjeta(actual["id"], ESTADOS[actual["estado"]],
                                  actual["fechas"][0] if actual["fechas"] else None,
                                  actual["fechas"][1] if len(actual["fechas"]) > 1 else None,
                                  actual["ue"], actual["anunciante"], "\n".join(actual["texto"])))

    for linea in _lineas(texto):
        if linea in ESTADOS:
            cerrar()
            actual = {"estado": linea, "id": None, "fechas": [], "ue": False, "anunciante": None, "texto": []}
            en_texto = False
        elif actual is None:
            pass
        elif (m := RE_ID.search(linea)) and actual["id"] is None:
            actual["id"] = m.group(1)
            en_texto = False
        elif linea == "Publicidad":
            if actual["anunciante"] is None:
                actual["anunciante"] = anterior
            en_texto = True
        elif en_texto and not linea.startswith(CIERRA_TEXTO):
            actual["texto"].append(linea)
        else:
            en_texto = False
            if linea == "Transparencia de la UE":
                actual["ue"] = True
            elif RE_FECHA.search(linea) and len(actual["fechas"]) < 2:
                actual["fechas"] = (actual["fechas"] + fechas(linea))[:2]
        anterior = linea
    cerrar()
    return salida


# Palabras que describen el tipo de negocio y no distinguen a una empresa de otra.
GENERICAS = {"de", "del", "la", "las", "el", "los", "y", "e", "sl", "slu", "sa", "s", "l", "inmobiliaria",
             "inmobiliarias", "inmuebles", "servicios", "grupo", "agencia", "agencias"}


def _tokens(texto: str) -> list[str]:
    sin_acentos = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode("ascii")
    return re.findall(r"[a-z0-9]+", sin_acentos)


# Palabras que un anunciante añade a su nombre sin que lo distingan («Habitalia Alicante. Servicios inmobiliarios»).
# También los portales con los que una agencia anuncia («fotocasa.es con Inmotasa»).
RELLENO_ANUNCIANTE = GENERICAS | {"inmobiliarios", "inmobiliario", "para", "en", "tu", "su", "con", "por", "real",
                                  "estate", "state", "homes", "home", "fotocasa", "idealista", "es", "com"}


def es_de_empresa(anunciante: str | None, empresa: str) -> bool:
    """El anunciante es la empresa si contiene todas sus palabras distintivas («Habitalia Alicante» sale en
    «Habitalia Alicante. Servicios inmobiliarios»; «Habitalia Valencia» no) y estas son al menos la mitad de las
    suyas: «Propietarios» no es «Gesmontes I Soluciones Para Propietarios de Fincas». Sin palabras distintivas,
    compara el nombre completo."""
    if not anunciante:
        return False
    distintivas = [t for t in _tokens(empresa) if t not in GENERICAS] or _tokens(empresa)
    tokens_anunciante = _tokens(anunciante)
    if not all(t in set(tokens_anunciante) for t in distintivas):
        return False
    propias = {t for t in tokens_anunciante if t not in RELLENO_ANUNCIANTE and len(t) > 1 and not t.isdigit()}
    return len(propias) <= 2 * len(set(distintivas))


def palabras_de_busqueda(nombre: str, dominio: str | None) -> list[str]:
    """Primero el nombre de la empresa; si no aparece, el nombre de su web sin «www» ni extensión."""
    claves = [nombre]
    if dominio:
        base = dominio.lower().removeprefix("www.").split(".")[0].strip()
        if base and base != nombre.lower():
            claves.append(base)
    return claves


@dataclass
class Segmento:
    ubicacion: str
    rango_edad: str
    sexo: str
    alcance: int | None
    alcance_texto: str


@dataclass
class Detalle:
    alcance_ue: str | None = None
    impresiones_ue: str | None = None
    segmentos: list[Segmento] = field(default_factory=list)


def segmentos(texto: str) -> list[Segmento]:
    """Filas de «Alcance por ubicación, edad y sexo»: Ubicación, Rango de edad, Sexo y Alcance, en bloques de 4."""
    lineas = _lineas(texto)
    if "Alcance por ubicación, edad y sexo" not in lineas:
        return []
    i = lineas.index("Alcance por ubicación, edad y sexo") + 1
    while i < len(lineas) and lineas[i] != "Ubicación":
        i += 1
    i += 4  # cabecera: Ubicación, Rango de edad, Sexo, Alcance
    salida: list[Segmento] = []
    while i + 3 < len(lineas) and lineas[i + 2] in SEXOS and RE_EDAD.match(lineas[i + 1]):
        salida.append(Segmento(lineas[i], lineas[i + 1], lineas[i + 2],
                               valor_entero(lineas[i + 3]), lineas[i + 3]))
        i += 4
    return salida


def detalle(texto: str) -> Detalle:
    """Cifras de la sección «Transparencia de la UE» de un anuncio: el valor va en la línea de después de su
    título («Alcance», «Impresiones»)."""
    lineas = _lineas(texto)
    salida = Detalle(segmentos=segmentos(texto))

    def valor(titulo: str) -> str | None:
        for i, linea in enumerate(lineas[:-1]):
            if linea == titulo:
                return lineas[i + 1]
        return None

    salida.alcance_ue = valor("Alcance")
    salida.impresiones_ue = valor("Impresiones")
    return salida


def valor_entero(texto: str | None) -> int | None:
    """«23.550», «23 550» (con espacio o espacio fino) → 23550. Los rangos («1 mil - 5 mil») devuelven None."""
    if not texto:
        return None
    limpio = re.sub(r"[.\s  ]", "", texto)
    return int(limpio) if limpio.isdigit() else None


def guardar(con: sqlite3.Connection, empresa_id: int, anuncios: list[Tarjeta],
            cifras: dict[str, Detalle], visto_en: str) -> tuple[int, int]:
    """Guarda o actualiza los anuncios de una empresa. Devuelve (nuevos, ya estaban)."""
    nuevos = ya = 0
    with con:
        for a in anuncios:
            c = cifras.get(a.biblioteca_id)
            if con.execute("SELECT 1 FROM anuncios_meta WHERE biblioteca_id = ?", (a.biblioteca_id,)).fetchone():
                ya += 1
            else:
                nuevos += 1
            con.execute(
                "INSERT INTO anuncios_meta (empresa_id, biblioteca_id, estado, inicio, fin, transparencia_ue,"
                " alcance_ue, impresiones_ue, anunciante, texto, visto_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(biblioteca_id) DO UPDATE SET estado = excluded.estado, inicio = excluded.inicio,"
                " fin = excluded.fin, transparencia_ue = excluded.transparencia_ue, anunciante = excluded.anunciante,"
                " texto = excluded.texto, alcance_ue = COALESCE(excluded.alcance_ue, anuncios_meta.alcance_ue),"
                " impresiones_ue = COALESCE(excluded.impresiones_ue, anuncios_meta.impresiones_ue),"
                " visto_en = excluded.visto_en",
                (empresa_id, a.biblioteca_id, a.estado, a.inicio.isoformat() if a.inicio else None,
                 a.fin.isoformat() if a.fin else None, int(a.transparencia_ue),
                 c.alcance_ue if c else None, c.impresiones_ue if c else None, a.anunciante, a.texto, visto_en))
            if c is not None and c.segmentos:
                anuncio_id = con.execute("SELECT id FROM anuncios_meta WHERE biblioteca_id = ?",
                                         (a.biblioteca_id,)).fetchone()[0]
                con.execute("DELETE FROM anuncios_meta_segmentos WHERE anuncio_id = ?", (anuncio_id,))
                con.executemany(
                    "INSERT INTO anuncios_meta_segmentos (anuncio_id, ubicacion, rango_edad, sexo, alcance,"
                    " alcance_texto) VALUES (?, ?, ?, ?, ?, ?)",
                    [(anuncio_id, s.ubicacion, s.rango_edad, s.sexo, s.alcance, s.alcance_texto)
                     for s in c.segmentos])
    return nuevos, ya


def pausa() -> float:
    return random.uniform(PAUSA_MIN, PAUSA_MAX)


def _pide_cuenta(url: str) -> bool:
    """Facebook nos manda a iniciar sesión o a verificar la cuenta: se para aquí, sin esquivarlo."""
    return any(p in url for p in PANTALLAS_DE_CUENTA)


class Bloqueo(Exception):
    """Facebook contesta «ningún anuncio» incluso a una empresa que sabemos que anuncia (el testigo): no es que
    nadie anuncie, es que no enseña resultados. Las búsquedas de la racha vuelven a la cola."""


# Visto el 2026-12-10: desde una hora, la Biblioteca contestó «No hay ningún anuncio» a todo (1.527 empresas
# seguidas, cuando antes anunciaba una de cada seis). Una página así no se distingue de una empresa que de verdad no
# anuncia; por eso, tras TESTIGO_CADA «sin anuncios» seguidos, se busca una empresa que sí anuncia.
TESTIGO_CADA = 20


def testigo(con: sqlite3.Connection) -> tuple[int, str, str | None] | None:
    """La empresa con más anuncios suyos guardados (id, nombre, dominio), o None si aún no hay ninguna."""
    f = con.execute("SELECT e.id, e.nombre, e.dominio FROM anuncios_meta_busquedas b JOIN empresas e ON e.id ="
                    " b.empresa_id WHERE b.resultado = 'con_anuncios' AND e.nombre IS NOT NULL"
                    " ORDER BY b.anuncios DESC, e.id LIMIT 1").fetchone()
    return (f[0], f[1], f[2]) if f else None


async def comprobar_testigo(con: sqlite3.Connection, contexto, racha: list[int], avisar=print) -> None:
    """Busca el testigo. Si Facebook tampoco le enseña anuncios, devuelve a la cola las empresas de la racha (las
    «sin anuncios» seguidas) y lanza Bloqueo. Sin testigo no se comprueba nada."""
    t = testigo(con)
    if t is None:
        return
    pagina = await contexto.new_page()
    try:
        propios, _todos = await buscar_propios(pagina, t[1], palabras_de_busqueda(t[1], t[2]), avisar)
    finally:
        await pagina.close()
    if propios:
        avisar(f"Comprobación: {t[1]} sigue saliendo con anuncios; la racha sin anuncios es real")
        return
    devolver_a_la_cola(con, racha)
    raise Bloqueo(f"la Biblioteca no enseña ni los anuncios de {t[1]}; {len(racha)} empresas vuelven a la cola")


def devolver_a_la_cola(con: sqlite3.Connection, empresas: list[int]) -> int:
    """Olvida que estas empresas se buscaron sin anuncios, para que se vuelvan a buscar. Devuelve cuántas."""
    with con:
        return con.execute("DELETE FROM anuncios_meta_busquedas WHERE resultado = 'sin_anuncios' AND empresa_id IN"
                           " (SELECT value FROM json_each(?))", (json.dumps(empresas),)).rowcount


class PideCuenta(Exception):
    pass


async def _cargar_resultados(pagina) -> None:
    """Baja por la lista hasta que no salen más resultados (la página los carga al bajar)."""
    anterior = -1
    for _ in range(8):
        n = await pagina.get_by_text("Identificador de la biblioteca").count()
        if n == anterior:
            break
        anterior = n
        await pagina.mouse.wheel(0, 4000)
        await pagina.wait_for_timeout(2_000)


async def buscar_propios(pagina, nombre: str, claves: list[str], avisar) -> tuple[list[Tarjeta], list[Tarjeta]]:
    """Busca cada palabra clave hasta encontrar anuncios de la empresa. Devuelve (los suyos, todos los vistos)."""
    todos: list[Tarjeta] = []
    for clave in claves:
        await pagina.goto(url_busqueda(clave), wait_until="domcontentloaded", timeout=30_000)
        await pagina.wait_for_timeout(4_000)
        if _pide_cuenta(pagina.url):
            raise PideCuenta(pagina.url)
        await _cargar_resultados(pagina)
        todos = tarjetas(await pagina.inner_text("body"))
        propios = [a for a in todos if es_de_empresa(a.anunciante, nombre)]
        if propios:
            avisar(f"«{clave}»: {len(propios)} de {len(todos)} resultados son de {nombre}")
            return propios, todos
        avisar(f"«{clave}»: ninguno de los {len(todos)} resultados es de {nombre}; pruebo otra palabra")
    return [], todos


MAX_CIFRAS = 20  # anuncios por empresa de los que se abren las cifras (los más recientes): acota el tiempo y las visitas
MAX_DETALLES = 60  # detalles que se abren como mucho por empresa (también los de otros anunciantes de la lista)
MAX_MINUTOS_EMPRESA = 20  # una empresa que tarda más se deja como error y se reintenta más tarde


async def leer_cifras(pagina, propios: list[Tarjeta]) -> dict[str, Detalle]:
    """Abre «Ver detalles del anuncio» de los anuncios de la empresa con Transparencia de la UE (los MAX_CIFRAS más
    recientes) y lee su alcance y su desglose. Cada detalle se comprueba por su identificador antes de leer nada."""
    cifras: dict[str, Detalle] = {}
    con_ue = sorted((a for a in propios if a.transparencia_ue), key=lambda a: a.inicio or date.min, reverse=True)
    pendientes = {a.biblioteca_id for a in con_ue[:MAX_CIFRAS]}
    botones = pagina.get_by_role("button", name="Ver detalles del anuncio", exact=True)
    for k in range(min(await botones.count(), MAX_DETALLES)):
        if not pendientes:
            break
        await botones.nth(k).click()
        await pagina.wait_for_timeout(2_000)
        if _pide_cuenta(pagina.url):
            raise PideCuenta(pagina.url)
        dialogo = pagina.get_by_role("dialog").filter(has_text="Detalles del anuncio").first
        if not await dialogo.count():
            await pagina.keyboard.press("Escape")
            continue
        id_abierto = RE_ID.search(await dialogo.inner_text())
        if id_abierto and id_abierto.group(1) in pendientes:
            await asyncio.sleep(pausa())  # una cuenta con cifras cada 10 s, como el resto
            seccion = dialogo.get_by_text("Transparencia por ubicación", exact=True)
            if await seccion.count():
                await seccion.first.click()
                await pagina.wait_for_timeout(2_000)
            texto = await dialogo.inner_text()
            if "Alcance por ubicación, edad y sexo" not in texto:
                texto = await pagina.inner_text("body")
            cifras[id_abierto.group(1)] = detalle(texto)
            pendientes.discard(id_abierto.group(1))
        await pagina.keyboard.press("Escape")
        await pagina.wait_for_timeout(500)
    return cifras


MAX_INTENTOS = 3  # errores seguidos de una empresa: después ya no se reintenta sola
REINTENTO_HORAS = 6  # una empresa que dio error se vuelve a probar pasadas estas horas


def anotar(con: sqlite3.Connection, empresa_id: int, resultado: str, anuncios: int = 0,
           detalle: str | None = None) -> None:
    """Anota que la empresa ya se buscó (con anuncios, sin ellos o con error). Los errores suman intentos."""
    momento = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with con:
        con.execute(
            "INSERT INTO anuncios_meta_busquedas (empresa_id, resultado, anuncios, detalle, intentos, buscada_en)"
            " VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(empresa_id) DO UPDATE SET resultado = excluded.resultado,"
            " anuncios = excluded.anuncios, detalle = excluded.detalle, buscada_en = excluded.buscada_en,"
            " intentos = CASE WHEN excluded.resultado = 'error' AND anuncios_meta_busquedas.resultado = 'error'"
            " THEN anuncios_meta_busquedas.intentos + 1 ELSE 1 END",
            (empresa_id, resultado, anuncios, (detalle or "")[:300] or None, momento))


def pendientes(con: sqlite3.Connection, lote_id: int, ahora_utc: datetime | None = None) -> list[tuple[int, str, str | None]]:
    """Empresas del lote por buscar en la Biblioteca: las que nunca se buscaron y las que dieron error hace más de
    REINTENTO_HORAS (hasta MAX_INTENTOS). Sin las excluidas. (id, nombre, dominio), en orden."""
    from radar.exclusion import empresas_excluidas

    limite = ((ahora_utc or datetime.now(timezone.utc)) - timedelta(hours=REINTENTO_HORAS)).isoformat(timespec="seconds")
    excluidas = set(empresas_excluidas(con, lote_id))
    return [(f["id"], f["nombre"], f["dominio"]) for f in con.execute(
        "SELECT e.id, e.nombre, e.dominio FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " LEFT JOIN anuncios_meta_busquedas b ON b.empresa_id = e.id WHERE le.lote_id = ? AND e.nombre IS NOT NULL"
        " AND (b.empresa_id IS NULL OR (b.resultado = 'error' AND b.intentos < ? AND b.buscada_en <= ?))"
        " ORDER BY e.id", (lote_id, MAX_INTENTOS, limite)) if f["id"] not in excluidas]


async def recoger_empresa(con: sqlite3.Connection, contexto, empresa_id: int, nombre: str, dominio: str | None,
                          avisar=print) -> int:
    """Busca una empresa, guarda sus anuncios y anota la búsqueda. Devuelve cuántos anuncios suyos tiene.
    PideCuenta si Facebook pide iniciar sesión; cualquier otro error queda anotado y se vuelve a lanzar."""
    pagina = await contexto.new_page()
    try:
        return await asyncio.wait_for(_recoger(con, pagina, empresa_id, nombre, dominio, avisar),
                                      MAX_MINUTOS_EMPRESA * 60)
    except PideCuenta:
        raise
    except Exception as error:
        if isinstance(error, TimeoutError):
            error = TimeoutError(f"tardó más de {MAX_MINUTOS_EMPRESA} min")
        anotar(con, empresa_id, "error", detalle=str(error).splitlines()[0][:200] if str(error) else type(error).__name__)
        raise error
    finally:
        await pagina.close()


async def _recoger(con: sqlite3.Connection, pagina, empresa_id: int, nombre: str, dominio: str | None, avisar) -> int:
    """Lo que hace recoger_empresa, sin el límite de tiempo."""
    propios, todos = await buscar_propios(pagina, nombre, palabras_de_busqueda(nombre, dominio), avisar)
    if not propios:
        anotar(con, empresa_id, "sin_anuncios")
        avisar(f"{nombre}: ningún anuncio suyo con las palabras probadas")
        return 0
    cifras = await leer_cifras(pagina, propios)
    ids_propios = {a.biblioteca_id for a in propios}
    ajenos = [a.biblioteca_id for a in todos if a.biblioteca_id not in ids_propios]
    with con:  # lo que no es de la empresa no se guarda; si ya estaba de antes, se borra
        for ajeno in ajenos:
            con.execute("DELETE FROM anuncios_meta WHERE empresa_id = ? AND biblioteca_id = ?",
                        (empresa_id, ajeno))
    nuevos, _ya = guardar(con, empresa_id, propios, cifras,
                          datetime.now(timezone.utc).isoformat(timespec="seconds"))
    anotar(con, empresa_id, "con_anuncios", len(propios))
    avisar(f"{nombre}: {len(propios)} anuncios ({nuevos} nuevos, {len(ajenos)} de otros anunciantes descartados)")
    return len(propios)


async def recoger_lote(con: sqlite3.Connection, lote_id: int, identificador: str, *,
                       limite: int | None = None, avisar=print, parar=lambda: False) -> dict[str, int]:
    """Recorre las empresas del lote que faltan por buscar (una a una, con pausa) y guarda sus anuncios. Se para si
    Facebook pide cuenta (PideCuenta sale hacia fuera), si deja de enseñar anuncios (Bloqueo) o si `parar()` lo pide."""
    from playwright.async_api import async_playwright

    empresas = pendientes(con, lote_id)
    if limite:
        empresas = empresas[:limite]
    cuenta = {"empresas": 0, "anuncios": 0, "sin_anuncios": 0, "errores": 0}
    racha: list[int] = []  # «sin anuncios» seguidos desde la última comprobación con el testigo
    async with async_playwright() as p:
        navegador = await p.chromium.launch(headless=True)
        contexto = await navegador.new_context(user_agent=identificador, locale="es-ES")
        try:
            for i, (empresa_id, nombre, dominio) in enumerate(empresas):
                if parar():
                    break
                if i:
                    await asyncio.sleep(pausa())
                try:
                    n = await recoger_empresa(con, contexto, empresa_id, nombre, dominio, avisar)
                    cuenta["empresas"] += 1
                    cuenta["anuncios"] += n
                    cuenta["sin_anuncios"] += n == 0
                    racha = racha + [empresa_id] if n == 0 else []
                    if len(racha) >= TESTIGO_CADA:
                        await asyncio.sleep(pausa())
                        await comprobar_testigo(con, contexto, racha, avisar)
                        racha = []
                except (PideCuenta, Bloqueo):
                    raise
                except Exception as error:  # una empresa que falla no para el lote
                    cuenta["errores"] += 1
                    avisar(f"{nombre}: error, se sigue con la siguiente ({str(error).splitlines()[0][:120] if str(error) else type(error).__name__})")
        finally:
            await navegador.close()
    return cuenta
