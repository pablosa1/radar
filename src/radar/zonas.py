"""Provincia de una empresa, para las zonas de servicio de la ficha.

Por orden: la columna `provincia` del CSV, las dos primeras cifras del código postal (son el código
de provincia del INE) y el municipio (lista parcial en src/radar/datos/provincias.yaml).
Devuelve el nombre normalizado ("Alicante" para "Alacant") o None si no se sabe.
"""

import re
from functools import cache

from radar.nombres import sin_tildes
from radar.senales.contexto import patrones

_CP = re.compile(r"^\s*(\d{4,5})\s*$")  # Excel quita el cero: 08001 llega como 8001


def _clave(texto: str) -> str:
    return " ".join(sin_tildes(texto).replace("/", " / ").split())


@cache
def _tablas() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """(código → nombre, nombre u otro nombre → nombre, municipio → nombre)."""
    datos = patrones("provincias")
    por_codigo, por_nombre, por_municipio = {}, {}, {}
    for codigo, p in datos.items():
        nombre = p["nombre"]
        por_codigo[str(codigo).zfill(2)] = nombre
        for n in [nombre, *(p.get("otros") or [])]:
            por_nombre[_clave(n)] = nombre
        for m in p.get("municipios") or []:
            por_municipio.setdefault(_clave(m), nombre)
    return por_codigo, por_nombre, por_municipio


def nombre_provincia(texto: str | None) -> str | None:
    """'alacant' → 'Alicante'. None si no es una provincia."""
    if not texto or not texto.strip():
        return None
    nombres = _tablas()[1]
    # "Murcia (Región de)", "Alicante, provincia de": vale también lo de antes del paréntesis o la coma.
    for candidato in (texto, re.split(r"[(,]", texto)[0]):
        if nombre := nombres.get(_clave(candidato)):
            return nombre
    return None


def provincia_de(provincia: str | None, codigo_postal: str | None, municipio: str | None) -> str | None:
    if nombre := nombre_provincia(provincia):
        return nombre
    if codigo_postal and (cp := _CP.match(codigo_postal.replace(".", ""))):
        if nombre := _tablas()[0].get(cp.group(1).zfill(5)[:2]):
            return nombre
    if municipio and municipio.strip():
        return _tablas()[2].get(_clave(municipio))
    return None


def provincia_por_codigo(codigo: str | int | None) -> str | None:
    """Nombre de la provincia con ese código del INE ("30" o 30 → "Murcia"), o None."""
    texto = str(codigo or "").strip()
    return _tablas()[0].get(texto.zfill(2)) if texto.isdigit() else None


def codigo_provincia(nombre: str | None) -> int | None:
    """Código del INE de una provincia ("Murcia" → 30), o None."""
    nombre = nombre_provincia(nombre)
    return next((int(c) for c, n in _tablas()[0].items() if n == nombre), None) if nombre else None


def mismas_provincias(lista: list[str]) -> set[str]:
    """Nombres normalizados de una lista de la ficha (valida que existan)."""
    salida = set()
    for p in lista:
        nombre = nombre_provincia(p)
        if nombre is None:
            raise ValueError(f"provincia desconocida: {p}")
        salida.add(nombre)
    return salida
