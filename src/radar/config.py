"""Ajustes generales.

La carpeta de datos es ./datos por defecto; se puede cambiar con la variable de
entorno RADAR_DATOS (las pruebas la usan para trabajar en una carpeta temporal).
Las claves y el contacto se leen de .env (ver .env.example).
Fichas de cliente: clientes/<cliente>.yaml (RADAR_CLIENTES para cambiar la carpeta), validadas
con src/radar/ficha.py.
"""

import os
import re
from pathlib import Path

import yaml

from radar.errores import ErrorRadar

DIAS_CACHE = 90


def carpeta_datos() -> Path:
    return Path(os.environ.get("RADAR_DATOS", "datos"))


def ruta_bd() -> Path:
    return carpeta_datos() / "radar.db"


def cargar_env(ruta: Path = Path(".env")) -> None:
    """Lee un .env sencillo (CLAVE=valor). No pisa variables que ya existan en el entorno."""
    if not ruta.is_file():
        return
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valor = valor.strip()
        if valor[:1] in ('"', "'"):
            valor = valor[1:].split(valor[0], 1)[0]  # entre comillas: tal cual
        else:
            valor = valor.split(" #", 1)[0].strip()  # sin comillas: se quita el comentario final
        if valor:
            os.environ.setdefault(clave.strip(), valor)


def contacto() -> str | None:
    """Email o URL que identifica a RadarBot. Sin él no se descarga nada."""
    return os.environ.get("RADAR_CONTACTO") or None


def carpeta_clientes() -> Path:
    return Path(os.environ.get("RADAR_CLIENTES", "clientes"))


def cargar_ficha(cliente: str) -> dict | None:
    """Ficha del cliente validada (docs/04_arquitectura.md), o None si no existe."""
    cliente = (cliente or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]+", cliente):
        return None
    ruta = carpeta_clientes() / f"{cliente}.yaml"
    if not ruta.is_file():
        return None
    try:
        ficha = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ErrorRadar(f"La ficha {ruta} no es un YAML válido: {error}") from error
    if not isinstance(ficha, dict):
        raise ErrorRadar(f"La ficha {ruta} está vacía o no tiene el formato esperado")
    from radar.ficha import validar_ficha

    return validar_ficha(ficha, cliente, ruta)
