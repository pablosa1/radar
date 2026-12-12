"""Señales de tipo de negocio y de sector (docs/02_senales.md). Dependen de la ficha del cliente.

El tipo de negocio sale del nombre, la columna de sector del CSV y la portada (src/radar/tipo_negocio.py); el
sector objetivo o descartado es ese tipo, si la ficha lo tiene en `sectores_objetivo` o `sectores_descartados`.
La detección de competencia (ES_COMPETIDOR) se quitó el 2026-12-08 a petición del usuario: daba falsos positivos
(inmobiliarias con un encabezado de "social media") y ninguna empresa se descarta ya por ser de otro tipo.
"""

import re
import sqlite3

from radar.nombres import es_nombre_de_pila, nombre_de_persona, sin_tildes
from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, compactar, es_de_maps, patrones, telefono_y_direccion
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


# --- fichas de Google Maps que no son un negocio al que escribir ------------------------------------

def _tiene_web(ctx: Contexto) -> bool:
    return bool(ctx.dominio or ctx.web_marca)


@senal("FICHA_SIN_DATOS", "Ficha sin datos",
       "Una ficha de Google Maps sin web (ni una red social), sin teléfono y sin dirección (ni en el CSV ni en la"
       " ficha): una ficha vacía, a menudo de un negocio que ya cerró. No hay forma de contactar ni de encontrar"
       " su web.")
def ficha_sin_datos(ctx: Contexto) -> Observacion:
    if _tiene_web(ctx):
        return Observacion(False, f"tiene web: {ctx.dominio or ctx.web_marca}", None, "alta")
    if not ctx.de_maps:
        return Observacion(False, "no es una ficha de Google Maps", None, "alta")
    if ctx.sin_web_origen != "sin web":  # enlaza una red social o un directorio: algo hay
        return Observacion(False, f"sin web propia: {ctx.sin_web_origen or 'sin motivo'}", None, "alta")
    if ctx.telefono or ctx.direccion:
        tiene = ", ".join(d for d, v in (("teléfono", ctx.telefono), ("dirección", ctx.direccion)) if v)
        return Observacion(False, f"sin web, pero con {tiene}", None, "alta")
    return Observacion(True, "sin web, sin teléfono y sin dirección", None, "alta")


def fichas_sin_negocio(con: sqlite3.Connection, lote_id: int) -> set[int]:
    """Empresas del lote con FICHA_SIN_DATOS o NO_ES_NEGOCIO: no se les busca la web ni el Instagram, porque no
    hay nada que encontrar. Se calcula con sus datos de ahora (no hace falta haber pasado las señales)."""
    salida = set()
    for f in con.execute("SELECT e.id, e.dominio, e.web_marca, e.nombre, e.sector, e.telefono, e.extra_json,"
                         " e.estado_perfil, e.sin_web_origen FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
                         " WHERE le.lote_id = ? AND e.dominio IS NULL AND e.web_marca IS NULL", (lote_id,)).fetchall():
        telefono, direccion = telefono_y_direccion(con, f["id"], f["telefono"], f["extra_json"])
        ctx = Contexto(None, f["estado_perfil"], nombre=f["nombre"], sector=f["sector"], telefono=telefono,
                       direccion=direccion, sin_web_origen=f["sin_web_origen"],
                       de_maps=es_de_maps(con, f["id"], f["extra_json"]))
        if ficha_sin_datos(ctx).valor is True or no_es_negocio(ctx).valor is True:
            salida.add(f["id"])
    return salida


@senal("NO_ES_NEGOCIO", "No es un negocio",
       "Su tipo en Google Maps es el de un edificio o una urbanización (patrones_senales.yaml, ficha_maps), no el"
       " de una empresa, y no tiene web.")
def no_es_negocio(ctx: Contexto) -> Observacion:
    tipo = " ".join(sin_tildes(ctx.sector or "").lower().split())
    tipos = {" ".join(sin_tildes(t).lower().split()) for t in patrones("patrones_senales")["ficha_maps"]["no_es_negocio"]}
    if tipo in tipos and not _tiene_web(ctx):
        return Observacion(True, f"tipo en Google Maps: {ctx.sector}", None, "alta")
    return Observacion(False, f"tipo en Google Maps: {ctx.sector or 'sin tipo'}" +
                       (" (con web)" if tipo in tipos else ""), None, "alta")


def nombre_de_agente(nombre: str | None) -> str | None:
    """La persona si el nombre del negocio es el de una persona («Ana Pérez Asesora Inmobiliaria» → Ana Pérez)."""
    if not nombre:
        return None
    conf = patrones("patrones_senales")["agente_individual"]
    coletilla = re.compile(r"\s*(?:" + "|".join(rf"\b{c}\b" if c[0].isalpha() else c for c in conf["coletilla"])
                           + r").*$", re.IGNORECASE)
    base = coletilla.sub("", nombre).strip(" .")
    palabras = base.split()
    no_persona = {sin_tildes(p).lower() for p in conf["no_persona"]}
    if not 2 <= len(palabras) <= 4 or not es_nombre_de_pila(palabras[0]):
        return None
    if any(sin_tildes(p).lower() in no_persona for p in palabras):
        return None
    persona = nombre_de_persona(base)
    return persona.completo if persona else None


@senal("AGENTE_INDIVIDUAL", "Agente individual",
       "El negocio es una persona (un agente o un profesional por su cuenta), no una empresa: su nombre es el de"
       " una persona, quitada la coletilla («Asesor inmobiliario», «Real Estate»…).")
def agente_individual(ctx: Contexto) -> Observacion:
    persona = nombre_de_agente(ctx.nombre)
    if persona:
        return Observacion(True, f"el nombre del negocio es el de una persona: {persona}", None, "media")
    return Observacion(False, "el nombre no es el de una persona", None, "media")
