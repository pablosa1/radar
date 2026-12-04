"""Señales de descarte (docs/02_senales.md)."""

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, compactar, contiene_palabra


@senal("ES_COMPETIDOR", "Es competencia del cliente",
       "Palabras de la ficha del cliente en el título, la descripción o los encabezados de la portada.")
def es_competidor(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    palabras = (ctx.ficha or {}).get("palabras_competidor")
    if not palabras:
        return desconocido(f"la ficha del cliente {ctx.cliente or '?'} no tiene palabras_competidor")
    sopa = ctx.sopa
    zonas = []
    if sopa.title:
        zonas.append(("título", sopa.title.get_text(" ")))
    descripcion = sopa.find("meta", attrs={"name": "description"})
    if descripcion and descripcion.get("content"):
        zonas.append(("descripción", descripcion["content"]))
    zonas += [(h.name, h.get_text(" ")) for h in sopa.find_all(["h1", "h2", "h3"])]
    for zona, texto in zonas:
        texto = compactar(texto)
        palabra = next((p for p in palabras if contiene_palabra(texto, p)), None)
        if palabra:
            return Observacion(True, f"ficha {ctx.cliente}: «{palabra}» en {zona}: «{texto}»", ctx.portada.url, "alta")
    return Observacion(False, f"ficha {ctx.cliente}: ninguna palabra de competidor", ctx.portada.url, "alta")
