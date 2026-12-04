"""`radar perfil` sobre un lote: guardado, caché, reanudación, aplazados y CLI. Sin internet."""

import httpx
import respx
from typer.testing import CliRunner

from radar.cli import app
from radar.descarga.cache import Cache
from radar.exclusion import anadir
from radar.importar import importar_csv
from radar.perfil import empresas_pendientes, ejecutar_perfil

from conftest import FIXTURES
from test_perfil import PORTADA, dns_ok, nuevo_cliente

DOMINIOS = ["uno-ejemplo.es", "dos-ejemplo.es", "tres-ejemplo.es"]


def preparar_lote(con, tmp_path, dominios=DOMINIOS):
    csv = tmp_path / "e.csv"
    csv.write_text("web\n" + "\n".join(dominios) + "\n", encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    return con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]


def simular_web(dominio, portada=PORTADA):
    respx.get(f"https://{dominio}/robots.txt").respond(404)
    ruta = respx.get(f"https://{dominio}/").respond(200, content=portada)
    respx.get(f"https://{dominio}/sitemap.xml").respond(404)
    return ruta


def correr(con, lote_id, carpeta, **opciones):
    forzar = opciones.pop("forzar", False)
    limite = opciones.pop("limite", None)
    pendientes = empresas_pendientes(con, lote_id, forzar=forzar, limite=limite)
    return ejecutar_perfil(con, lote_id, pendientes.empresas, nuevo_cliente(), Cache(carpeta), con_gtm=False)


@respx.mock
def test_guarda_estado_paginas_y_cache(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path)
    for d in DOMINIOS:
        simular_web(d)
    r = correr(con, lote_id, carpeta_datos)
    assert r.procesadas == 3 and r.por_estado == {"ok": 3}

    fila = con.execute("SELECT estado_perfil, perfil_en FROM empresas WHERE dominio = 'uno-ejemplo.es'").fetchone()
    assert fila["estado_perfil"] == "ok" and fila["perfil_en"]
    paginas = con.execute("SELECT tipo, estado_http, ruta_cache FROM paginas ORDER BY id").fetchall()
    assert [p["tipo"] for p in paginas] == ["robots", "portada", "sitemap"] * 3
    portada = next(p for p in paginas if p["tipo"] == "portada")
    assert Cache(carpeta_datos).leer(portada["ruta_cache"]) == PORTADA
    # la misma portada en 3 empresas se guarda una sola vez (por su hash)
    assert len(list((carpeta_datos / "cache").glob("*.gz"))) == 1
    assert con.execute("SELECT COUNT(*) FROM ejecuciones WHERE fase = 'perfil'").fetchone()[0] == 1


@respx.mock
def test_perfil_reciente_no_se_repite_salvo_forzar(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path)
    rutas = [simular_web(d) for d in DOMINIOS]
    correr(con, lote_id, carpeta_datos)
    pendientes = empresas_pendientes(con, lote_id)
    assert (len(pendientes.empresas), pendientes.recientes) == (0, 3)
    correr(con, lote_id, carpeta_datos, forzar=True)
    assert all(r.call_count == 2 for r in rutas)


@respx.mock
def test_caidas_se_reintentan_en_la_siguiente_ejecucion(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["uno-ejemplo.es"])
    respx.get("https://uno-ejemplo.es/robots.txt").respond(404)
    respx.get("https://uno-ejemplo.es/").respond(500)
    correr(con, lote_id, carpeta_datos)
    assert len(empresas_pendientes(con, lote_id).empresas) == 1


@respx.mock
def test_limite_y_reanudar(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path)
    for d in DOMINIOS:
        simular_web(d)
    assert correr(con, lote_id, carpeta_datos, limite=2).procesadas == 2
    assert correr(con, lote_id, carpeta_datos).procesadas == 1  # solo la que faltaba


@respx.mock
def test_excluidas_no_se_tocan(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path)
    anadir(con, "dominio", "dos-ejemplo.es", "pidió baja", "manual")
    simular_web("uno-ejemplo.es")
    simular_web("tres-ejemplo.es")
    r = correr(con, lote_id, carpeta_datos)  # dos-ejemplo.es no está simulado: si se pidiera, fallaría
    assert r.procesadas == 2


@respx.mock
def test_429_se_deja_para_el_final(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["uno-ejemplo.es", "dos-ejemplo.es"])
    respx.get("https://uno-ejemplo.es/robots.txt").mock(
        side_effect=[httpx.Response(429), httpx.Response(404)]
    )
    respx.get("https://uno-ejemplo.es/").respond(200, content=PORTADA)
    respx.get("https://uno-ejemplo.es/sitemap.xml").respond(404)
    simular_web("dos-ejemplo.es")
    r = correr(con, lote_id, carpeta_datos)
    assert r.aplazadas == 1
    assert r.por_estado == {"ok": 2}


@respx.mock
def test_429_repetido_queda_caida(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["uno-ejemplo.es"])
    respx.get("https://uno-ejemplo.es/robots.txt").respond(429)
    r = correr(con, lote_id, carpeta_datos)
    assert r.por_estado == {"caida": 1}
    detalle = con.execute("SELECT perfil_detalle FROM empresas WHERE dominio = 'uno-ejemplo.es'").fetchone()[0]
    assert "429" in detalle


@respx.mock
def test_error_interno_en_una_web_no_para_el_lote(con, tmp_path, carpeta_datos, monkeypatch):
    lote_id = preparar_lote(con, tmp_path)
    for d in DOMINIOS:
        simular_web(d)
    original = __import__("radar.perfil", fromlist=["detectar_aparcada"]).detectar_aparcada

    def falla_en_dos(html):
        if "dos" in html:
            raise ValueError("HTML imposible")
        return original(html)

    monkeypatch.setattr("radar.perfil.detectar_aparcada", falla_en_dos)
    respx.get("https://dos-ejemplo.es/").respond(200, text="<html>dos</html>")
    r = correr(con, lote_id, carpeta_datos)
    assert r.procesadas == 3 and r.errores == 1
    assert r.por_estado == {"ok": 2, "caida": 1}
    detalle = con.execute("SELECT perfil_detalle FROM empresas WHERE dominio = 'dos-ejemplo.es'").fetchone()[0]
    assert detalle.startswith("error interno: ValueError")


@respx.mock
def test_gtm_tambien_se_descarga_en_lote(con, tmp_path, carpeta_datos):
    from test_perfil import GTM, GTM_JS, GTM_ROBOTS

    lote_id = preparar_lote(con, tmp_path, ["uno-ejemplo.es"])
    simular_web("uno-ejemplo.es")
    respx.get(GTM_ROBOTS).respond(404)
    respx.get(GTM_JS).respond(200, content=GTM)
    pendientes = empresas_pendientes(con, lote_id)
    ejecutar_perfil(con, lote_id, pendientes.empresas, nuevo_cliente(), Cache(carpeta_datos), con_gtm=True)
    tipos = [f[0] for f in con.execute("SELECT tipo FROM paginas ORDER BY id")]
    assert tipos == ["robots", "portada", "sitemap", "gtm"]


def test_purgar_borra_archivos_huerfanos(con, carpeta_datos):
    (carpeta_datos / "cache").mkdir(parents=True)
    (carpeta_datos / "cache" / "huerfano.gz").write_bytes(b"x")
    assert Cache(carpeta_datos).purgar(con) == 1


def test_purgar_borra_contenido_de_mas_de_90_dias(con, carpeta_datos):
    con.execute("INSERT INTO empresas (id, dominio, creado_en) VALUES (1, 'a.es', '2026-01-01')")
    cache = Cache(carpeta_datos)
    cache.guardar(con, 1, "https://a.es/", "portada", 200, b"<html>vieja</html>")
    cache.guardar(con, 1, "https://a.es/robots.txt", "robots", 200, b"reciente")
    con.execute("UPDATE paginas SET descargada_en = '2025-01-01T00:00:00+00:00' WHERE tipo = 'portada'")
    con.commit()
    assert cache.purgar(con) == 1
    filas = dict(con.execute("SELECT tipo, ruta_cache FROM paginas").fetchall())
    assert filas["portada"] is None and filas["robots"] is not None
    assert len(list((carpeta_datos / "cache").glob("*.gz"))) == 1


# --- Línea de comandos ----------------------------------------------------------------

runner = CliRunner()


def test_cli_sin_contacto_se_niega(carpeta_datos, monkeypatch):
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    monkeypatch.delenv("RADAR_CONTACTO", raising=False)
    runner.invoke(app, ["importar", str(FIXTURES / "empresas_ejemplo.csv"), "--cliente", "mafix", "--lote", "l1"])
    resultado = runner.invoke(app, ["perfil", "--lote", "l1"])
    assert resultado.exit_code == 2
    assert "RADAR_CONTACTO" in resultado.output


@respx.mock
def test_cli_perfil(carpeta_datos, monkeypatch, tmp_path):
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    monkeypatch.setenv("RADAR_CONTACTO", "pruebas@ejemplo.es")
    monkeypatch.setattr("radar.descarga.cliente._resolver_dns", dns_ok)
    monkeypatch.setattr("radar.descarga.cliente.ClienteDescarga.intervalo", lambda self, _: 0)
    csv = tmp_path / "e.csv"
    csv.write_text("web\nuno-ejemplo.es\n", encoding="utf-8")
    runner.invoke(app, ["importar", str(csv), "--cliente", "mafix", "--lote", "l1"])
    simular_web("uno-ejemplo.es")

    resultado = runner.invoke(app, ["perfil", "--lote", "l1", "--sin-gtm"])
    assert resultado.exit_code == 0, resultado.output
    assert "Se van a analizar 1 empresas" in resultado.output
    assert "uno-ejemplo.es: ok" in resultado.output
    assert "Hecho: 1 empresas (ok 1)" in resultado.output

    resultado = runner.invoke(app, ["estado", "--lote", "l1"])
    assert "Perfil:      1 / 1  (ok 1)" in resultado.output


@respx.mock
def test_guarda_solo_las_cabeceras_utiles(con, tmp_path, carpeta_datos):
    import json

    lote_id = preparar_lote(con, tmp_path, ["uno-ejemplo.es"])
    respx.get("https://uno-ejemplo.es/robots.txt").respond(404)
    respx.get("https://uno-ejemplo.es/").respond(
        200, content=PORTADA, headers={"x-powered-by": "PHP/8.2", "set-cookie": "sesion=secreta"})
    respx.get("https://uno-ejemplo.es/sitemap.xml").respond(404)
    correr(con, lote_id, carpeta_datos)
    fila = con.execute("SELECT cabeceras_json FROM paginas WHERE tipo = 'portada'").fetchone()
    cabeceras = json.loads(fila[0])
    assert cabeceras["x-powered-by"] == "PHP/8.2"
    assert "set-cookie" not in cabeceras


@respx.mock
def test_antibots_queda_en_su_estado(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["uno-ejemplo.es"])
    respx.get("https://uno-ejemplo.es/robots.txt").respond(404)
    respx.get("https://uno-ejemplo.es/").respond(403)
    r = correr(con, lote_id, carpeta_datos)
    assert r.por_estado == {"bloqueada_antibots": 1}
