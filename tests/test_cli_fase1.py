"""Flujo de la fase 1 por la línea de comandos, como lo usará el equipo."""

from typer.testing import CliRunner

from radar.cli import app

from conftest import FIXTURES

runner = CliRunner()


def ejecutar(*args):
    resultado = runner.invoke(app, [str(a) for a in args])
    return resultado.exit_code, resultado.output


def test_flujo_completo(carpeta_datos):
    codigo, salida = ejecutar("iniciar")
    assert codigo == 0, salida
    assert (carpeta_datos / "radar.db").exists()

    codigo, salida = ejecutar("exclusiones", "importar", FIXTURES / "exclusiones_ejemplo.csv")
    assert codigo == 0, salida
    assert "Exclusiones nuevas: 2" in salida

    codigo, salida = ejecutar("importar", FIXTURES / "empresas_ejemplo.csv", "--cliente", "mafix", "--lote", "prueba-01")
    assert codigo == 0, salida
    assert "10 filas" in salida
    assert "punto y coma" in salida
    assert "Empresas con web:          5" in salida
    assert "Excluidas:                 1" in salida

    codigo, salida = ejecutar("estado", "--lote", "prueba-01")
    assert codigo == 0, salida
    assert "Empresas en el lote: 8  (con web 5 · sin web 3)" in salida
    assert "Excluidas:           1" in salida
    assert "Para procesar:       4" in salida
    assert "Perfil:      0 / 4" in salida

    codigo, salida = ejecutar("estado")
    assert codigo == 0
    assert "prueba-01" in salida


def test_exclusion_anadir(carpeta_datos):
    codigo, salida = ejecutar("exclusiones", "anadir", "dominio", "https://www.ejemplo.es/", "--motivo", "pidió baja")
    assert codigo == 0, salida
    assert "Excluido dominio ejemplo.es" in salida
    codigo, salida = ejecutar("exclusiones", "anadir", "dominio", "ejemplo.es")
    assert "ya estaba" in salida


def test_errores_sin_traza(carpeta_datos, tmp_path):
    codigo, salida = ejecutar("importar", tmp_path / "no.csv", "--cliente", "mafix", "--lote", "x")
    assert codigo == 2
    assert "Error: No existe" in salida
    assert "Traceback" not in salida

    codigo, salida = ejecutar("estado", "--lote", "no-existe")
    assert codigo == 2
    assert "No existe el lote" in salida

    codigo, salida = ejecutar("exclusiones", "anadir", "telefono", "968")
    assert codigo == 2
