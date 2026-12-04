"""Señales de empleo (docs/02_senales.md).

La página de empleo la descarga `radar decisores` (es una de sus 6 páginas internas): hasta entonces
HIRING_ROLE solo puede decidir con lo que se ve en la portada. Después, hay que repetir `radar senales`.
"""

from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, compactar, contiene_palabra, enlace_dice, patrones
from radar.senales.presencia import confianza_ausencia


def enlace_empleo(ctx: Contexto) -> tuple[str, str] | None:
    """(URL, texto) del enlace a la página de empleo o a un portal de empleo."""
    conf = patrones("patrones_senales")["empleo"]
    for url, texto in ctx.enlaces:
        host = (urlsplit(url).hostname or "").lower()
        if any(host == p or host.endswith("." + p) for p in conf["portales"]):
            return url, texto or host
    for url, texto in ctx.enlaces:
        # "empleo" dentro de un texto largo (p. ej. un aviso de fondos europeos) no cuenta.
        if enlace_dice(texto, conf["textos"]):
            return url, texto
    for url, texto in ctx.enlaces:
        tramos = [t for t in urlsplit(url).path.lower().split("/") if t]
        if not ctx.es_externo(url) and tramos and tramos[0] in conf["rutas"]:
            return url, texto or tramos[0]
    return None


@senal("OPEN_ROLES", "Están contratando", "Enlace a una página de empleo o a un portal (InfoJobs, Greenhouse...).")
def open_roles(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    enlace = enlace_empleo(ctx)
    if enlace:
        url, texto = enlace
        return Observacion(True, f"enlace «{texto}»", url, "alta")
    return Observacion(False, "ningún enlace de empleo en la portada", ctx.portada.url, "media")


@senal("HIRING_ROLE", "Buscan un perfil de marketing", "Puestos de la ficha del cliente en la página de empleo.")
def hiring_role(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    palabras = (ctx.ficha or {}).get("palabras_vacante")
    if not palabras:
        return desconocido(f"la ficha del cliente {ctx.cliente or '?'} no tiene palabras_vacante")
    enlace = enlace_empleo(ctx)
    if enlace is None:
        return Observacion([], "no se ve página de empleo en la portada", ctx.portada.url,
                           "media" if confianza_ausencia(ctx) == "alta" else "baja")
    url, texto = enlace
    en_enlace = [p for p in palabras if contiene_palabra(texto, p)]
    if en_enlace:
        return Observacion(en_enlace, f"ficha {ctx.cliente}: enlace «{texto}»", url, "media")
    # La página de empleo la descarga `radar decisores`.
    pagina = next(iter(ctx.internas_de("empleo")), None)
    intento = next((p for p in ctx.internas if p.tipo == "empleo"), None)
    if pagina is None:
        if ctx.es_externo(url):
            return desconocido(f"la página de empleo está en otro sitio ({urlsplit(url).hostname}), no se visita")
        if intento is not None:
            motivo = f"HTTP {intento.estado_http}" if intento.estado_http != 200 else "sin contenido útil"
            return desconocido(f"la página de empleo ({intento.url}) no se pudo leer: {motivo}")
        return desconocido(f"hay página de empleo ({url}) pero aún no se ha descargado (radar decisores)")
    contenido = compactar(BeautifulSoup(pagina.texto, "lxml").get_text(" "))
    puestos = [p for p in palabras if contiene_palabra(contenido, p)]
    evidencia = f"ficha {ctx.cliente}: " + (", ".join(puestos) if puestos else "ningún puesto de la ficha")
    return Observacion(puestos, evidencia + " en la página de empleo", pagina.url, "media")
