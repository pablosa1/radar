"""Señales de publicidad (docs/02_senales.md).

Tener el píxel o la etiqueta instalados no prueba que estén pagando anuncios ahora:
en el panel y en la exportación se llaman "píxel de Meta instalado" y "etiqueta de Google Ads instalada".
"""

import re

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, compactar, patrones


def _buscar(ctx: Contexto, clave: str, nombre: str) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    conf = patrones("patrones_senales")[clave]
    gtm = ctx.paginas.get("gtm")
    fuentes = [("la portada", ctx.html, ctx.portada.url, conf["portada"])]
    if ctx.gtm_texto:
        fuentes.append(("el contenedor de GTM", ctx.gtm_texto, gtm.url, conf["gtm"]))
    for donde, texto, url, expresiones in fuentes:
        # Primero las expresiones que dan el id; si no, cualquier huella.
        coincidencias = [m for e in expresiones if (m := re.search(e, texto, re.IGNORECASE))]
        if coincidencias:
            con_id = next((m for m in coincidencias if m.groups() and m.group(1)), None)
            m = con_id or coincidencias[0]
            detalle = f"id {m.group(1)}" if con_id else f"«{compactar(m.group(0))}»"
            return Observacion(True, f"{detalle} en {donde}", url, "alta")
    if ctx.carga_gtm and not ctx.gtm_texto:
        return Observacion(False, f"sin {nombre} en la portada; el contenedor de GTM no se pudo revisar",
                           ctx.portada.url, "media")
    return Observacion(False, f"sin {nombre}", ctx.portada.url, "alta")


@senal("RUNNING_META_ADS", "Píxel de Meta instalado",
       "Píxel de Meta (fbq, fbevents.js) en la portada o en el contenedor de GTM. No prueba anuncios activos.")
def running_meta_ads(ctx: Contexto) -> Observacion:
    return _buscar(ctx, "meta_ads", "píxel de Meta")


@senal("RUNNING_GOOGLE_ADS", "Etiqueta de Google Ads instalada",
       "Etiqueta AW- o conversiones de Google Ads en la portada o en GTM. No prueba anuncios activos.")
def running_google_ads(ctx: Contexto) -> Observacion:
    return _buscar(ctx, "google_ads", "etiqueta de Google Ads")
