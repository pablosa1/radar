from pathlib import Path

import pytest

from radar.db import conectar

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def carpeta_datos(tmp_path, monkeypatch):
    """Cada prueba trabaja con su propia base de datos en una carpeta temporal."""
    monkeypatch.setenv("RADAR_DATOS", str(tmp_path / "datos"))
    return tmp_path / "datos"


@pytest.fixture
def con(carpeta_datos):
    conexion = conectar(carpeta_datos / "radar.db")
    yield conexion
    conexion.close()
