"""Señales de tipo de negocio y de sector (docs/02_senales.md). Dependen de la ficha del cliente.

El tipo de negocio sale del nombre, la columna de sector del CSV y la portada (src/radar/tipo_negocio.py); el
sector objetivo o descartado es ese tipo, si la ficha lo tiene en `sectores_objetivo` o `sectores_descartados`.
La detección de competencia (ES_COMPETIDOR) se quitó el 2026-12-08 a petición del usuario: daba falsos positivos
(inmobiliarias con un encabezado de "social media") y ninguna empresa se descarta ya por ser de otro tipo.
"""

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, compactar
from radar.tipo_negocio import TipoNegocio, detectar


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


def tipo_de_contexto(ctx: Contexto) -> TipoNegocio | None:
    """El tipo de negocio por el nombre, el sector del CSV y (si se pudo abrir) la portada."""
    if "tipo" not in ctx.memo:
        zonas = [("nombre", ctx.nombre), ("sector del CSV", ctx.sector), ("dominio", ctx.dominio)]
        if ctx.falta_web() is None:
            zonas += _zonas(ctx)
        ctx.memo["tipo"] = detectar(zonas, ctx.ficha)
    return ctx.memo["tipo"]


def _url(ctx: Contexto) -> str | None:
    return ctx.portada.url if ctx.falta_web() is None else None


@senal("TIPO_NEGOCIO", "Tipo de negocio",
       "Por el nombre, la columna de sector del CSV, el dominio y el título, la descripción y los encabezados de la portada"
       " (src/radar/datos/tipos_negocio.yaml y los sectores de la ficha). Gana el tipo con más puntos.")
def tipo_negocio(ctx: Contexto) -> Observacion:
    tipo = tipo_de_contexto(ctx)
    if tipo is None:
        dice = "ni el nombre ni el sector del CSV" + (" ni la portada" if ctx.falta_web() is None else "")
        return Observacion(False, f"{dice} dicen un tipo de negocio conocido", _url(ctx), "media")
    return Observacion(tipo.tipo, f"{tipo.evidencia} ({tipo.puntos} puntos)", _url(ctx), "media")


def _sector(ctx: Contexto, campo: str) -> Observacion:
    sectores = (ctx.ficha or {}).get(campo)
    if not sectores:
        return desconocido(f"la ficha del cliente {ctx.cliente or '?'} no tiene {campo}")
    tipo = tipo_de_contexto(ctx)
    if tipo is not None and tipo.tipo in sectores:
        return Observacion(tipo.tipo, f"ficha {ctx.cliente}: {tipo.evidencia}", _url(ctx), "media")
    return Observacion(False, f"ficha {ctx.cliente}: es {tipo.tipo if tipo else 'de un tipo sin reconocer'}",
                       _url(ctx), "media")


@senal("SECTOR_OBJETIVO", "Sector objetivo del cliente",
       "Su tipo de negocio es un sector de `sectores_objetivo` de la ficha.")
def sector_objetivo(ctx: Contexto) -> Observacion:
    return _sector(ctx, "sectores_objetivo")


@senal("SECTOR_DESCARTADO", "Sector que el cliente no quiere",
       "Su tipo de negocio es un sector de `sectores_descartados` de la ficha (no descarta: se informa).")
def sector_descartado(ctx: Contexto) -> Observacion:
    return _sector(ctx, "sectores_descartados")
