"""Biblioteca de anuncios de Meta desde la extensión del navegador (meta_extension.py y su API). Sin internet: el
texto de las páginas sale de los fixtures de tests/fixtures/meta. Empresas inventadas."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from radar import automatico, meta_extension
from radar.anuncios_meta import TESTIGO_CADA, anotar
from radar.importar import importar_csv
from radar.instagram_extension import token
from radar.panel.app import crear_app

FIXTURES = Path(__file__).parent / "fixtures" / "meta"
BASE = "http://127.0.0.1:8765"
CSV = '"Business","Website"\n"Habitalia Alicante","habitalia-ejemplo.es"\n"Casas Mar","casas-mar-ejemplo.es"\n'


def _texto(nombre: str) -> str:
    return (FIXTURES / nombre).read_text(encoding="utf-8")


@pytest.fixture
def lote(con, tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    meta_extension.reiniciar()
    ruta = tmp_path / "lote.csv"
    ruta.write_text(CSV, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "inmobiliarias")
    yield con.execute("SELECT id FROM lotes WHERE nombre = 'inmobiliarias'").fetchone()[0]
    meta_extension.reiniciar()


def _id(con, nombre):
    return con.execute("SELECT id FROM empresas WHERE nombre = ?", (nombre,)).fetchone()[0]


def test_una_empresa_con_anuncios_y_sus_cifras(con, lote):
    tarea = meta_extension.siguiente(con, lote)
    habitalia = _id(con, "Habitalia Alicante")
    assert tarea["tipo"] == "empresa" and tarea["empresa_id"] == habitalia
    assert len(tarea["urls"]) == 2 and all(u.startswith("https://www.facebook.com/ads/library/?") for u in tarea["urls"])
    assert meta_extension.activa()  # pedir trabajo aparta al navegador invisible
    r = meta_extension.busqueda(con, habitalia, {"tipo": "empresa", "intento": 0,
                                                 "texto": _texto("resultados_habitalia.txt")})
    assert r["siguiente"] == "cifras" and r["ids"] == ["1111111111111111", "1288608246063936"]  # los de la UE, recientes antes
    assert con.execute("SELECT resultado, anuncios FROM anuncios_meta_busquedas WHERE empresa_id = ?",
                       (habitalia,)).fetchone()[:] == ("con_anuncios", 4)
    detalle = "Identificador de la biblioteca: 1288608246063936\n" + _texto("detalle_transparencia.txt")
    resumen = meta_extension.cifras(con, habitalia, {"detalles": [
        {"id": "1288608246063936", "texto": detalle},
        {"id": "1111111111111111", "texto": detalle},  # el diálogo abierto era otro anuncio: no cuenta
        {"id": "999", "texto": "Identificador de la biblioteca: 999\nAlcance\n5"}]})  # no es suyo
    assert resumen == "cifras de 1 anuncios"
    assert con.execute("SELECT alcance_ue FROM anuncios_meta WHERE biblioteca_id = '1288608246063936'"
                       ).fetchone()[0] == "23.550"
    assert con.execute("SELECT alcance_ue FROM anuncios_meta WHERE biblioteca_id = '1111111111111111'"
                       ).fetchone()[0] is None
    assert meta_extension.siguiente(con, lote)["empresa_id"] == _id(con, "Casas Mar")


def test_sin_anuncios_prueba_la_web_y_si_ni_el_testigo_sale_es_un_bloqueo(con, lote):
    casas = _id(con, "Casas Mar")
    habitalia = _id(con, "Habitalia Alicante")
    vacia = "Biblioteca de anuncios\nNo hay ningún anuncio que coincida con tus criterios de búsqueda"
    assert meta_extension.busqueda(con, casas, {"intento": 0, "texto": vacia})["siguiente"] == "otra"
    assert meta_extension.busqueda(con, casas, {"intento": 1, "texto": vacia})["siguiente"] is None
    assert con.execute("SELECT resultado FROM anuncios_meta_busquedas WHERE empresa_id = ?", (casas,)).fetchone()[0] \
        == "sin_anuncios"
    anotar(con, habitalia, "con_anuncios", 4)  # el testigo
    for _ in range(TESTIGO_CADA - 1):
        meta_extension._racha.append(casas)
    tarea = meta_extension.siguiente(con, lote)
    assert tarea["tipo"] == "testigo" and tarea["empresa_id"] == habitalia
    assert meta_extension.busqueda(con, habitalia, {"tipo": "testigo", "intento": 0, "texto": vacia})["siguiente"] \
        == "otra"
    r = meta_extension.busqueda(con, habitalia, {"tipo": "testigo", "intento": 1, "texto": vacia})
    assert "no enseña ni los anuncios de Habitalia Alicante" in r["bloqueo"]
    assert con.execute("SELECT COUNT(*) FROM anuncios_meta_busquedas WHERE empresa_id = ?", (casas,)).fetchone()[0] == 0
    assert con.execute("SELECT resultado FROM anuncios_meta_busquedas WHERE empresa_id = ?",
                       (habitalia,)).fetchone()[0] == "con_anuncios"  # el testigo no se toca
    assert meta_extension.siguiente(con, lote)["tipo"] == "empresa"  # la racha vuelve a empezar


def test_un_testigo_con_anuncios_deja_seguir(con, lote):
    habitalia = _id(con, "Habitalia Alicante")
    anotar(con, habitalia, "con_anuncios", 4)
    meta_extension._racha.extend([_id(con, "Casas Mar")] * TESTIGO_CADA)
    r = meta_extension.busqueda(con, habitalia, {"tipo": "testigo", "intento": 0,
                                                 "texto": _texto("resultados_habitalia.txt")})
    assert r["siguiente"] is None and "sigue saliendo con anuncios" in r["resumen"]
    assert not meta_extension._racha


def test_un_error_de_la_extension_se_reintenta_mas_tarde(con, lote):
    casas = _id(con, "Casas Mar")
    meta_extension.busqueda(con, casas, {"estado": "error", "motivo": "no se pudo leer a tiempo"})
    assert con.execute("SELECT resultado, detalle FROM anuncios_meta_busquedas WHERE empresa_id = ?",
                       (casas,)).fetchone()[:] == ("error", "no se pudo leer a tiempo")


def test_api_de_la_extension_de_meta(con, lote):
    cliente = TestClient(crear_app("tok"), base_url=BASE)
    cabecera = {"Authorization": f"Bearer {token()}"}
    assert cliente.get(f"/api/extension/meta/siguiente?lote={lote}").status_code == 401
    r = cliente.get(f"/api/extension/meta/siguiente?lote={lote}", headers=cabecera).json()
    assert r["quedan"] == 2 and r["tarea"]["nombre"] == "Habitalia Alicante"
    r = cliente.post("/api/extension/meta/busqueda", headers=cabecera, json={
        "empresa_id": r["tarea"]["empresa_id"], "tipo": "empresa", "intento": 0,
        "texto": _texto("resultados_habitalia.txt")}).json()
    assert r["ok"] and r["siguiente"] == "cifras" and "4 anuncios suyos" in r["resumen"]
    r = cliente.post("/api/extension/meta/cifras", headers=cabecera, json={"empresa_id": _id(con, "Habitalia Alicante"),
                                                                            "detalles": []}).json()
    assert r == {"ok": True, "resumen": "cifras de 0 anuncios"}
    assert cliente.post("/api/extension/meta/busqueda", headers=cabecera,
                        json={"empresa_id": 999, "intento": 0, "texto": ""}).status_code == 400
    assert cliente.post("/api/extension/estado", headers=cabecera,
                        json={"extension": "meta", "corriendo": True}).json() == {"ok": True}


def test_con_la_extension_trabajando_el_navegador_invisible_espera(con, lote, carpeta_datos, monkeypatch):
    from radar.db import conectar

    monkeypatch.setattr(automatico, "_motor", automatico.Motor())
    monkeypatch.setattr("radar.automatico.contacto", lambda: "pruebas@ejemplo.es")
    automatico.activar(con, lote, "inmobiliaria", 400_000, 200)
    m = automatico.motor()
    m._abrir = lambda: conectar(carpeta_datos / "radar.db")
    meta_extension.siguiente(con, lote)

    async def tanda(_con, _lote):
        raise AssertionError("no debería abrir el navegador invisible")

    def dormir(_segundos):
        m._cerrar.set()

    monkeypatch.setattr(m, "_meta_tanda", tanda)
    monkeypatch.setattr(m, "dormir", dormir)
    m._hilo_meta()
    assert m.meta.detalle == "lo busca la extensión de Meta en tu navegador"
