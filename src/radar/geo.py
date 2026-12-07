"""Municipios, códigos postales y coordenadas, sin conexión (src/radar/datos/municipios.csv).

Sirve para dos cosas: comprobar que un código postal y un municipio sacados de una web existen y van
juntos (src/radar/direcciones.py), y situar cada empresa en el mapa del panel.

Los datos son del INE (códigos postales) y del IGN (centroide de cada término municipal), CC BY 4.0;
se regeneran con scripts/generar_datos_geo.mjs. El centroide es el centro del término municipal, no del
casco urbano: en municipios grandes (Lorca, Cartagena) puede caer a varios kilómetros del pueblo.
"""

import csv
import re
from dataclasses import dataclass
from functools import cache
from importlib import resources

import yaml

from radar.nombres import sin_tildes
from radar.zonas import nombre_provincia, provincia_por_codigo

# Caja de España con Canarias, Ceuta y Melilla: unas coordenadas fuera de aquí son un error de la web.
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 27.4, 44.0, -18.4, 4.6
_CP = re.compile(r"^\s*(\d{4,5})\s*$")


@dataclass(frozen=True)
class Municipio:
    ine: str
    nombre: str
    provincia: str | None
    lat: float
    lon: float


@dataclass(frozen=True)
class Ubicacion:
    lat: float
    lon: float
    precision: str  # exacta (coordenadas de la web) | municipio (centro del término municipal)
    origen: str     # web | csv
    texto: str      # cómo se ha situado, para enseñarlo


def _clave(nombre: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", sin_tildes(nombre)).split())


def _claves(nombre: str) -> set[str]:
    """Todas las formas de un nombre: "Alicante/Alacant", "Elche/Elx", "Campello (El)", "El Campello"."""
    salida = set()
    for parte in re.split(r"\s*/\s*", nombre):
        salida.add(_clave(parte))
        articulo = re.match(r"^(.*?)[,(]\s*(el|la|los|las|l'|els|les|o|a|os|as)\s*\)?$", parte.strip(), re.I)
        if articulo:  # "Campello, El" → "El Campello"
            salida.add(_clave(f"{articulo.group(2)} {articulo.group(1)}"))
        sin_articulo = re.sub(r"^(el|la|los|las|l'|els|les|o|a|os|as)\s+", "", parte.strip(), flags=re.I)
        salida.add(_clave(sin_articulo))
    return {c for c in salida if c}


@cache
def _tablas() -> tuple[dict[str, Municipio], dict[str, list[Municipio]], dict[str, list[Municipio]]]:
    """(INE → municipio, código postal → municipios, nombre → municipios)."""
    archivo = resources.files("radar") / "datos" / "municipios.csv"
    lineas = [l for l in archivo.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    por_ine, por_cp, por_nombre = {}, {}, {}
    for fila in csv.DictReader(lineas, delimiter=";"):
        m = Municipio(fila["ine"], fila["nombre"], provincia_por_codigo(fila["ine"][:2]),
                      float(fila["lat"]), float(fila["lon"]))
        por_ine[m.ine] = m
        for cp in fila["codigos_postales"].split():
            por_cp.setdefault(cp, []).append(m)
        for clave in _claves(m.nombre):
            por_nombre.setdefault(clave, []).append(m)
    alias = yaml.safe_load((resources.files("radar") / "datos" / "municipios_alias.yaml").read_text(encoding="utf-8"))
    for otro, oficial in (alias or {}).items():
        destino = por_nombre.get(_clave(oficial))
        if not destino:
            raise ValueError(f"municipios_alias.yaml: {oficial} no está en municipios.csv")
        for clave in _claves(otro):
            por_nombre.setdefault(clave, [])
            por_nombre[clave] += [m for m in destino if m not in por_nombre[clave]]
    return por_ine, por_cp, por_nombre


def normalizar_cp(texto: str | None) -> str | None:
    """'8001' → '08001' (Excel quita el cero); None si no son 4 o 5 cifras."""
    if not texto:
        return None
    m = _CP.match(str(texto).replace(".", ""))
    return m.group(1).zfill(5) if m else None


def municipios_de_cp(cp: str | None) -> list[Municipio]:
    """Municipios con ese código postal (un código puede servir a varios). Vacío si no existe."""
    cp = normalizar_cp(cp)
    return list(_tablas()[1].get(cp, [])) if cp else []


def cp_existe(cp: str | None) -> bool:
    return bool(municipios_de_cp(cp))


def buscar_municipio(nombre: str | None, provincia: str | None = None, cp: str | None = None) -> Municipio | None:
    """El municipio con ese nombre. Si hay varios iguales, el de la provincia o el código postal dados;
    si sigue habiendo varios, ninguno (mejor no situar que situar mal)."""
    if not nombre or not nombre.strip():
        return None
    candidatos: list[Municipio] = []
    for clave in _claves(nombre):
        candidatos += [m for m in _tablas()[2].get(clave, []) if m not in candidatos]
    if cp and (del_cp := [m for m in candidatos if m in municipios_de_cp(cp)]):
        candidatos = del_cp
    provincia = nombre_provincia(provincia)
    if provincia and len(candidatos) > 1:
        candidatos = [m for m in candidatos if m.provincia == provincia]
    return candidatos[0] if len(candidatos) == 1 else None


def municipio_de(cp: str | None, nombre: str | None = None, provincia: str | None = None) -> Municipio | None:
    """El municipio de una dirección: por el código postal y, si sirve a varios, por el nombre."""
    del_cp = municipios_de_cp(cp)
    if len(del_cp) == 1:
        return del_cp[0]
    if del_cp:
        if nombre and (m := buscar_municipio(nombre, cp=cp)) in del_cp:
            return m
        return None
    return buscar_municipio(nombre, provincia)


def provincia_por_cp(cp: str | None) -> str | None:
    """Las dos primeras cifras del código postal son la provincia ('30001' → 'Murcia')."""
    cp = normalizar_cp(cp)
    return provincia_por_codigo(cp[:2]) if cp else None


def municipio_cercano(lat: float, lon: float, max_km: float = 20) -> Municipio | None:
    """El municipio con el centroide más cerca de unas coordenadas (aproximado cerca de los límites)."""
    return _municipio_cercano(round(lat, 3), round(lon, 3), max_km)  # ~100 m: el panel repite las mismas


@cache
def _municipio_cercano(lat: float, lon: float, max_km: float) -> Municipio | None:
    import math

    mejor, distancia = None, max_km
    for m in _tablas()[0].values():
        dy = (m.lat - lat) * 111.2
        dx = (m.lon - lon) * 111.2 * math.cos(math.radians(lat))
        d = math.hypot(dx, dy)
        if d < distancia:
            mejor, distancia = m, d
    return mejor


def en_espana(lat: float | None, lon: float | None) -> bool:
    return lat is not None and lon is not None and LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX


# Columnas del CSV con coordenadas (clave_columna del nombre). Un enlace de mapa vale si su columna
# lleva "maps" o "mapa" en el nombre: se leen las coordenadas escritas en el enlace, sin abrirlo.
_COLUMNAS_LAT = ("latitud", "latitude", "lat")
_COLUMNAS_LON = ("longitud", "longitude", "lon", "lng")


def coordenadas_csv(fila: dict) -> tuple[float, float] | None:
    """Coordenadas que trae la lista de entrada (columnas extra del CSV), o None."""
    import json

    from radar.csv_entrada import clave_columna

    if not fila.get("extra_json"):
        return None
    try:
        extra = {clave_columna(k): str(v).strip() for k, v in json.loads(fila["extra_json"]).items() if v}
    except (ValueError, TypeError, AttributeError):
        return None

    def numero(claves):
        for clave, valor in extra.items():
            if clave in claves or clave.removeprefix("csv_") in claves:
                try:
                    return float(valor.replace(",", "."))
                except ValueError:
                    return None
        return None

    def valida(c):  # dentro de España y cerca de algún municipio: fuera el mar o Marruecos (a veces vienen mal)
        return c if c and en_espana(*c) and municipio_cercano(*c) is not None else None

    lat, lon = numero(_COLUMNAS_LAT), numero(_COLUMNAS_LON)
    if lat is not None and lon is not None:
        return valida((lat, lon))
    from radar.direcciones import coordenadas_de_url

    for clave, valor in extra.items():
        if ("maps" in clave or "mapa" in clave) and valor.startswith(("http://", "https://")):
            if c := valida(coordenadas_de_url(valor)):
                return c
    return None


def provincia_por_coordenadas(lat: float, lon: float) -> str | None:
    m = municipio_cercano(lat, lon)
    return m.provincia if m else None


def ubicar(fila: dict, direccion: dict | None = None) -> Ubicacion | None:
    """Dónde poner una empresa en el mapa. Por orden: coordenadas de su web, coordenadas de la lista (CSV),
    municipio de la dirección de su web y municipio (o código postal) del CSV. None si no hay forma de saberlo."""
    if direccion and direccion.get("precision") == "exacta" and en_espana(direccion.get("lat"), direccion.get("lon")):
        return Ubicacion(direccion["lat"], direccion["lon"], "exacta", "web", "coordenadas de su web")
    if c := coordenadas_csv(fila):
        m = municipio_cercano(*c)
        return Ubicacion(c[0], c[1], "exacta", "csv",
                         "coordenadas de la lista" + (f" ({m.nombre})" if m else ""))
    if direccion:
        m = municipio_de(direccion.get("codigo_postal"), direccion.get("municipio"), direccion.get("provincia"))
        if m:
            return Ubicacion(m.lat, m.lon, "municipio", "web", f"centro de {m.nombre} (dirección de su web)")
    cp = normalizar_cp(fila.get("codigo_postal"))
    m = municipio_de(cp, fila.get("municipio"), fila.get("provincia"))
    if m is None and cp is None:
        m = buscar_municipio(fila.get("municipio"), fila.get("provincia"))
    if m:
        return Ubicacion(m.lat, m.lon, "municipio", "csv", f"centro de {m.nombre} (CSV)")
    return None
