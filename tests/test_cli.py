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


def test_panel_arranca_solo_en_127_0_0_1(monkeypatch, carpeta_datos):
    import uvicorn

    llamadas = {}
    monkeypatch.setattr(uvicorn, "run", lambda app_web, **opciones: llamadas.update(opciones))
    resultado = runner.invoke(app, ["panel", "--no-abrir", "--puerto", "8799"])
    assert resultado.exit_code == 0, resultado.output
    assert llamadas["host"] == "127.0.0.1" and llamadas["port"] == 8799
    assert "http://127.0.0.1:8799/?t=" in resultado.output


def test_panel_no_abre_el_navegador_si_el_servidor_falla(monkeypatch, carpeta_datos):
    import threading
    import uvicorn

    temporizadores = []
    original = threading.Timer

    def timer(*args, **kwargs):
        t = original(*args, **kwargs)
        temporizadores.append(t)
        return t

    def falla(*_a, **_k):
        raise SystemExit(1)

    monkeypatch.setattr(threading, "Timer", timer)
    monkeypatch.setattr(uvicorn, "run", falla)
    runner.invoke(app, ["panel", "--puerto", "8798"])
    assert temporizadores and temporizadores[0].finished.is_set()  # cancelado
