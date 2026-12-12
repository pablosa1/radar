"""Señales de presencia web (docs/02_senales.md)."""

import re
from datetime import date
from statistics import median
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from protego import Protego

from radar.cartera import (Cartera, fotos_de_ficha, leer_cartera, precio_de_ficha, urls_con_fecha,
                           video_de_ficha)
from radar.navegador import renderizada
from radar.perfil import UMBRAL_PAGINAS, contar_urls_sitemap, es_indice_sitemap, subsitemaps_de
from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import MAX_HTML, Contexto, compactar, contiene_palabra, enlace_dice, patrones, sin_tildes

ESTADOS_SIN_WEB = ("sin_web", "no_encontrada", "caida", "aparcada")
_URL = re.compile(rb"<url[\s>](.*?)</url>", re.IGNORECASE | re.DOTALL)
_SITEMAP = re.compile(rb"<sitemap[\s>](.*?)</sitemap>", re.IGNORECASE | re.DOTALL)
_LOC = re.compile(rb"<loc>\s*(.*?)\s*</loc>", re.IGNORECASE | re.DOTALL)
_LASTMOD = re.compile(rb"<lastmod>\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
# El año puede ir detrás del nombre de la empresa: «© Inmo Ejemplo Costa S.L 2026».
_COPYRIGHT = re.compile(r"(?:©|&copy;|\(c\)|copyright)\s*(?:[^\d|·\n]{0,60}?\s)?((?:19|20)\d{2})(?!\d)(?:\s*[-–—/]\s*((?:19|20)\d{2}))?",
                        re.IGNORECASE)


def tecnologias(ctx: Contexto) -> dict[str, str]:
    """{tecnología: huella encontrada}. Se calcula una vez y lo reutilizan otras señales."""
    if "tecnologias" in ctx.memo:
        return ctx.memo["tecnologias"]
    encontradas: dict[str, str] = {}
    cabeceras = {k.lower(): v.lower() for k, v in (ctx.portada.cabeceras if ctx.portada else {}).items()}
    gtm = ctx.gtm_texto.lower()
    for nombre, huellas in patrones("tecnologias").items():
        for texto in huellas.get("html", []):
            if texto.lower() in ctx.html_min:
                encontradas[nombre] = texto
                break
        else:
            for cabecera, texto in (huellas.get("cabeceras") or {}).items():
                if cabecera in cabeceras and texto.lower() in cabeceras[cabecera]:
                    encontradas[nombre] = f"cabecera {cabecera}"
                    break
            else:
                for texto in huellas.get("gtm", []):
                    if gtm and texto.lower() in gtm:
                        encontradas[nombre] = f"{texto} en GTM"
                        break
    ctx.memo["tecnologias"] = encontradas
    return encontradas


def categoria_de(nombre: str) -> str:
    return patrones("tecnologias")[nombre]["categoria"]


def web_js(ctx: Contexto) -> bool:
    """La portada que se lee casi no tiene texto. Si ya se pintó con el navegador (`radar renderizar`), no."""
    if renderizada(ctx):
        return False
    return len(ctx.texto_visible) < patrones("patrones_senales")["web_js_min_caracteres"]


def confianza_ausencia(ctx: Contexto) -> str:
    """Si la portada se pinta con JavaScript, un "no lo tiene" vale poco."""
    return "baja" if web_js(ctx) else "alta"


@senal("NO_WEBSITE", "Sin web utilizable", "La web no existe, no carga, está aparcada o no hay web.")
def no_website(ctx: Contexto) -> Observacion:
    if ctx.web_marca and not ctx.dominio:
        return Observacion(False, f"usa la web de su marca (franquicia o cadena): {ctx.web_marca}", ctx.web_marca, "alta")
    if ctx.estado_perfil is None:
        return desconocido("falta el perfil (radar perfil)")
    if ctx.estado_perfil in ESTADOS_SIN_WEB:
        motivo = f"perfil: {ctx.estado_perfil}" + (f" ({ctx.perfil_detalle})" if ctx.perfil_detalle else "")
        return Observacion(True, motivo, None, "media" if ctx.estado_perfil == "caida" else "alta")
    confianza = "alta" if ctx.estado_perfil == "ok" else "media"
    url = ctx.portada.url if ctx.portada else None
    return Observacion(False, f"perfil: {ctx.estado_perfil}", url, confianza)


@senal("SIN_WEB_MAPS", "Sin web en Google Maps",
       "El CSV (sacado de Google Maps) no trae web: su ficha de Maps no enlaza ninguna web propia.")
def sin_web_maps(ctx: Contexto) -> Observacion:
    if ctx.sin_web_origen is None:
        return Observacion(False, "el CSV trae su web", None, "alta")
    evidencia = f"el CSV no trae web ({ctx.sin_web_origen})"
    if ctx.web_marca and not ctx.dominio:
        return Observacion(False, evidencia + f", pero usa la web de su marca (franquicia o cadena): {ctx.web_marca}",
                           ctx.web_marca, "alta")
    if ctx.dominio and ctx.web_encontrada:
        como = {"nombre": "por su nombre", "buscador": "con el buscador",
                "instagram": "porque la enlaza su Instagram",
                "maps": "en su ficha de Google Maps"}.get(ctx.web_encontrada, "a mano")
        evidencia += f"; su web, encontrada después {como}: {ctx.dominio}"
    return Observacion(True, evidencia, f"https://{ctx.dominio}/" if ctx.dominio else None, "alta")


@senal("WEB_JS", "Web pintada con JavaScript",
       "La portada casi no tiene texto en el HTML: las demás señales ven menos de lo que hay.")
def web_pintada_con_js(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    caracteres = len(ctx.texto_visible)
    if renderizada(ctx):
        return Observacion(True, f"se pinta con JavaScript; leída con navegador: {caracteres} caracteres de texto",
                           ctx.portada.url, "alta")
    if web_js(ctx):
        return Observacion(True, f"solo {caracteres} caracteres de texto en la portada", ctx.portada.url, "media")
    return Observacion(False, f"{caracteres} caracteres de texto en la portada", ctx.portada.url, "alta")


@senal("SITE_PAGE_COUNT", "Tamaño de la web", "Número de páginas del sitemap (exacto, 300+ o «al menos N»).")
def site_page_count(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    sitemap = ctx.sitemap
    if sitemap is None:
        return desconocido("no se pudo leer el sitemap")
    if not sitemap.cuerpo:
        if sitemap.estado_http == 200:
            return desconocido("sin sitemap (la URL devuelve otra cosa)")
        return desconocido(f"sin sitemap (HTTP {sitemap.estado_http})")
    if not es_indice_sitemap(sitemap.cuerpo):
        n = contar_urls_sitemap(sitemap.cuerpo)
        valor = n if n < UMBRAL_PAGINAS else f"{UMBRAL_PAGINAS}+"
        return Observacion(valor, f"{n} URLs en el sitemap", sitemap.url, "alta")

    listados = subsitemaps_de(sitemap.cuerpo)
    leidos = [s for s in ctx.subsitemaps if s.cuerpo]
    total = sum(contar_urls_sitemap(s.cuerpo) for s in leidos)
    if not leidos:
        return desconocido(f"índice con {len(listados)} sub-sitemaps sin abrir (repite el perfil con --forzar)")
    evidencia = f"índice con {len(listados)} sub-sitemaps; {len(leidos)} leídos con {total} URLs"
    if total >= UMBRAL_PAGINAS:
        return Observacion(f"{UMBRAL_PAGINAS}+", evidencia, sitemap.url, "alta")
    if len(leidos) == len(listados):
        return Observacion(total, evidencia, sitemap.url, "alta")
    return Observacion(f"al menos {total}", evidencia, sitemap.url, "media")


@senal("TECH_STACK", "Herramientas que usa", "CMS, analítica, marketing, reservas, pedidos y chat detectados.")
def tech_stack(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    encontradas = tecnologias(ctx)
    evidencia = "; ".join(f"{n}: {h}" for n, h in encontradas.items()) or "ninguna huella conocida"
    return Observacion(sorted(encontradas), evidencia, ctx.portada.url, "alta" if encontradas else "media")


@senal("NO_SCHEMA_MARKUP", "Sin datos estructurados", "La portada no tiene JSON-LD ni microdatos.")
def no_schema_markup(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    json_ld = ctx.sopa.find("script", attrs={"type": re.compile(r"application/ld\+json", re.I)})
    if json_ld is not None:
        tipo = re.search(r'"@type"\s*:\s*"([^"]+)"', json_ld.get_text() or "")
        return Observacion(False, "JSON-LD" + (f" ({tipo.group(1)})" if tipo else ""), ctx.portada.url, "alta")
    microdatos = ctx.sopa.find(attrs={"itemtype": True}) or ctx.sopa.find(attrs={"typeof": True})
    if microdatos is not None:
        tipo = microdatos.get("itemtype") or microdatos.get("typeof")
        return Observacion(False, f"microdatos ({tipo})", ctx.portada.url, "alta")
    return Observacion(True, "sin JSON-LD ni microdatos en la portada", ctx.portada.url, confianza_ausencia(ctx))


@senal("BLOCKS_AI_CRAWLERS", "Bloquea a la IA",
       "robots.txt prohíbe la portada a GPTBot, ClaudeBot, CCBot, Google-Extended o PerplexityBot.")
def blocks_ai_crawlers(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    robots = ctx.robots
    if robots is None:
        return desconocido("no se descargó robots.txt")
    if robots.estado_http != 200 or not robots.cuerpo or robots.texto.lstrip()[:1] == "<":
        return Observacion(False, f"sin robots.txt (HTTP {robots.estado_http})", robots.url, "alta")
    reglas = Protego.parse(robots.texto)
    portada = ctx.portada.url
    # Solo cuentan los robots con su propia línea User-agent (no una mención en un comentario).
    agentes = " ".join(re.findall(r"(?im)^\s*user-agent\s*:\s*([^#\r\n]+)", robots.texto))
    nombrados = [b for b in patrones("patrones_senales")["robots_ia"] if contiene_palabra(agentes, b)]
    bloqueados = [b for b in nombrados if not reglas.can_fetch(portada, b)]
    if bloqueados:
        return Observacion(True, "prohíbe: " + ", ".join(bloqueados), robots.url, "alta")
    return Observacion(False, "no prohíbe a ningún robot de IA por su nombre", robots.url, "alta")


def _entradas_blog(ctx: Contexto) -> list[tuple[date, str]]:
    """(lastmod, URL) de las entradas de blog del sitemap y sus sub-sitemaps."""
    conf = patrones("patrones_senales")["blog"]
    rutas = tuple(conf["rutas"])

    def es_de_blog(url: str) -> bool:
        return any(r in urlsplit(url).path.lower() for r in rutas)

    def subsitemap_de_blog(url: str) -> bool:
        return any(p in urlsplit(url).path.lower() for p in conf["subsitemaps"])

    entradas = []
    paginas = [ctx.sitemap] + ctx.subsitemaps if ctx.sitemap else ctx.subsitemaps
    for pagina in paginas:
        if not pagina or not pagina.cuerpo:
            continue
        todo_blog = pagina.tipo == "subsitemap" and subsitemap_de_blog(pagina.url)
        for bloque in _URL.findall(pagina.cuerpo):
            loc, fecha = _LOC.search(bloque), _LASTMOD.search(bloque)
            if not loc or not fecha:
                continue
            url = loc.group(1).decode("utf-8", "replace")
            if todo_blog or es_de_blog(url):
                entradas.append((_fecha(fecha.group(1)), url))
        # En el índice, la fecha del sub-sitemap del blog sirve aunque no se haya abierto.
        if pagina.tipo == "sitemap":
            for bloque in _SITEMAP.findall(pagina.cuerpo):
                loc, fecha = _LOC.search(bloque), _LASTMOD.search(bloque)
                if loc and fecha and subsitemap_de_blog(loc.group(1).decode("utf-8", "replace")):
                    entradas.append((_fecha(fecha.group(1)), loc.group(1).decode("utf-8", "replace")))
    return [(f, u) for f, u in entradas if f is not None]


def _fecha(texto: bytes) -> date | None:
    try:
        return date.fromisoformat(texto.decode("ascii"))
    except ValueError:
        return None


@senal("BLOG_STALE", "Blog abandonado", "La última entrada del blog en el sitemap tiene más de 180 días.")
def blog_stale(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    if not ctx.sitemap or not ctx.sitemap.cuerpo:
        return desconocido("sin sitemap")
    entradas = _entradas_blog(ctx)
    if not entradas:
        return desconocido("no hay entradas de blog con fecha en el sitemap")
    ultima, url = max(entradas)
    dias = (ctx.hoy - ultima).days
    limite = patrones("patrones_senales")["blog"]["dias_sin_publicar"]
    # Sin "hace N días": cambiaría cada día y repetir la fase añadiría filas sin que cambie la web.
    return Observacion(dias > limite, f"última entrada: {ultima.isoformat()} (límite: {limite} días)", url, "alta")


@senal("COPYRIGHT_ANTIGUO", "Copyright antiguo", "El año del pie (© 2019) es anterior al año pasado.")
def copyright_antiguo(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    pie = ctx.sopa.find("footer")
    textos = [compactar(pie.get_text(" "))] if pie else []
    textos.append(ctx.texto_visible)
    for texto in textos:
        anios = [(int(m.group(2) or m.group(1)), m.group(0)) for m in _COPYRIGHT.finditer(texto)]
        anios = [(a, t) for a, t in anios if a <= ctx.hoy.year]
        if anios:
            anio, fragmento = max(anios)
            antiguo = anio < ctx.hoy.year - 1
            return Observacion(antiguo, f"«{compactar(fragmento)}»", ctx.portada.url, "alta")
    return desconocido("no hay año de copyright en la portada")


@senal("INCUMBENT_AGENCY", "Agencia que hizo la web",
       "Crédito en el pie («diseñado por», «web by»…) con enlace a la agencia.")
def incumbent_agency(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    conf = patrones("patrones_senales")["agencia"]
    no_agencia = conf["no_es_agencia"]
    enlaces = ctx.sopa.find_all("a", href=True)
    en_pie = [a for a in enlaces if _en_el_pie(a)]
    # Solo el pie (docs/02). Si la web no marca su pie, los últimos enlaces de la página, con menos confianza.
    candidatos, confianza = (en_pie, "alta") if en_pie else (enlaces[-15:], "media")
    for a in candidatos:
        url = urljoin(ctx.portada.url, a["href"].strip())
        if not ctx.es_externo(url):
            continue
        host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        if any(host == d or host.endswith("." + d) for d in no_agencia):
            continue
        # La frase puede estar en el enlace o justo antes, en el mismo bloque.
        bloque = a.parent.get_text(" ") if a.parent else ""
        alrededor = compactar(bloque if len(bloque) < 300 else a.get_text(" "))
        frase = next((f for f in conf["frases"] if contiene_palabra(alrededor, f)), None)
        if frase:
            nombre = compactar(a.get_text(" "))
            nombre = nombre if nombre and len(nombre) <= 80 else host
            return Observacion(f"{nombre} ({host})", f"«{alrededor}»", url, confianza)
    return Observacion(False, "sin crédito de agencia en el pie", ctx.portada.url, confianza_ausencia(ctx))


def _en_el_pie(etiqueta) -> bool:
    for padre in etiqueta.parents:
        if padre.name == "footer":
            return True
        marcas = " ".join([padre.get("id") or "", *(padre.get("class") or [])]).lower() if padre.attrs else ""
        if "footer" in marcas or "pie" in marcas.split("-"):
            return True
    return False


# --- Inmobiliarias: cartera y captación de propietarios (docs/06, ampliaciones 15 y 16) -----------------


def _cartera(ctx: Contexto) -> Cartera | None:
    if "cartera" not in ctx.memo:
        sitemap = ctx.sitemap
        listados = subsitemaps_de(sitemap.cuerpo) if sitemap and sitemap.cuerpo and es_indice_sitemap(sitemap.cuerpo) else []
        ctx.memo["cartera"] = leer_cartera(sitemap, ctx.subsitemaps, listados, ctx.hoy)
    return ctx.memo["cartera"]


def _sin_sitemap(ctx: Contexto) -> str | None:
    if motivo := ctx.falta_web():
        return motivo
    if not ctx.sitemap or not ctx.sitemap.cuerpo:
        return "sin sitemap"
    return None


@senal("CARTERA_GRANDE", "Mucha cartera", "50 inmuebles o más en el sitemap (sin contar dos veces los idiomas).")
def cartera_grande(ctx: Contexto) -> Observacion:
    if motivo := _sin_sitemap(ctx):
        return desconocido(motivo)
    cartera = _cartera(ctx)
    if cartera is None:
        return desconocido("el sitemap no lista fichas de inmueble")
    minimo = patrones("patrones_senales")["cartera"]["minimo_grande"]
    cuantos = f"{cartera.inmuebles} inmuebles" if cartera.completa else f"al menos {cartera.inmuebles} inmuebles"
    evidencia = f"{cuantos} en el sitemap (mínimo: {minimo})"
    if cartera.inmuebles >= minimo:
        return Observacion(True, evidencia, cartera.url, "alta")
    if not cartera.completa:
        return desconocido(evidencia + "; quedan sub-sitemaps de inmuebles sin leer")
    return Observacion(False, evidencia, cartera.url, "alta")


@senal("CARTERA_ACTIVA", "Cartera que se mueve",
       "5 inmuebles o más del sitemap con cambios en los últimos 30 días (altas o actualizaciones).")
def cartera_activa(ctx: Contexto) -> Observacion:
    if motivo := _sin_sitemap(ctx):
        return desconocido(motivo)
    cartera = _cartera(ctx)
    if cartera is None:
        return desconocido("el sitemap no lista fichas de inmueble")
    if cartera.recientes is None:
        return desconocido(cartera.motivo_fechas or "sin fechas")
    minimo = patrones("patrones_senales")["cartera"]["minimo_recientes"]
    evidencia = (f"{cartera.recientes} de {cartera.inmuebles} inmuebles con cambios en los últimos {cartera.dias} días"
                 f" (mínimo: {minimo})")
    if cartera.recientes >= minimo:
        # La fecha del sitemap también cambia con un precio nuevo: dice que se mueve, no cuántas altas hay.
        return Observacion(True, evidencia, cartera.url, "media")
    # Con sub-sitemaps sin leer puede haber más: un «no» vale menos.
    return Observacion(False, evidencia, cartera.url, "alta" if cartera.completa else "media")


@senal("CAPTA_PROPIETARIOS", "Capta propietarios",
       "Página para quien quiere vender: «Vende tu casa», «Valoración gratuita»… (enlace de la portada o sitemap).")
def capta_propietarios(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    conf = patrones("patrones_senales")["captacion"]
    rutas = re.compile(conf["rutas"])
    de_serie = [sin_tildes(t) for t in conf["de_serie"]]

    def ruta_de_propietarios(url: str) -> bool:
        tramos = [t for t in urlsplit(url).path.lower().split("/") if t]
        if tramos and re.fullmatch(r"[a-z]{2}(?:[-_][a-z]{2})?", tramos[0]):
            tramos = tramos[1:]
        return bool(tramos) and rutas.match(tramos[0]) is not None

    def es_de_serie(texto: str, url: str) -> bool:
        return sin_tildes(texto) in de_serie or any(d in url.lower() for d in de_serie)

    # 1. Enlaces de la portada (el menú): por su texto o por su ruta.
    de_serie_visto = None
    for url, texto in ctx.enlaces:
        if ctx.es_externo(url):
            continue
        if es_de_serie(texto, url):
            de_serie_visto = de_serie_visto or (url, texto)
            continue
        if enlace_dice(texto, conf["textos"]):
            return Observacion(True, f"enlace «{compactar(texto)}» en la portada", url, "alta")
        if ruta_de_propietarios(url):
            return Observacion(True, f"enlace a {urlsplit(url).path} en la portada", url, "alta")
    # 2. Páginas del sitemap.
    for pagina in [ctx.sitemap, *ctx.subsitemaps]:
        if pagina is None or not pagina.cuerpo:
            continue
        for url, _dia in urls_con_fecha(pagina.cuerpo):
            if ruta_de_propietarios(url) and not es_de_serie("", url):
                return Observacion(True, f"página {urlsplit(url).path} en el sitemap", url, "alta")
    if de_serie_visto:
        url, texto = de_serie_visto
        return Observacion(True, f"solo el enlace «{compactar(texto) or urlsplit(url).path}» que trae de serie el"
                           " programa de la web", url, "baja")
    return Observacion(False, "ningún enlace ni página para propietarios que venden", ctx.portada.url,
                       confianza_ausencia(ctx))


def _fichas_leidas(ctx: Contexto) -> list[dict]:
    """Lo que dice cada ficha de inmueble que leyó el perfil: precio, fotos y vídeo."""
    if "fichas" not in ctx.memo:
        fichas = []
        for pagina in ctx.inmuebles:
            if not pagina.cuerpo:
                continue
            html = pagina.texto[:MAX_HTML]
            sopa = BeautifulSoup(html, "lxml")
            for etiqueta in sopa(["script", "style", "noscript", "template", "svg"]):
                etiqueta.decompose()
            titulo = sopa.find("h1")
            texto = compactar(sopa.get_text(" "))
            if titulo is not None:  # el precio del inmueble va después del título; antes, el menú y otros
                inicio = texto.find(compactar(titulo.get_text(" ")))
                texto = texto[inicio:] if inicio >= 0 else texto
            fichas.append({"url": pagina.url, "precio": precio_de_ficha(html, texto),
                           "fotos": fotos_de_ficha(html), "video": video_de_ficha(html.lower()),
                           "caracteres": len(compactar(sopa.get_text(" ")))})
        ctx.memo["fichas"] = fichas
    return ctx.memo["fichas"]


def _sin_fichas(ctx: Contexto) -> str | None:
    if motivo := ctx.falta_web():
        return motivo
    if not _fichas_leidas(ctx):
        return "no se ha leído ninguna ficha de inmueble (sin fichas en el sitemap o falta repetir el perfil)"
    return None


def _euros(cantidad: float) -> str:
    return f"{round(cantidad):,} €".replace(",", ".")


@senal("CARTERA_PREMIUM", "Inmuebles caros",
       "Precio medio de venta de las fichas de inmueble leídas desde 350.000 € (producción más cuidada).")
def cartera_premium(ctx: Contexto) -> Observacion:
    if motivo := _sin_fichas(ctx):
        return desconocido(motivo)
    conf = patrones("patrones_senales")["fichas"]
    fichas = _fichas_leidas(ctx)
    precios = [f["precio"] for f in fichas if f["precio"] and f["precio"] >= conf["precio_minimo_venta"]]
    if not precios:
        return desconocido(f"ninguna de las {len(fichas)} fichas leídas trae un precio de venta reconocible")
    medio = median(precios)
    evidencia = (f"precio medio de {len(precios)} inmuebles en venta: {_euros(medio)}"
                 f" (desde {_euros(conf['precio_premium'])})")
    return Observacion(medio >= conf["precio_premium"], evidencia, fichas[0]["url"],
                       "alta" if len(precios) >= 2 else "media")


@senal("POCAS_FOTOS", "Pocas fotos por inmueble", "Menos de 10 fotos de media en las fichas de inmueble leídas.")
def pocas_fotos(ctx: Contexto) -> Observacion:
    if motivo := _sin_fichas(ctx):
        return desconocido(motivo)
    conf = patrones("patrones_senales")["fichas"]
    minimo = conf["minimo_fotos"]
    # Una ficha casi sin texto en el HTML se pinta con JavaScript, y su galería también: sus pocas fotos
    # no cuentan (las muchas sí: ya se ven en el HTML).
    fichas = [f for f in _fichas_leidas(ctx) if f["fotos"] >= minimo or f["caracteres"] >= conf["minimo_texto"]]
    if not fichas:
        return desconocido("las fichas casi no tienen texto en el HTML (se pintan con JavaScript, la galería también)")
    fotos = [f["fotos"] for f in fichas]
    if not any(fotos):
        return desconocido("las fichas no tienen fotos en el HTML (la galería se carga con JavaScript)")
    media = median(fotos)
    evidencia = f"{media:g} fotos de media en {len(fichas)} inmuebles (mínimo: {minimo})"
    # Algunas galerías cargan el resto de fotos al abrirlas: un «pocas» vale menos que un «muchas».
    return Observacion(media < minimo, evidencia, fichas[0]["url"], "media" if media < minimo else "alta")


@senal("INMUEBLES_SIN_VIDEO", "Inmuebles sin vídeo",
       "Ninguna de las fichas de inmueble leídas tiene vídeo ni tour virtual.")
def inmuebles_sin_video(ctx: Contexto) -> Observacion:
    if motivo := _sin_fichas(ctx):
        return desconocido(motivo)
    fichas = _fichas_leidas(ctx)
    con_video = [f for f in fichas if f["video"]]
    if con_video:
        f = con_video[0]
        return Observacion(False, f"{len(con_video)} de {len(fichas)} inmuebles con vídeo o tour ({f['video']})",
                           f["url"], "alta")
    return Observacion(True, f"ninguno de los {len(fichas)} inmuebles leídos tiene vídeo ni tour virtual",
                       fichas[0]["url"], "alta" if len(fichas) >= 2 else "media")
