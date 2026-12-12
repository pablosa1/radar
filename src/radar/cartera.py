"""Cartera de inmuebles en el sitemap (docs/02: CARTERA_GRANDE y CARTERA_ACTIVA; docs/06, ampliación 15).

Cuenta las fichas de inmueble que lista el sitemap: las URLs con una ruta de inmueble y un número
(`/inmueble/piso-centro-1234/`, `/ficha/casa/murcia/9524/30254476/`) y todas las de un sub-sitemap
de inmuebles (`property-sitemap.xml`, `sitemap-posttype-realty.1.xml`). La misma ficha en varios
idiomas cuenta una vez: se cuenta cada idioma por separado y vale el que más tiene.

Con la fecha de cada ficha (`lastmod`) se cuentan las que han cambiado en los últimos días. Si
casi ninguna trae fecha, todas tienen la misma o casi todas son recientes (la web pone a todo la fecha
del día en que genera el sitemap), no se cuenta.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlsplit

from radar.senales.contexto import patrones

_URL = re.compile(rb"<url[\s>](.*?)</url>", re.IGNORECASE | re.DOTALL)
_LOC = re.compile(rb"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.IGNORECASE | re.DOTALL)
_LASTMOD = re.compile(rb"<lastmod>\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_IDIOMA = re.compile(r"[a-z]{2}(?:[-_][a-z]{2})?")
_NUMERO = re.compile(r"\d{2,}")
_REFERENCIA = re.compile(r"\d{4,}")


def _conf() -> dict:
    return patrones("patrones_senales")["cartera"]


def es_subsitemap_de_inmuebles(url: str) -> bool:
    """`property-sitemap.xml` sí; `property_city-sitemap.xml` (una taxonomía: ciudades, tipos…) no."""
    nombre = urlsplit(url).path.lower().rsplit("/", 1)[-1]
    conf = _conf()
    return any(p in nombre for p in conf["subsitemaps"]) and not any(p in nombre for p in conf["subsitemaps_no"])


def _idioma_y_tramos(url: str) -> tuple[str, list[str]]:
    tramos = [t for t in urlsplit(url).path.lower().split("/") if t]
    if tramos and _IDIOMA.fullmatch(tramos[0]):
        return tramos[0], tramos[1:]
    return "", tramos


def es_ficha_de_inmueble(url: str) -> bool:
    """Ruta de inmueble seguida de algo con un número: `/propiedad/79/casa-en-venta/` o `/inmueble/?v=1234`,
    no `/inmuebles/aguilas`; o una página con la forma de ficha de algunos programas de inmobiliarias
    (`/es/casa-con-piscina-es1234567.html`)."""
    _idioma, tramos = _idioma_y_tramos(url)
    if tramos and any(re.search(patron, tramos[-1]) for patron in _conf()["fichas_por_forma"]):
        return True
    if not tramos or tramos[0] not in _conf()["rutas"]:
        return False
    # En la consulta, una referencia larga (`?v=10756-31064328`), no una página de listado (`?page=12`).
    return _NUMERO.search("/".join(tramos[1:])) is not None or _REFERENCIA.search(urlsplit(url).query) is not None


def urls_con_fecha(cuerpo: bytes) -> list[tuple[str, date | None]]:
    """(URL, lastmod) de cada <url> de un sitemap; admite `<loc><![CDATA[…]]></loc>`."""
    resultado = []
    for bloque in _URL.findall(cuerpo):
        loc = _LOC.search(bloque)
        if not loc:
            continue
        fecha = _LASTMOD.search(bloque)
        try:
            dia = date.fromisoformat(fecha.group(1).decode()) if fecha else None
        except ValueError:
            dia = None
        resultado.append((loc.group(1).decode("utf-8", "replace").strip(), dia))
    return resultado


@dataclass
class Cartera:
    inmuebles: int
    recientes: int | None  # fichas con cambios en los últimos días; None si las fechas no sirven
    dias: int
    completa: bool  # False si quedan sub-sitemaps de inmuebles sin leer (el número es «al menos»)
    url: str  # sitemap o sub-sitemap de donde salen
    motivo_fechas: str | None = None  # por qué no se cuentan los recientes


def _fichas(sitemap, subsitemaps: list) -> tuple[dict[str, tuple[date | None, str]], str] | None:
    """Fichas del idioma con más fichas: {URL sin barra final: (lastmod, URL)} y el sitemap de donde salen."""
    rutas = set(_conf()["rutas"])
    por_idioma: dict[str, dict[str, tuple[date | None, str]]] = {}
    origen: dict[str, str] = {}
    for pagina in [sitemap, *subsitemaps]:
        if pagina is None or not pagina.cuerpo:
            continue
        todo_inmuebles = pagina.tipo == "subsitemap" and es_subsitemap_de_inmuebles(pagina.url)
        for url, dia in urls_con_fecha(pagina.cuerpo):
            idioma, tramos = _idioma_y_tramos(url)
            # En un sub-sitemap de inmuebles todo son fichas, menos el listado (`/property/`, no `/inmueble/?v=12`).
            listado = len(tramos) == 1 and tramos[0] in rutas and not es_ficha_de_inmueble(url)
            if (todo_inmuebles and tramos and not listado) or es_ficha_de_inmueble(url):
                por_idioma.setdefault(idioma, {})[url.rstrip("/")] = (dia, url)
                origen.setdefault(idioma, pagina.url)
    if not por_idioma:
        return None
    idioma = max(por_idioma, key=lambda i: len(por_idioma[i]))
    return por_idioma[idioma], origen[idioma]


def fichas_para_leer(sitemap, subsitemaps: list) -> list[str]:
    """Las fichas del sitemap, las de fecha más nueva primero: el perfil lee las primeras (ampliación 18)."""
    leidas = _fichas(sitemap, subsitemaps)
    if leidas is None:
        return []
    ordenadas = sorted(leidas[0].values(), key=lambda f: f[0] or date.min, reverse=True)
    return [url for _dia, url in ordenadas]


def leer_cartera(sitemap, subsitemaps: list, listados: list[str], hoy: date) -> Cartera | None:
    """Cartera del sitemap ya descargado (páginas con `.url`, `.tipo` y `.cuerpo`). None si no lista inmuebles.

    `listados`: los sub-sitemaps que nombra el índice (vacío si el sitemap no es un índice)."""
    conf = _conf()
    leidas = _fichas(sitemap, subsitemaps)
    if leidas is None:
        return None
    fichas = {clave: dia for clave, (dia, _url) in leidas[0].items()}
    url_origen = leidas[1]

    # Por la ruta: el sub-sitemap leído puede venir de una redirección (http → https, www).
    de_inmuebles = [urlsplit(u).path for u in listados if es_subsitemap_de_inmuebles(u)]
    leidos = {urlsplit(p.url).path for p in subsitemaps if p.cuerpo}
    completa = all(u in leidos for u in de_inmuebles)

    dias = conf["dias_recientes"]
    fechas = [d for d in fichas.values() if d is not None and d <= hoy]
    recientes, motivo = None, None
    if len(fechas) < len(fichas) / 2:
        motivo = "la mayoría de los inmuebles no traen fecha en el sitemap"
    elif len(fechas) >= 10 and len(set(fechas)) == 1:
        motivo = f"todos los inmuebles tienen la misma fecha ({fechas[0].isoformat()}): el sitemap se regenera entero"
    else:
        desde = hoy - timedelta(days=dias)
        recientes = sum(1 for d in fechas if d > desde)
        if len(fichas) >= 20 and recientes >= conf["maximo_proporcion_recientes"] * len(fichas):
            motivo = (f"{recientes} de {len(fichas)} inmuebles con fecha de los últimos {dias} días: el sitemap"
                      " pone la fecha del día, no la del cambio")
            recientes = None
    return Cartera(len(fichas), recientes, dias, completa, url_origen, motivo)


# --- Fichas de inmueble leídas (docs/06, ampliación 18) ------------------------------------------------

_PRECIO_JSON = re.compile(r'"price"\s*:\s*"?(\d[\d.,\s]*)', re.IGNORECASE)
_PRECIO_META = re.compile(r'<meta[^>]+(?:property|itemprop|name)=["\'](?:og:price:amount|product:price:amount|price)'
                          r'["\'][^>]*content=["\']([\d.,\s]+)', re.IGNORECASE)
# Miles con punto o espacio fijo; un espacio normal no («120 m2 245.000 €» no es 2.245.000).
_PRECIO_TEXTO = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.\u00a0\u202f]\d{3})+|\d{3,8})(?:,\d{2})?\s*(?:€|eur\b|euros\b)"
                           r"|€\s*(\d{1,3}(?:[.,\u00a0\u202f]\d{3})+|\d{4,8})", re.IGNORECASE)
_IMAGEN = re.compile(r"""["'(\s,]((?:https?:)?/{0,2}[^"'()\s,]+?\.(?:jpe?g|png|webp))(?:\?[^"'()\s,]*)?["')\s,]""",
                     re.IGNORECASE)
_TAMANO = re.compile(r"[-_](?:\d{2,4}x\d{2,4}|thumb|thumbnail|small|medium|large|big|mini)(?=\.)", re.IGNORECASE)


def _numero(texto: str) -> int | None:
    limpio = re.sub(r"[\s ]", "", texto)
    limpio = re.sub(r"[.,]\d{2}$", "", limpio)  # céntimos
    limpio = re.sub(r"[.,]", "", limpio)
    return int(limpio) if limpio.isdigit() else None


def precio_de_ficha(html: str, texto_visible: str) -> int | None:
    """Precio del inmueble: el de sus datos estructurados o, si no, el primero con € después del título."""
    for patron in (_PRECIO_JSON, _PRECIO_META):
        for m in patron.finditer(html):
            numero = _numero(m.group(1))
            if numero:
                return numero
    for m in _PRECIO_TEXTO.finditer(texto_visible):
        numero = _numero(m.group(1) or m.group(2))
        if numero and numero >= 100:
            return numero
    return None


def fotos_de_ficha(html: str) -> int:
    """Fotos distintas de la ficha (la misma en varios tamaños cuenta una vez; logos e iconos no cuentan)."""
    vistas = set()
    for m in _IMAGEN.finditer(html):
        nombre = m.group(1).rsplit("/", 1)[-1].lower()
        if any(p in nombre for p in _conf_fichas()["no_son_fotos"]):
            continue
        vistas.add(_TAMANO.sub("", nombre))
    return len(vistas)


def video_de_ficha(html_min: str) -> str | None:
    """El vídeo o tour virtual de la ficha (lo que lo delata), o None."""
    if "<video" in html_min:
        return "<video>"
    conf = patrones("patrones_senales")
    return next((p for p in [*conf["video"], *conf["tour_virtual"]] if p in html_min), None)


def _conf_fichas() -> dict:
    return patrones("patrones_senales")["fichas"]
