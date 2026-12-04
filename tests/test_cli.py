from typer.testing import CliRunner

from radar import __version__
from radar.cli import app

runner = CliRunner()


def test_ayuda_lista_los_comandos():
    resultado = runner.invoke(app, ["--help"])
    assert resultado.exit_code == 0
    for comando in ["iniciar", "importar", "perfil", "senales", "decisores",
                    "verificar", "puntuar", "exportar", "todo", "estado",
                    "olvidar", "panel", "exclusiones"]:
        assert comando in resultado.output


def test_version():
    resultado = runner.invoke(app, ["--version"])
    assert resultado.exit_code == 0
    assert __version__ in resultado.output


def test_python_m_radar_funciona():
    import os
    import subprocess
    import sys

    entorno = {**os.environ, "PYTHONUTF8": "1"}
    resultado = subprocess.run([sys.executable, "-m", "radar", "--help"],
                               capture_output=True, text=True, encoding="utf-8", env=entorno)
    assert resultado.returncode == 0
    assert "Usage: radar" in resultado.stdout


def test_comando_pendiente_avisa_y_falla():
    resultado = runner.invoke(app, ["decisores"])
    assert resultado.exit_code == 1
    assert "fase 4" in resultado.output
