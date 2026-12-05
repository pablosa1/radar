"""Señales de descarte y de sector (docs/02_senales.md). Dependen de la ficha del cliente."""

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, compactar, contiene_palabra


def _zonas(ctx: Contexto) -> list[tuple[str, str]]:
    """Título, descripción y encabezados de la portada: donde una empresa dice a qué se dedica."""
    sopa = ctx.sopa
    zonas = []
    if sopa.title:
        zonas.append(("título", sopa.title.get_text(" ")))
    descripcion = sopa.find("meta", attrs={"name": "description"})
    if descripcion and descripcion.get("content"):
        zonas.append(("descripción", descripcion["content"]))
    zonas += [(h.name, h.get_text(" ")) for h in sopa.find_all(["h1", "h2", "h3"])]
    return [(zona, compactar(texto)) for zona, texto in zonas]


def _buscar(ctx: Contexto, palabras: list[str]) -> tuple[str, str, str] | None:
    """(palabra, zona, texto) de la primera palabra que aparece, o None."""
    for zona, texto in _zonas(ctx):
        palabra = next((p for p in palabras if contiene_palabra(texto, p)), None)
        if palabra:
            return palabra, zona, texto
    return None


@senal("ES_COMPETIDOR", "Es competencia del cliente",
       "Palabras de la ficha del cliente en el título, la descripción o los encabezados de la portada.")
def es_competidor(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    palabras = (ctx.ficha or {}).get("palabras_competidor")
    if not palabras:
        return desconocido(f"la ficha del cliente {ctx.cliente or '?'} no tiene palabras_competidor")
    if encontrada := _buscar(ctx, palabras):
        palabra, zona, texto = encontrada
        return Observacion(True, f"ficha {ctx.cliente}: «{palabra}» en {zona}: «{texto}»", ctx.portada.url, "alta")
    return Observacion(False, f"ficha {ctx.cliente}: ninguna palabra de competidor", ctx.portada.url, "alta")


def _sector(ctx: Contexto, campo: str) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    sectores = (ctx.ficha or {}).get(campo)
    if not sectores:
        return desconocido(f"la ficha del cliente {ctx.cliente or '?'} no tiene {campo}")
    for zona, texto in _zonas(ctx):  # el título manda sobre la descripción, y esta sobre los encabezados
        for nombre, palabras in sectores.items():
            if palabra := next((p for p in palabras if contiene_palabra(texto, p)), None):
                return Observacion(nombre, f"ficha {ctx.cliente}: «{palabra}» en {zona}: «{texto}»",
                                   ctx.portada.url, "media")
    return Observacion(False, f"ficha {ctx.cliente}: ninguna palabra de {campo.replace('_', ' ')}",
                       ctx.portada.url, "media")


@senal("SECTOR_OBJETIVO", "Sector objetivo del cliente",
       "Un sector de `sectores_objetivo` de la ficha en el título, la descripción o los encabezados de la portada.")
def sector_objetivo(ctx: Contexto) -> Observacion:
    return _sector(ctx, "sectores_objetivo")


@senal("SECTOR_DESCARTADO", "Sector que el cliente no quiere",
       "Un sector de `sectores_descartados` de la ficha en el título, la descripción o los encabezados de la portada.")
def sector_descartado(ctx: Contexto) -> Observacion:
    return _sector(ctx, "sectores_descartados")
