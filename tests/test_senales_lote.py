"""`radar senales` e `radar informe` sobre un lote: contexto desde la caché, historial y CLI. Sin internet."""

import json
from datetime import date

import pytest
import respx
from typer.testing import CliRunner

from radar.cli import app
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.exclusion import anadir
from radar.importar import importar_csv
from radar.senales.contexto import cargar_contexto
from radar.senales.ejecucion import ejecutar_senales

from conftest import FIXTURES
from test_perfil import dns_ok

COMPLETA = (FIXTURES / "senales" / "portada_completa.html").read_bytes()
SENCILLA = (FIXTURES / "senales" / "portada_sencilla.html").read_bytes()
HOY = date(2026, 12, 4)
runner = CliRunner()


@pytest.fixture
def fichas(tmp_path, monkeypatch):
    carpeta = tmp_path / "clientes"
    carpeta.mkdir()
    (carpeta / "mafix.yaml").write_text(
        "cliente: mafix\nsectores_objetivo: {inmobiliaria: [inmobiliaria]}\npalabras_vacante: [community manager]\n",
        encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(carpeta))
    return carpeta


def preparar(con, tmp_path, webs=("uno-ejemplo.es", "dos-ejemplo.es"), cliente="mafix"):
    csv = tmp_path / "e.csv"
    csv.write_text("nombre;web\n" + "\n".join(f"Empresa {i};{w}" for i, w in enumerate(webs)) + "\nSin web;\n",
                   encoding="utf-8")
    importar_csv(con, csv, cliente, "l1")
    return con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]


def id_de(con, dominio):
    return con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]


def perfil_guardado(con, cache, dominio, portada, estado="ok"):
    """Simula un perfil ya hecho: páginas en la caché y estado en la empresa."""
    empresa_id = id_de(con, dominio)
    with con:
        cache.guardar(con, empresa_id, f"https://{dominio}/robots.txt", "robots", 404, b"")
        cache.guardar(con, empresa_id, f"https://{dominio}/", "portada", 200, portada,
                      {"content-type": "text/html; charset=utf-8"})
        cache.guardar(con, empresa_id, f"https://{dominio}/sitemap.xml", "sitemap", 404, b"")
        con.execute("UPDATE empresas SET estado_perfil = ?, perfil_en = ? WHERE id = ?", (estado, ahora(), empresa_id))
    return empresa_id


def actuales(con, empresa_id):
    return {f["senal"]: f for f in con.execute("SELECT * FROM senales_actuales WHERE empresa_id = ?", (empresa_id,))}


def test_guarda_una_observacion_por_senal_con_evidencia(con, tmp_path, carpeta_datos, fichas):
    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)
    r = ejecutar_senales(con, lote_id, cache, hoy=HOY)
    assert r.procesadas == 2  # uno-ejemplo.es y la fila sin web; dos-ejemplo.es aún no tiene perfil
    assert r.sin_perfil == 1 and r.errores == 0

    obs = actuales(con, uno)
    assert json.loads(obs["RUNNING_META_ADS"]["valor_json"]) is True
    assert "987654321098765" in obs["RUNNING_META_ADS"]["evidencia"]
    assert obs["RUNNING_META_ADS"]["url_origen"] == "https://uno-ejemplo.es/"
    assert obs["SITE_PAGE_COUNT"]["valor_json"] is None  # sin sitemap: desconocido, con su motivo
    assert obs["SITE_PAGE_COUNT"]["evidencia"].startswith("sin sitemap")

    sin_web = con.execute("SELECT id FROM empresas WHERE dominio IS NULL").fetchone()[0]
    assert json.loads(actuales(con, sin_web)["NO_WEBSITE"]["valor_json"]) is True
    assert r.positivas["NO_WEBSITE"] == 1


def test_repetir_no_duplica_y_forzar_si(con, tmp_path, carpeta_datos, fichas):
    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)
    primera = ejecutar_senales(con, lote_id, cache, hoy=HOY)
    total = con.execute("SELECT COUNT(*) FROM observaciones").fetchone()[0]
    segunda = ejecutar_senales(con, lote_id, cache, hoy=HOY)
    assert segunda.nuevas == 0 and segunda.sin_cambios == primera.nuevas
    assert con.execute("SELECT COUNT(*) FROM observaciones").fetchone()[0] == total
    forzada = ejecutar_senales(con, lote_id, cache, hoy=HOY, forzar=True)
    assert forzada.nuevas == primera.nuevas


def test_cambio_en_la_web_queda_en_el_historial(con, tmp_path, carpeta_datos, fichas):
    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)
    ejecutar_senales(con, lote_id, cache, hoy=HOY)
    perfil_guardado(con, cache, "uno-ejemplo.es", SENCILLA)  # nuevo perfil: ya no tiene píxel
    ejecutar_senales(con, lote_id, cache, hoy=HOY)
    historial = con.execute(
        "SELECT valor_json FROM observaciones WHERE empresa_id = ? AND senal = 'RUNNING_META_ADS' ORDER BY id", (uno,)
    ).fetchall()
    assert [json.loads(f[0]) for f in historial] == [True, False]
    assert json.loads(actuales(con, uno)["RUNNING_META_ADS"]["valor_json"]) is False


def test_el_contexto_solo_usa_el_ultimo_perfil(con, tmp_path, carpeta_datos):
    preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)
    with con:
        cache.guardar(con, uno, "https://uno-ejemplo.es/post-sitemap.xml", "subsitemap", 200, b"<urlset></urlset>")
        cache.guardar(con, uno, "https://uno-ejemplo.es/robots.txt", "robots", 404, b"")  # empieza otro perfil
        cache.guardar(con, uno, "https://uno-ejemplo.es/", "portada", 200, SENCILLA)
    ctx = cargar_contexto(con, cache, uno)
    assert ctx.portada.cuerpo == SENCILLA
    assert "sitemap" not in ctx.paginas and ctx.subsitemaps == []


def test_excluidas_no_se_analizan(con, tmp_path, carpeta_datos, fichas):
    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)
    anadir(con, "dominio", "uno-ejemplo.es", "pidió baja", "manual")
    r = ejecutar_senales(con, lote_id, cache, hoy=HOY)
    assert r.excluidas == 1
    assert actuales(con, uno) == {}


def test_sin_ficha_las_senales_del_cliente_son_desconocidas(con, tmp_path, carpeta_datos, fichas):
    lote_id = preparar(con, tmp_path, cliente="otro")
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)
    r = ejecutar_senales(con, lote_id, cache, hoy=HOY)
    assert r.ficha is False
    assert actuales(con, uno)["SECTOR_OBJETIVO"]["valor_json"] is None


def test_error_en_una_senal_no_para_el_lote(con, tmp_path, carpeta_datos, fichas, monkeypatch):
    from radar.senales.catalogo import catalogo

    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", COMPLETA)

    def falla(_ctx):
        raise RuntimeError("fallo de prueba")

    definicion = catalogo()["SIN_VIDEO"]
    monkeypatch.setattr(definicion, "funcion", falla)
    r = ejecutar_senales(con, lote_id, cache, hoy=HOY)
    assert r.errores == 2  # una por empresa analizada (la de web y la fila sin web)
    obs = actuales(con, uno)
    assert obs["SIN_VIDEO"]["valor_json"] is None and "fallo de prueba" in obs["SIN_VIDEO"]["evidencia"]
    assert json.loads(obs["RUNNING_META_ADS"]["valor_json"]) is True


@respx.mock
def test_cli_perfil_senales_e_informe(carpeta_datos, monkeypatch, tmp_path, fichas):
    """De punta a punta: perfil con HTTP simulado, señales e informe."""
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    monkeypatch.setenv("RADAR_CONTACTO", "pruebas@ejemplo.es")
    monkeypatch.setattr("radar.descarga.cliente._resolver_dns", dns_ok)
    monkeypatch.setattr("radar.descarga.cliente.ClienteDescarga.intervalo", lambda self, _: 0)
    csv = tmp_path / "e.csv"
    csv.write_text("web\nuno-ejemplo.es\n", encoding="utf-8")
    runner.invoke(app, ["importar", str(csv), "--cliente", "mafix", "--lote", "l1"])
    respx.get("https://uno-ejemplo.es/robots.txt").respond(404)
    respx.get("https://uno-ejemplo.es/").respond(200, content=COMPLETA, headers={"content-type": "text/html"})
    respx.get("https://uno-ejemplo.es/sitemap.xml").respond(404)

    assert runner.invoke(app, ["perfil", "--lote", "l1", "--sin-gtm"]).exit_code == 0
    resultado = runner.invoke(app, ["senales", "--lote", "l1"])
    assert resultado.exit_code == 0, resultado.output
    assert "1 empresas analizadas" in resultado.output
    assert "Píxel de Meta instalado: 1" in resultado.output

    resultado = runner.invoke(app, ["informe", "https://www.uno-ejemplo.es/"])
    assert resultado.exit_code == 0, resultado.output
    assert "Perfil: ok" in resultado.output
    assert "Píxel de Meta instalado [RUNNING_META_ADS]: sí (confianza alta)" in resultado.output
    assert "Redes enlazadas [REDES_ENLAZADAS]: instagram barejemplo" in resultado.output
    assert "Tamaño de la web [SITE_PAGE_COUNT]: desconocido" in resultado.output

    resultado = runner.invoke(app, ["informe", "no-existe.es"])
    assert resultado.exit_code == 2


def test_cli_senales_lote_inexistente(carpeta_datos, monkeypatch):
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    runner.invoke(app, ["iniciar"])
    resultado = runner.invoke(app, ["senales", "--lote", "nada"])
    assert resultado.exit_code == 2
