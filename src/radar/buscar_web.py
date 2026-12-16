"""Buscar la web de las empresas que llegaron sin ella (docs/01, paso 1b).

El CSV sale de Google Maps: una fila sin web es un negocio sin web en su ficha de Maps. Eso se guarda
como señal (SIN_WEB_MAPS) y, además, se intenta encontrar su web a partir del nombre:

1. Automático (`radar buscar-web`): con el nombre se forman unos pocos dominios probables
   ("Clínica Dental Sonrisa S.L." → clinicadentalsonrisa.es, clinicadentalsonrisa.com...). De cada uno
   se mira si existe (DNS), se lee robots.txt y, si lo permite, la portada, con el cliente de siempre
   (RadarBot, 1 petición por segundo). Solo se da por buena si la web es de ese negocio:
   - confianza alta: su teléfono (el del CSV) aparece en la portada → se asigna sola;
   - confianza media: aparecen su nombre y su municipio → queda "por confirmar" en el panel.
2. Con un buscador (`radar buscar-web --buscador serpapi`, de pago): de cada resultado se mira la portada y,
   si no coincide, la página exacta que dio el buscador (p. ej. la de su oficina en la web de su marca).
3. Manual (panel → Buscar webs): una persona abre la búsqueda ya preparada en su navegador y pega la web.

Web de su marca (decidido por el usuario el 2026-12-07): una oficina de franquicia o cadena (Solvia, por
ejemplo) no tiene web propia: usa la de su marca, que puede ser también la de otra empresa del lote. Si su
teléfono sale en la página de su oficina, esa página se guarda como su web de marca (`empresas.web_marca`):
deja de contar como sin web, pero no se perfila (daría los decisores y emails de la central).

Al asignar una web, la empresa vuelve a estar pendiente de perfil: después, `radar perfil` y el resto.
"""

import asyncio
import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from typing import Callable
from urllib.parse import quote_plus, urlsplit, urlunsplit

from radar.db import ahora
from radar.descarga.cliente import Aplazado, ClienteDescarga, ErrorDescarga, es_desafio_antibots
from radar.descarga.robots import Robots, interpretar
from radar.dominios import normalizar_dominio, plataforma_de
from radar.errores import ErrorRadar
from radar.exclusion import dominio_excluido, empresas_excluidas
from radar.nombres import sin_tildes
from radar.perfil import _parece_html, detectar_aparcada, dominio_de_parking

EXTENSIONES = ("es", "com")
MAX_CANDIDATOS = 6
EMPRESAS_EN_PARALELO = 4
MAX_PAGINAS_EXTRA = 2  # contacto y aviso legal: donde suelen estar el teléfono y la dirección
# Enlaces de la portada a las páginas donde una empresa pone su teléfono y su dirección (por la ruta o el texto).
_PAGINA_DATOS = re.compile(r"contact|aviso.?legal|legal|impressum|nosotros|quienes.?somos|about|donde.?estamos"
                           r"|localiza|oficina", re.IGNORECASE)
_ENLACE = re.compile(r"""<a\b[^>]{0,500}?href=["']([^"'#>]+)["'][^>]{0,500}>(.{0,300}?)</a>""", re.IGNORECASE | re.DOTALL)
MAX_WEBS_POR_TELEFONO = 3  # un teléfono en más webs es una centralita (franquicia, call center): no dice nada
_FORMA_JURIDICA = re.compile(
    r"[,\s]+(s\.?\s?l\.?\s?u?\.?|s\.?\s?a\.?\s?u?\.?|s\.?\s?l\.?\s?l\.?|s\.?\s?coop\.?( and\.?| v\.?)?|c\.?\s?b\.?"
    r"|sociedad limitada( unipersonal)?|sociedad anonima)\s*$")
_VACIAS = {"de", "del", "la", "las", "el", "los", "y", "e", "en", "a"}
_ETIQUETAS = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>|<[^>]+>", re.IGNORECASE | re.DOTALL)


def _palabras(nombre: str) -> list[str]:
    texto = sin_tildes(nombre).lower().replace("&", " y ").replace("'", "")
    texto = _FORMA_JURIDICA.sub("", texto.strip())
    return re.findall(r"[a-z0-9ñ]+", texto.replace("ñ", "n"))


def candidatos(nombre: str | None) -> list[str]:
    """Dominios probables para un nombre, del más al menos probable (como mucho MAX_CANDIDATOS)."""
    palabras = _palabras(nombre or "")
    utiles = [p for p in palabras if p not in _VACIAS]
    if not utiles:
        return []
    bases = []
    for base in ("".join(palabras), "".join(utiles), "-".join(utiles)):
        if 3 <= len(base) <= 63 and base not in bases and not base.startswith("-"):
            bases.append(base)
    return [f"{b}.{ext}" for b in bases for ext in EXTENSIONES][:MAX_CANDIDATOS]


def busqueda_manual(nombre: str, municipio: str | None = None) -> str:
    """Búsqueda ya preparada que abre una persona en su navegador (Radar no busca: docs/05)."""
    consulta = f'"{(nombre or "").replace(chr(34), "").strip()}"'
    if municipio and municipio.strip():
        consulta += f" {municipio.strip()}"
    return "https://www.google.com/search?q=" + quote_plus(consulta + " web")


def _texto(html: str) -> str:
    return " ".join(sin_tildes(_ETIQUETAS.sub(" ", html)).lower().split())


def _digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


_TIPOS_VIA = {"calle", "c", "avenida", "avda", "av", "plaza", "pza", "paseo", "camino", "carretera", "ctra",
              "ronda", "travesia", "glorieta", "poligono", "pol", "industrial", "urbanizacion", "urb", "partida",
              "paraje", "pasaje", "carrer", "local", "bajo", "nave", "num", "km"}


def telefono_en(texto: str, telefono: str | None) -> str | None:
    """Las 9 cifras del teléfono si salen en el texto (seguidas, separadas solo por espacios, puntos, guiones o
    paréntesis, y no dentro de otro número; con o sin +34 delante). None si no."""
    tel = _digitos(telefono or "")[-9:]
    if len(tel) != 9 or not texto:
        return None
    patron = r"(?<!\d)" + r"[\s.\-()]{0,3}".join(tel) + r"(?!\d)"
    return tel if re.search(patron, texto.replace("&nbsp;", " ")) else None


def _calle(direccion: str | None) -> list[str]:
    """Las palabras del nombre de la calle ("Av. Gran Vía Escultor Salzillo, 12, Murcia" → gran, via, escultor...)."""
    if not direccion:
        return []
    primera = sin_tildes(direccion).lower().split(",")[0]
    return [p for p in re.findall(r"[a-z]+", primera) if len(p) >= 3 and p not in _TIPOS_VIA and p not in _VACIAS]


def coincide(html: str, e: "EmpresaSinWeb") -> tuple[str, str] | None:
    """(confianza, qué coincide) si la portada es de ese negocio, cruzándola con los datos de su fila;
    None si no hay pruebas suficientes.

    - alta (se asigna sola): su teléfono, o su nombre con su código postal o su calle.
    - media (por confirmar): su nombre con su municipio, o su código postal con su calle sin el nombre.
    """
    vistos = []
    if tel := telefono_en(html, e.telefono):
        vistos.append(f"teléfono {tel}")
    texto = _texto(html)
    utiles = [p for p in _palabras(e.nombre or "") if p not in _VACIAS and len(p) >= 3]
    nombre = bool(utiles) and all(re.search(rf"\b{re.escape(p)}\b", texto) for p in utiles)
    if nombre:
        vistos.append("nombre")
    lugar = " ".join(sin_tildes(e.municipio or "").lower().split())
    municipio = bool(lugar) and re.search(rf"\b{re.escape(lugar)}\b", texto) is not None
    if municipio:
        vistos.append("municipio")
    cp = _digitos(e.codigo_postal or "")
    postal = len(cp) == 5 and re.search(rf"(?<!\d){cp}(?!\d)", texto) is not None
    if postal:
        vistos.append(f"código postal {cp}")
    calle_palabras = _calle(e.direccion)
    calle = bool(calle_palabras) and all(re.search(rf"\b{re.escape(p)}\b", texto) for p in calle_palabras)
    if calle:
        vistos.append("calle")
    motivo = "coinciden con su fila: " + ", ".join(vistos)
    if vistos and vistos[0].startswith("teléfono") or (nombre and (postal or calle)):
        return "alta", motivo
    if (nombre and municipio) or (postal and calle):
        return "media", motivo
    return None


@dataclass
class Prueba:
    dominio: str
    resultado: str  # encontrada, por_confirmar, marca, no_coincide, no_existe, sin_respuesta, robots, aparcada
    confianza: str | None = None
    detalle: str | None = None
    url: str | None = None  # la página que coincide, si no es la portada (o la portada de una web de marca)


@dataclass
class EmpresaSinWeb:
    id: int
    nombre: str | None
    municipio: str | None
    telefono: str | None
    codigo_postal: str | None = None
    direccion: str | None = None  # de una columna dirección, address, domicilio o calle del CSV


async def _probar_portada(cliente: ClienteDescarga, dominio: str,
                          e: EmpresaSinWeb) -> tuple[Prueba, Robots | None, str]:
    """(prueba de la portada, robots.txt si se pudo leer, esquema)."""
    if not await cliente.existe_dominio(dominio):
        return Prueba(dominio, "no_existe", detalle="el dominio no existe (DNS)"), None, "https"
    minimo = cliente.intervalo(None)
    esquema = "https"
    robots = None
    try:
        try:
            r_robots = await cliente.obtener(f"https://{dominio}/robots.txt", sitio=dominio, intervalo=minimo)
        except ErrorDescarga as error:
            if error.tipo not in ("conexion", "tiempo"):
                raise
            esquema = "http"
            r_robots = await cliente.obtener(f"http://{dominio}/robots.txt", sitio=dominio, intervalo=minimo)
        if es_desafio_antibots(r_robots):
            return Prueba(dominio, "sin_respuesta", detalle="desafío antibots"), None, esquema
        if r_robots.redirige_a or (r_robots.estado_http == 200 and _parece_html(r_robots)):
            robots = Robots(url=r_robots.url)  # como en el perfil: sin reglas
        else:
            robots = interpretar(r_robots.estado_http, r_robots.texto, r_robots.url)
        portada_url = f"{esquema}://{dominio}/"
        if robots.bloquea_todo or not robots.permite(portada_url):
            return Prueba(dominio, "robots", detalle="robots.txt no deja leer la portada"), None, esquema
        portada = await cliente.obtener_siguiendo(portada_url, sitio=dominio,
                                                  intervalo=cliente.intervalo(robots.crawl_delay()),
                                                  permitido=robots.permite)
    except (ErrorDescarga, Aplazado) as error:
        return Prueba(dominio, "sin_respuesta", detalle=str(error)[:200]), None, esquema
    if portada.redirige_a:
        if parking := dominio_de_parking(portada.redirige_a):
            return Prueba(dominio, "aparcada", detalle=f"redirige a {parking}"), None, esquema
        return Prueba(dominio, "no_coincide", detalle=f"redirige a {portada.redirige_a}"[:200]), robots, esquema
    if not 200 <= portada.estado_http < 300:
        return Prueba(dominio, "sin_respuesta", detalle=f"la portada responde HTTP {portada.estado_http}"), robots, esquema
    html = portada.texto
    if huella := detectar_aparcada(html):
        return Prueba(dominio, "aparcada", detalle=huella), None, esquema
    encaje = coincide(html, e)
    if encaje is None or encaje[0] != "alta":  # el teléfono o la calle suelen estar en contacto o el aviso legal
        extra = await _paginas_de_datos(cliente, portada.url, html, dominio, robots)
        if extra:
            encaje = coincide(html + " " + extra, e) or encaje
    if encaje is None:
        return Prueba(dominio, "no_coincide", detalle="la portada no coincide con los datos de su fila"), robots, esquema
    confianza, motivo = encaje
    return Prueba(dominio, "encontrada" if confianza == "alta" else "por_confirmar", confianza, motivo), robots, esquema


def enlaces_de_datos(html: str, url_portada: str, dominio: str) -> list[str]:
    """Las páginas de contacto, aviso legal o «quiénes somos» que enlaza la portada (de su mismo dominio),
    primero las de contacto; como mucho MAX_PAGINAS_EXTRA."""
    from urllib.parse import urljoin

    vistos, contacto, otras = {url_portada.split("#")[0].rstrip("/")}, [], []
    for href, texto in _ENLACE.findall(html[:300_000]):
        url = urljoin(url_portada, href.strip()).split("#")[0]
        texto = " ".join(_ETIQUETAS.sub(" ", texto).split())[:80]
        if (not url.lower().startswith(("http://", "https://")) or normalizar_dominio(url) != dominio
                or url.rstrip("/") in vistos or not (_PAGINA_DATOS.search(urlsplit(url).path)
                                                     or _PAGINA_DATOS.search(sin_tildes(texto)))):
            continue
        vistos.add(url.rstrip("/"))
        (contacto if re.search(r"contact", url + texto, re.IGNORECASE) else otras).append(url)
    return (contacto + otras)[:MAX_PAGINAS_EXTRA]


async def _paginas_de_datos(cliente: ClienteDescarga, url_portada: str, html: str, dominio: str,
                            robots: Robots) -> str:
    """El HTML de las páginas de contacto y aviso legal que enlaza la portada (las que deja robots.txt)."""
    textos = []
    for url in enlaces_de_datos(html, url_portada, dominio):
        if not robots.permite(url):
            continue
        try:
            r = await cliente.obtener_siguiendo(url, sitio=dominio, intervalo=cliente.intervalo(robots.crawl_delay()),
                                                permitido=robots.permite)
        except (ErrorDescarga, Aplazado):
            continue
        if not r.redirige_a and 200 <= r.estado_http < 300 and not es_desafio_antibots(r):
            textos.append(r.texto)
    return " ".join(textos)


def pagina_interna(enlace: str | None, dominio: str) -> str | None:
    """El enlace del buscador si es una página de ese dominio que no es la portada; None si no."""
    if not isinstance(enlace, str) or len(enlace) > 500 or not enlace.lower().startswith(("http://", "https://")):
        return None
    partes = urlsplit(enlace)
    if normalizar_dominio(enlace) != dominio or partes.path in ("", "/") and not partes.query:
        return None
    return urlunsplit((partes.scheme.lower(), partes.netloc, partes.path, partes.query, ""))


async def _probar(cliente: ClienteDescarga, dominio: str, e: EmpresaSinWeb, pagina: str | None = None,
                  de_otra: str | None = None) -> Prueba:
    """Prueba un dominio para la empresa: su portada y, si no coincide, la página exacta que dio el buscador
    (`pagina`; p. ej. la de su oficina en la web de su marca).

    `de_otra`: el dominio ya es la web de otra empresa del lote (dice cuál). Entonces no puede ser su web
    propia: si coincide con su teléfono es la web de su marca (resultado "marca"); si coincide con menos, queda
    por confirmar."""
    prueba, robots, esquema = await _probar_portada(cliente, dominio, e)
    if prueba.resultado in ("encontrada", "por_confirmar"):
        if de_otra is None:
            return prueba
        return Prueba(dominio, "marca" if prueba.resultado == "encontrada" else "por_confirmar", prueba.confianza,
                      f"{prueba.detalle} ({de_otra})", url=f"{esquema}://{dominio}/")
    rechazo = Prueba(dominio, "rechazada", detalle=de_otra) if de_otra else prueba
    interna = pagina_interna(pagina, dominio)
    if robots is None or interna is None or not robots.permite(interna):
        return rechazo
    try:
        r = await cliente.obtener_siguiendo(interna, sitio=dominio, intervalo=cliente.intervalo(robots.crawl_delay()),
                                            permitido=robots.permite)
    except (ErrorDescarga, Aplazado):
        return rechazo
    encaje = coincide(r.texto, e) if not r.redirige_a and 200 <= r.estado_http < 300 else None
    if encaje is None:
        return rechazo
    confianza, motivo = encaje
    detalle = f"en la página {interna}: {motivo}" + (f" ({de_otra})" if de_otra else "")
    resultado = "marca" if de_otra and confianza == "alta" else "por_confirmar"
    return Prueba(dominio, resultado, confianza, detalle[:300], url=interna)


async def buscar(cliente: ClienteDescarga, e: EmpresaSinWeb, ocupado: Callable[[str], str | None]) -> list[Prueba]:
    """Prueba los candidatos en orden y para en el primero con confianza alta.

    `ocupado(dominio)` dice por qué no se puede usar un dominio (excluido, de otra empresa...) o None.
    """
    pruebas = []
    for dominio in candidatos(e.nombre):
        if motivo := ocupado(dominio):
            pruebas.append(Prueba(dominio, "rechazada", detalle=motivo))
            continue
        prueba = await _probar(cliente, dominio, e)
        pruebas.append(prueba)
        if prueba.resultado == "encontrada":
            break
    return pruebas


# --- base de datos ---------------------------------------------------------------------------------

def de_otra_empresa(con: sqlite3.Connection, dominio: str, empresa_id: int) -> str | None:
    """"ya es la web de otra empresa (…)" si el dominio es la web de otra empresa; None si no."""
    otra = con.execute("SELECT id, COALESCE(nombre, dominio) AS n FROM empresas WHERE dominio = ? AND id != ?",
                       (dominio, empresa_id)).fetchone()
    return f"ya es la web de otra empresa ({otra['n']})" if otra else None


def motivo_no_valido(con: sqlite3.Connection, dominio: str, empresa_id: int, *, compartida: bool = False) -> str | None:
    """Por qué no se puede asignar este dominio a la empresa, o None si se puede. Con `compartida` (web de su
    marca), puede ser también la web de otra empresa."""
    if plataforma := plataforma_de(dominio):
        return f"es una red social o un directorio ({plataforma}), no su web"
    if dominio_excluido(con, dominio):
        return "está en la lista de exclusiones"
    return None if compartida else de_otra_empresa(con, dominio, empresa_id)


def asignar_web(con: sqlite3.Connection, empresa_id: int, valor: str, metodo: str, detalle: str | None = None) -> str:
    """Pone la web a una empresa que no la tenía; queda pendiente de perfil. Devuelve el dominio."""
    dominio = normalizar_dominio(valor)
    if dominio is None:
        raise ErrorRadar(f"No es una web válida: {valor}")
    fila = con.execute("SELECT dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if fila is None:
        raise ErrorRadar("No existe esa empresa")
    if fila["dominio"] is not None:
        raise ErrorRadar(f"La empresa ya tiene web: {fila['dominio']}")
    if motivo := motivo_no_valido(con, dominio, empresa_id):
        raise ErrorRadar(f"No se puede usar {dominio}: {motivo}.")
    with con:
        con.execute("UPDATE empresas SET dominio = ?, web_encontrada = ?, web_marca = NULL, estado_perfil = NULL,"
                    " perfil_detalle = NULL, perfil_en = NULL WHERE id = ?", (dominio, metodo, empresa_id))
        con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en)"
                    " VALUES (?, ?, 'encontrada', ?, ?, ?, ?)",
                    (empresa_id, dominio, "alta" if metodo == "manual" else None,
                     detalle or ("pegada a mano en el panel" if metodo == "manual" else None), metodo, ahora()))
    return dominio


def asignar_marca(con: sqlite3.Connection, empresa_id: int, valor: str, metodo: str, detalle: str | None = None) -> str:
    """La empresa no tiene web propia: usa la de su marca (franquicia o cadena). Se guarda la página de su
    oficina (o la portada de la marca) y no se perfila. Devuelve la URL."""
    url = valor.strip()
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    dominio = normalizar_dominio(url)
    if dominio is None or len(url) > 500 or any(c.isspace() for c in url):
        raise ErrorRadar(f"No es una web válida: {valor}")
    fila = con.execute("SELECT dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if fila is None:
        raise ErrorRadar("No existe esa empresa")
    if fila["dominio"] is not None:
        raise ErrorRadar(f"La empresa ya tiene web propia: {fila['dominio']}")
    if motivo := motivo_no_valido(con, dominio, empresa_id, compartida=True):
        raise ErrorRadar(f"No se puede usar {dominio}: {motivo}.")
    with con:
        con.execute("UPDATE empresas SET web_marca = ? WHERE id = ?", (url, empresa_id))
        con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en,"
                    " url) VALUES (?, ?, 'marca', ?, ?, ?, ?, ?)",
                    (empresa_id, dominio, "alta" if metodo == "manual" else None,
                     detalle or ("pegada a mano en el panel" if metodo == "manual" else None), metodo, ahora(), url))
    recalcular_senales_web(con, empresa_id)
    return url


def recalcular_senales_web(con: sqlite3.Connection, empresa_id: int) -> None:
    """Recalcula al momento las señales de "sin web" de una empresa (las demás, en `radar senales`)."""
    from radar.config import carpeta_datos
    from radar.descarga.cache import Cache
    from radar.senales.catalogo import catalogo
    from radar.senales.contexto import cargar_contexto
    from radar.senales.ejecucion import guardar_observacion

    fila = con.execute("SELECT estado_perfil FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if fila is None or fila["estado_perfil"] is None:
        return  # sin perfil: las calcula radar senales cuando toque
    ctx = cargar_contexto(con, Cache(carpeta_datos()), empresa_id)
    definiciones = catalogo()
    with con:
        for senal in ("SIN_WEB_MAPS", "NO_WEBSITE"):
            guardar_observacion(con, empresa_id, senal, definiciones[senal].funcion(ctx), False)


def _direccion(extra_json: str | None) -> str | None:
    from radar.senales.contexto import direccion_del_csv

    return direccion_del_csv(extra_json)


def sin_web(con: sqlite3.Connection, lote_id: int, *, forzar: bool = False, metodo: str = "nombre") -> list[EmpresaSinWeb]:
    """Empresas del lote sin web, con nombre y no excluidas. Sin `forzar`, solo las que no se buscaron
    con ese método (nombre: dominios formados con el nombre; buscador: SerpApi)."""
    from radar.senales.descarte import fichas_sin_negocio

    excluidas = set(empresas_excluidas(con, lote_id)) | fichas_sin_negocio(con, lote_id)
    filas = con.execute(
        "SELECT e.id, e.nombre, e.municipio, e.telefono, e.codigo_postal, e.extra_json,"
        " EXISTS (SELECT 1 FROM webs_buscadas w WHERE w.empresa_id = e.id AND w.metodo = ?"
        "         AND w.resultado != 'error') AS buscada"
        " FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NULL AND e.web_marca IS NULL AND e.nombre IS NOT NULL"
        " AND TRIM(e.nombre) != '' ORDER BY e.id", (metodo, lote_id)).fetchall()
    return [EmpresaSinWeb(f["id"], f["nombre"], f["municipio"], f["telefono"], f["codigo_postal"],
                          _direccion(f["extra_json"]))
            for f in filas if f["id"] not in excluidas and (forzar or not f["buscada"])]


@dataclass
class ResumenBusqueda:
    procesadas: int = 0
    encontradas: int = 0
    marcas: int = 0  # con la web de su marca
    por_confirmar: int = 0
    sin_resultado: int = 0
    dominios_probados: int = 0
    peticiones: int = 0
    errores: int = 0
    por_empresa: dict[int, str] = field(default_factory=dict)

    def contar(self, pruebas: list[Prueba]) -> None:
        resultados = {p.resultado for p in pruebas}
        if "encontrada" in resultados:
            self.encontradas += 1
        elif "marca" in resultados:
            self.marcas += 1
        elif "por_confirmar" in resultados:
            self.por_confirmar += 1
        else:
            self.sin_resultado += 1


def ejecutar_busqueda(con: sqlite3.Connection, lote_id: int, empresas: list[EmpresaSinWeb], cliente: ClienteDescarga,
                      avisar: Callable[[EmpresaSinWeb, list[Prueba]], None] = lambda *_: None) -> ResumenBusqueda:
    inicio = ahora()
    resumen = asyncio.run(_ejecutar(con, empresas, cliente, avisar))
    with con:
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES ('buscar_web', ?, ?, ?, ?, ?, ?)",
                    (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
                     json.dumps({k: v for k, v in asdict(resumen).items() if k != "por_empresa"},
                                ensure_ascii=False)))
    return resumen


async def _ejecutar(con, empresas, cliente, avisar) -> ResumenBusqueda:
    resumen = ResumenBusqueda()
    semaforo = asyncio.Semaphore(EMPRESAS_EN_PARALELO)
    async with cliente:
        async def una(e: EmpresaSinWeb) -> None:
            try:
                async with semaforo:
                    pruebas = await buscar(cliente, e, lambda d: motivo_no_valido(con, d, e.id))
                _guardar(con, e, pruebas)
            except Exception as error:  # una web rara no debe parar el lote
                resumen.errores += 1
                pruebas = [Prueba("-", "sin_respuesta", detalle=f"error interno: {type(error).__name__}: {error}")]
            resumen.procesadas += 1
            resumen.dominios_probados += sum(p.dominio != "-" for p in pruebas)
            resumen.contar(pruebas)
            avisar(e, pruebas)

        await asyncio.gather(*(una(e) for e in empresas))
        resumen.peticiones = cliente.peticiones
    return resumen


def _guardar(con: sqlite3.Connection, e: EmpresaSinWeb, pruebas: list[Prueba], metodo: str = "nombre") -> None:
    """Guarda cada empresa en cuanto termina; la web con confianza alta se asigna sola."""
    with con:
        for p in pruebas:
            if p.resultado in ("encontrada", "marca"):
                continue  # la guarda asignar_web o asignar_marca
            con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo,"
                        " buscada_en, url) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (e.id, p.dominio, p.resultado, p.confianza, p.detalle, metodo, ahora(), p.url))
        if not pruebas and metodo == "nombre":
            con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, detalle, metodo, buscada_en)"
                        " VALUES (?, '-', 'no_coincide', 'el nombre no da ningún dominio probable', 'nombre', ?)",
                        (e.id, ahora()))
    for p in pruebas:
        if p.resultado in ("encontrada", "marca"):
            try:
                if p.resultado == "marca":
                    asignar_marca(con, e.id, p.url or f"https://{p.dominio}/", metodo, p.detalle)
                else:
                    asignar_web(con, e.id, p.dominio, metodo, p.detalle)
            except ErrorRadar as error:  # p. ej. otra empresa de la misma tanda se quedó antes ese dominio
                p.resultado, p.detalle = "rechazada", str(error)[:200]
                with con:
                    con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, detalle, metodo,"
                                " buscada_en) VALUES (?, ?, 'rechazada', ?, ?, ?)",
                                (e.id, p.dominio, p.detalle, metodo, ahora()))


# --- cola del panel --------------------------------------------------------------------------------

@dataclass
class PorBuscar:
    empresa_id: int
    nombre: str | None
    municipio: str | None
    telefono: str | None
    motivo: str | None  # por qué no traía web
    dominio: str | None  # la web, si ya se encontró
    web_encontrada: str | None
    propuestas: list[dict]  # por_confirmar: [{dominio, detalle, url}]
    buscada: bool
    busqueda: str
    web_marca: str | None = None  # la página de su oficina en la web de su marca
    instagram: list[dict] = field(default_factory=list)  # cuentas propuestas por la búsqueda de Instagram

    @property
    def resuelta(self) -> bool:
        return self.dominio is not None or self.web_marca is not None


def cola(con: sqlite3.Connection, lote_id: int) -> list[PorBuscar]:
    """Empresas del lote que llegaron sin web: primero las que tienen propuesta, luego sin buscar y sin encontrar.
    Sin las fichas vacías ni las que no son un negocio (FICHA_SIN_DATOS, NO_ES_NEGOCIO)."""
    from radar.senales.descarte import fichas_sin_negocio

    excluidas = set(empresas_excluidas(con, lote_id)) | fichas_sin_negocio(con, lote_id)
    filas = con.execute(
        "SELECT e.id, e.nombre, e.municipio, e.telefono, e.sin_web_origen, e.dominio, e.web_encontrada, e.web_marca"
        " FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND (e.sin_web_origen IS NOT NULL OR (e.dominio IS NULL AND e.estado_perfil = 'sin_web'))"
        " ORDER BY e.id", (lote_id,)).fetchall()
    salida = []
    for f in filas:
        if f["id"] in excluidas:
            continue
        pruebas = con.execute("SELECT dominio, resultado, detalle, metodo, url FROM webs_buscadas WHERE empresa_id = ?"
                              " ORDER BY id", (f["id"],)).fetchall()
        propuestas = [] if f["dominio"] or f["web_marca"] else [
            {"dominio": p["dominio"], "detalle": p["detalle"], "url": p["url"] or f"https://{p['dominio']}/"}
            for p in pruebas if p["resultado"] == "por_confirmar"]
        salida.append(PorBuscar(f["id"], f["nombre"], f["municipio"], f["telefono"], f["sin_web_origen"], f["dominio"],
                                f["web_encontrada"], propuestas,
                                any(p["metodo"] in ("nombre", "buscador") for p in pruebas),
                                busqueda_manual(f["nombre"] or "", f["municipio"]), f["web_marca"],
                                propuestas_instagram(con, f["id"])))
    orden = lambda x: (x.resuelta, not x.propuestas and not x.instagram, x.buscada)  # noqa: E731
    return sorted(salida, key=orden)


def propuestas_instagram(con: sqlite3.Connection, empresa_id: int) -> list[dict]:
    """Cuentas de Instagram propuestas por la búsqueda de la extensión, sin confirmar."""
    return [dict(f) for f in con.execute(
        "SELECT usuario, nombre, detalle FROM instagram_candidatos WHERE empresa_id = ? AND resultado = 'propuesta'"
        " ORDER BY id", (empresa_id,))]


# --- con un buscador (SerpApi) ---------------------------------------------------------------------

def consulta_buscador(e: EmpresaSinWeb) -> str:
    """Lo que se busca: el nombre y el municipio (nada de la persona)."""
    return " ".join(x.strip() for x in (e.nombre or "", e.municipio or "") if x and x.strip())


@dataclass
class Propuesta:
    dominio: str
    pagina: str | None = None  # el enlace del buscador (puede ser una página interna: la de su oficina)
    de_otra: str | None = None  # el dominio ya es la web de otra empresa del lote: solo vale como web de su marca


def dominios_propuestos(enlaces: list[dict], ocupado: Callable[[str], str | None],
                        de_otra: Callable[[str], str | None] = lambda _d: None,
                        maximo: int = 5) -> tuple[list[Propuesta], list[Prueba]]:
    """Dominios de los resultados (en su orden, con su primer enlace), sin redes, directorios ni excluidos.
    Los que ya son la web de otra empresa se proponen igual, marcados (`de_otra`): pueden ser la web de su marca."""
    propuestos: list[Propuesta] = []
    rechazados: list[Prueba] = []
    vistos: set[str] = set()
    for enlace in enlaces:
        dominio = normalizar_dominio(enlace.get("link"))
        if dominio is None or dominio in vistos:
            continue
        vistos.add(dominio)
        if motivo := ocupado(dominio):
            if not plataforma_de(dominio):  # redes y directorios salen siempre: no merece la pena anotarlos
                rechazados.append(Prueba(dominio, "rechazada", detalle=motivo))
            continue
        propuestos.append(Propuesta(dominio, enlace.get("link"), de_otra(dominio)))
        if len(propuestos) >= maximo:
            break
    return propuestos, rechazados


@dataclass
class ResumenBuscador(ResumenBusqueda):
    consultas: int = 0
    creditos: float = 0.0
    parada: str | None = None
    sin_hacer: int = 0


def ejecutar_buscador(con: sqlite3.Connection, lote_id: int, empresas: list[EmpresaSinWeb], api, cliente: ClienteDescarga,
                      *, max_creditos: float,
                      avisar: Callable[[EmpresaSinWeb, list[Prueba]], None] = lambda *_: None) -> ResumenBuscador:
    """Para cada empresa: una búsqueda en SerpApi (1 crédito) y, de los resultados, se visita la portada de
    hasta 5 webs (y, si no coincide, la página exacta del resultado) y se cruza con su fila (`coincide`). Se
    para al llegar a `max_creditos`."""
    from radar.fuentes.cliente import ErrorFuente, SinCreditos, TiempoAgotado

    inicio = ahora()
    resumen = ResumenBuscador()
    propuestas: list[tuple[EmpresaSinWeb, list[Propuesta], list[Prueba]]] = []
    for i, e in enumerate(empresas):
        if resumen.creditos + 1 > max_creditos:
            resumen.parada = f"se alcanzó el límite de {max_creditos:g} créditos"
            resumen.sin_hacer = len(empresas) - i
            break
        consulta = consulta_buscador(e)
        try:
            resultado = api.buscar(consulta)
            creditos, estado, detalle = resultado.creditos, "consulta", f"{consulta} → {len(resultado.enlaces)} resultados"
        except TiempoAgotado as error:  # pudo cobrarse
            resultado, creditos, estado, detalle = None, 1.0, "error", str(error)
            resumen.errores += 1
        except ErrorFuente as error:
            resumen.parada = f"sin créditos: {error}" if isinstance(error, SinCreditos) else str(error)
            resumen.errores += not isinstance(error, SinCreditos)
            resumen.sin_hacer = len(empresas) - i
            break
        resumen.consultas += 1
        resumen.creditos += creditos
        with con:
            con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, detalle, metodo, buscada_en)"
                        " VALUES (?, '-', ?, ?, 'buscador', ?)", (e.id, estado, detalle[:200], ahora()))
            if creditos:
                con.execute("INSERT INTO creditos (verificador, email_id, cantidad, lote_id, gastado_en)"
                            " VALUES ('serpapi', NULL, ?, ?, ?)", (creditos, lote_id, ahora()))
        if resultado is not None:
            dominios, rechazados = dominios_propuestos(
                resultado.enlaces, lambda d: motivo_no_valido(con, d, e.id, compartida=True),
                lambda d: de_otra_empresa(con, d, e.id))
            propuestas.append((e, dominios, rechazados))

    resumen_web = asyncio.run(_comprobar_propuestas(con, propuestas, cliente, avisar))
    for campo in ("procesadas", "encontradas", "marcas", "por_confirmar", "sin_resultado", "dominios_probados",
                  "peticiones"):
        setattr(resumen, campo, getattr(resumen_web, campo))
    resumen.errores += resumen_web.errores
    with con:
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES ('buscar_web_buscador', ?, ?, ?, ?, ?, ?)",
                    (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
                     json.dumps({k: v for k, v in asdict(resumen).items() if k != "por_empresa"}, ensure_ascii=False)))
    return resumen


async def _comprobar_propuestas(con, propuestas, cliente, avisar) -> ResumenBusqueda:
    resumen = ResumenBusqueda()
    semaforo = asyncio.Semaphore(EMPRESAS_EN_PARALELO)
    async with cliente:
        async def una(e: EmpresaSinWeb, dominios: list[Propuesta], rechazados: list[Prueba]) -> None:
            pruebas = list(rechazados)
            try:
                async with semaforo:
                    for propuesta in dominios:
                        prueba = await _probar(cliente, propuesta.dominio, e, propuesta.pagina, propuesta.de_otra)
                        pruebas.append(prueba)
                        if prueba.resultado in ("encontrada", "marca"):
                            break
                _guardar(con, e, pruebas, "buscador")
            except Exception as error:
                resumen.errores += 1
                pruebas = [Prueba("-", "sin_respuesta", detalle=f"error interno: {type(error).__name__}: {error}")]
            resumen.procesadas += 1
            resumen.dominios_probados += len(dominios)
            resumen.contar(pruebas)
            avisar(e, pruebas)

        await asyncio.gather(*(una(*p) for p in propuestas))
        resumen.peticiones = cliente.peticiones
    return resumen


# --- comprobar solas las webs propuestas (decisión del usuario, 2026-12-12) -------------------------
# Las webs por confirmar (las que enlaza su Instagram, las del buscador, las del nombre con solo el municipio)
# se vuelven a mirar: portada, contacto y aviso legal. Si sale su teléfono, o su nombre con su código postal o su
# calle, se asigna sola (o como web de su marca, si ya es de otra empresa). Si la web se lee y no sale nada de su
# fila, deja de proponerse. Si solo coinciden el nombre y el municipio, sigue por confirmar en el panel.

COMPROBADA = "[comprobada]"


@dataclass
class PropuestaGuardada:
    fila_id: int  # webs_buscadas.id
    dominio: str
    metodo: str
    detalle: str
    url: str | None


def propuestas_por_comprobar(con: sqlite3.Connection, lote_id: int,
                             limite: int | None = None) -> list[tuple[EmpresaSinWeb, list[PropuestaGuardada]]]:
    """Empresas sin web del lote con webs por confirmar que Radar aún no ha comprobado (como mucho `limite`)."""
    empresas = {e.id: e for e in sin_web(con, lote_id, forzar=True)}
    salida: dict[int, list[PropuestaGuardada]] = {}
    for f in con.execute("SELECT w.id, w.empresa_id, w.dominio, w.metodo, COALESCE(w.detalle, '') AS detalle, w.url"
                         " FROM webs_buscadas w JOIN lote_empresas le ON le.empresa_id = w.empresa_id"
                         " WHERE le.lote_id = ? AND w.resultado = 'por_confirmar' AND w.dominio != '-'"
                         " ORDER BY w.id", (lote_id,)):
        if f["empresa_id"] in empresas and COMPROBADA not in f["detalle"]:
            salida.setdefault(f["empresa_id"], []).append(
                PropuestaGuardada(f["id"], f["dominio"], f["metodo"], f["detalle"], f["url"]))
    return [(empresas[i], p) for i, p in salida.items()][:limite]


def _confirmar_instagram(con: sqlite3.Connection, empresa_id: int, detalle: str) -> None:
    """Si la web la enlazaba su Instagram (propuesto por el nombre) y la web es suya, la cuenta también lo es."""
    from radar.instagram_busqueda import confirmar, estado_candidata

    m = re.search(r"@([\w.]+) ", detalle + " ")
    if m and estado_candidata(con, empresa_id, m.group(1)) == "propuesta":
        confirmar(con, empresa_id, m.group(1))


def _guardar_comprobacion(con: sqlite3.Connection, e: EmpresaSinWeb, propuesta: PropuestaGuardada, prueba: Prueba) -> str:
    """Asigna la web si se confirmó; si no, anota la comprobación en la propuesta. Devuelve qué se hizo."""
    detalle = f"{propuesta.detalle} {COMPROBADA} {prueba.detalle or prueba.resultado}"[:300]
    if prueba.resultado in ("encontrada", "marca"):
        try:
            if prueba.resultado == "marca":
                asignar_marca(con, e.id, prueba.url or propuesta.url or f"https://{propuesta.dominio}/",
                              propuesta.metodo, detalle)
            else:
                asignar_web(con, e.id, propuesta.dominio, propuesta.metodo, detalle)
        except ErrorRadar:  # p. ej. otra empresa de la tanda se quedó antes esa web: quizá es la de su marca
            return "por confirmar"
        else:
            with con:  # la asignación ya guardó su fila (encontrada o marca): la propuesta queda como comprobada
                con.execute("UPDATE webs_buscadas SET resultado = 'comprobada', detalle = ? WHERE id = ?",
                            (detalle, propuesta.fila_id))
            if propuesta.metodo == "instagram":
                _confirmar_instagram(con, e.id, propuesta.detalle)
            return "asignada" if prueba.resultado == "encontrada" else "marca"
    # Se leyó y no sale nada de su fila, o el dominio ya no existe: deja de proponerse. Si no se pudo leer (no
    # responde, robots.txt), sigue por confirmar y sin marcar: se vuelve a probar la próxima vez.
    if prueba.resultado not in ("no_coincide", "rechazada", "aparcada", "no_existe", "por_confirmar"):
        return "por confirmar"
    resultado = "por_confirmar" if prueba.resultado == "por_confirmar" else "no_coincide"
    with con:
        con.execute("UPDATE webs_buscadas SET resultado = ?, detalle = ? WHERE id = ?",
                    (resultado, detalle, propuesta.fila_id))
    return "por confirmar" if resultado == "por_confirmar" else "no coincide"


def _digitos9(telefono: str | None) -> str | None:
    d = _digitos(telefono or "")
    return d[-9:] if len(d) >= 9 else None


def proponer_por_maps_y_telefono(con: sqlite3.Connection, lote_id: int) -> dict[str, int]:
    """Propone webs que ya están en la base de datos y no se usaban (gratis, sin internet):

    - la de su propia ficha de Google Maps, si está libre: se asigna (como al leer la ficha);
    - la de su ficha si ya es la web de otra empresa (franquicia u otra oficina), o la de otro negocio de Maps o
      de otra empresa con su mismo teléfono: queda por confirmar y `comprobar_propuestas` la mira."""
    from radar.maps import es_ficha_propia

    cuenta = {"asignadas": 0, "propuestas": 0}
    empresas = {e.id: e for e in sin_web(con, lote_id, forzar=True)}
    if not empresas:
        return cuenta
    webs_por_telefono: dict[str, set[tuple[str, str]]] = {}
    for f in con.execute("SELECT telefono, dominio, nombre FROM empresas WHERE dominio IS NOT NULL"
                         " AND estado_perfil = 'ok'"):
        if tel := _digitos9(f["telefono"]):
            webs_por_telefono.setdefault(tel, set()).add((f["dominio"], f"la web de {f['nombre']}"))
    for f in con.execute("SELECT telefono, web, nombre FROM maps_negocios WHERE web IS NOT NULL AND web != ''"):
        if (tel := _digitos9(f["telefono"])) and (d := normalizar_dominio(f["web"])) and not plataforma_de(d):
            webs_por_telefono.setdefault(tel, set()).add((d, f"la de «{f['nombre']}» en Google Maps"))
    ya = {(f[0], f[1]) for f in con.execute("SELECT empresa_id, dominio FROM webs_buscadas")}

    def proponer(e: EmpresaSinWeb, dominio: str, metodo: str, detalle: str, url: str | None = None) -> None:
        if (e.id, dominio) in ya or motivo_no_valido(con, dominio, e.id, compartida=True):
            return
        ya.add((e.id, dominio))
        with con:
            con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo,"
                        " buscada_en, url) VALUES (?, ?, 'por_confirmar', 'media', ?, ?, ?, ?)",
                        (e.id, dominio, detalle[:300], metodo, ahora(), url))
        cuenta["propuestas"] += 1

    for f in con.execute("SELECT m.*, e.extra_json FROM maps_negocios m JOIN empresas e ON e.id = m.empresa_id"
                         " WHERE m.web IS NOT NULL AND m.web != ''").fetchall():
        e = empresas.get(f["empresa_id"])
        dominio = normalizar_dominio(f["web"])
        if e is None or not dominio or plataforma_de(dominio):
            continue
        if es_ficha_propia(f, f["extra_json"]):
            if de_otra_empresa(con, dominio, e.id) is None and motivo_no_valido(con, dominio, e.id) is None:
                asignar_web(con, e.id, f["web"], "maps", "la pone su ficha de Google Maps")
                recalcular_senales_web(con, e.id)
                empresas.pop(e.id)
                cuenta["asignadas"] += 1
            else:
                proponer(e, dominio, "maps", "la pone su ficha de Google Maps (ya es la web de otra empresa:"
                         " ¿la de su marca?)", f["web"][:500])
        else:
            proponer(e, dominio, "maps", f"la pone la ficha de Google Maps «{f['nombre']}», enlazada a esta empresa"
                     " por la web o el teléfono", f["web"][:500])
    for e in empresas.values():
        webs = {}
        for dominio, de_quien in sorted(webs_por_telefono.get(_digitos9(e.telefono) or "-", ())):
            webs.setdefault(dominio, de_quien)
        if len(webs) <= MAX_WEBS_POR_TELEFONO:
            for dominio, de_quien in webs.items():
                proponer(e, dominio, "telefono", f"mismo teléfono que {de_quien}")
    return cuenta


def comprobar_propuestas(con: sqlite3.Connection, lote_id: int, cliente: ClienteDescarga,
                         avisar: Callable[[EmpresaSinWeb, str, str], None] = lambda *_: None,
                         limite: int | None = None) -> dict[str, int]:
    """Comprueba solas las webs por confirmar del lote (de `limite` empresas como mucho). Devuelve cuántas se
    asignaron, etc."""
    inicio = ahora()
    pendientes = propuestas_por_comprobar(con, lote_id, limite)
    cuenta = {"empresas": len(pendientes), "asignada": 0, "marca": 0, "por confirmar": 0, "no coincide": 0,
              "errores": 0}

    async def todas() -> None:
        semaforo = asyncio.Semaphore(EMPRESAS_EN_PARALELO)
        async with cliente:
            async def una(e: EmpresaSinWeb, propuestas: list[PropuestaGuardada]) -> None:
                for propuesta in propuestas:
                    try:
                        async with semaforo:
                            otra = de_otra_empresa(con, propuesta.dominio, e.id)
                            prueba = await _probar(cliente, propuesta.dominio, e, propuesta.url, otra)
                        hecho = _guardar_comprobacion(con, e, propuesta, prueba)
                    except Exception as error:  # una web rara no debe parar el lote
                        cuenta["errores"] += 1
                        avisar(e, propuesta.dominio, f"error interno: {type(error).__name__}: {error}")
                        continue
                    cuenta[hecho] += 1
                    avisar(e, propuesta.dominio, f"{hecho} ({prueba.detalle or prueba.resultado})")
                    if hecho in ("asignada", "marca"):
                        break
            await asyncio.gather(*(una(e, p) for e, p in pendientes))
        cuenta["peticiones"] = cliente.peticiones

    asyncio.run(todas())
    with con:
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES ('comprobar_webs', ?, ?, ?, ?, ?, ?)",
                    (lote_id, inicio, ahora(), cuenta["empresas"], cuenta["errores"],
                     json.dumps(cuenta, ensure_ascii=False)))
    return cuenta
