"""Ajustes generales.

La carpeta de datos es ./datos por defecto; se puede cambiar con la variable de
entorno RADAR_DATOS (las pruebas la usan para trabajar en una carpeta temporal).
La carga de la ficha del cliente llega en la fase 6.
"""

import os
from pathlib import Path


def carpeta_datos() -> Path:
    return Path(os.environ.get("RADAR_DATOS", "datos"))


def ruta_bd() -> Path:
    return carpeta_datos() / "radar.db"
