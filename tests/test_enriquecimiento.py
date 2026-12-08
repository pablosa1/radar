"""Enriquecimiento desde el panel (src/radar/enriquecimiento.py): el pipeline entero, fase a fase, y lo que cambia.
Lo que gasta créditos solo entra con tope (aquí con fases de mentira: ninguna API de verdad).

Sin internet: la web de la empresa es inventada (respx) y el cliente de descarga no espera entre peticiones.
"""

import time

import pytest
import respx
from fastapi.testclient import TestClient

from radar import enriquecimiento
from radar.enriquecimiento import Trabajo, comparar, empezar, instantanea
from radar.errores import ErrorRadar
from radar.importar import importar_csv
from radar.panel.app import crear_app

from test_decisores import D, simular_web
from test_perfil import nuevo_cliente


@pytest.fixture(autouse=True)
def sin_trabajos(monkeypatch):
    """Cada prueba empieza sin trabajos y con un cliente de descarga sin esperas."""
    monkeypatch.setattr(enriquecimiento, "_trabajos", {})
    monkeypatch.setattr(enriquecimiento, "_cliente_descarga", lambda: nuevo_cliente())
    monkeypatch.setenv("RADAR_CONTACTO", "pruebas@ejemplo.es")


@pytest.fixture
def lote(con, tmp_path):
    csv = tmp_path / "e.csv"
    csv.write_text(f"web;nombre\n{D};Bar Ejemplo\n;Bar sin web\n", encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    return con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]


def _id(con, dominio):
    return con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]


def test_paso_a_paso_con_lo_que_cambia_en_cada_uno(con, lote):
    with respx.mock(assert_all_called=False) as m:
        simular_web(m)
        trabajo = empezar(lote, ejecutar_en_hilo=False)
    assert trabajo.estado == "terminado" and trabajo.fin
    assert [(p.id, p.estado) for p in trabajo.pasos] == [
        ("buscar_web", "hecho"), ("perfil", "hecho"), ("senales", "hecho"), ("decisores", "hecho"), ("direcciones", "hecho"),
        ("puntuar", "hecho"), ("exportar", "hecho")]
    empresa = _id(con, D)
    por_paso = {}
    for c in trabajo.cambios:
        if c["empresa"] != empresa:  # la que no tiene web: su señal de "sin web" (y lo que cambie con ella)
            assert c["campo"] in {"senales", "grupo", "tipo", "contacto"}
            continue
        por_paso.setdefault(c["paso"], {})[c["campo"]] = c
    assert por_paso["perfil"]["web"]["antes"] == "pendiente" and por_paso["perfil"]["web"]["despues"] == "ok"
    assert por_paso["senales"]["senales"]["antes"] == [] and por_paso["senales"]["senales"]["despues"]
    assert por_paso["decisores"]["persona"]["despues"] and "@bar-ejemplo.es" in por_paso["decisores"]["email"]["despues"]
    assert por_paso["direcciones"]["direccion"]["despues"].startswith("Calle Mayor 1")
    # El grupo, el tipo y el contacto se calculan al momento: están desde el principio y cambian con cada dato.
    assert trabajo.filas[empresa]["grupo"] in ("A", "B", "C") and trabajo.filas[empresa]["tipo"] == "hostelería"
    assert por_paso["decisores"]["contacto"]["antes"] == "sin email"
    assert "puntuar" not in por_paso  # el paso de puntuar ya no cambia nada que la tabla no enseñara
    # Cada paso cuenta lo suyo y deja un resumen.
    perfil = trabajo.pasos[1]
    assert perfil.cambios >= 1 and perfil.empresas == 1 and "peticiones" in perfil.resumen
    assert trabajo.pasos[5].resumen  # "A 1", "descartada 2"...
    # Lo mismo que queda en la base de datos.
    assert trabajo.filas[empresa] == instantanea(con, lote)[empresa]
    assert con.execute("SELECT COUNT(*) FROM puntuaciones WHERE lote_id = ?", (lote,)).fetchone()[0] == 2
    assert any(a["texto"].startswith(f"{D}:") for a in trabajo.avisos)  # avisos empresa a empresa


def test_sin_contacto_solo_los_pasos_sin_internet(con, lote, monkeypatch):
    monkeypatch.delenv("RADAR_CONTACTO")
    with pytest.raises(ErrorRadar, match="RADAR_CONTACTO"):
        empezar(lote)
    with respx.mock(assert_all_mocked=True):  # cualquier petición haría fallar la prueba
        trabajo = empezar(lote, con_red=False, ejecutar_en_hilo=False)
    assert [p.id for p in trabajo.pasos] == ["senales", "direcciones", "puntuar", "exportar"]
    assert trabajo.estado == "terminado"
    con_web = _id(con, D)  # sin perfil, la que tiene web no tiene señales ni dirección: no cambia nada
    assert [c for c in trabajo.cambios if c["empresa"] == con_web] == []


def test_un_enriquecimiento_a_la_vez(lote):
    enriquecimiento._trabajos[99] = Trabajo(99, [])
    with pytest.raises(ErrorRadar, match="Ya hay un enriquecimiento en marcha"):
        empezar(lote, con_red=False, ejecutar_en_hilo=False)
    enriquecimiento._trabajos[99].estado = "terminado"
    assert empezar(lote, con_red=False, ejecutar_en_hilo=False).estado == "terminado"


def test_un_error_para_los_pasos_siguientes(con, lote, monkeypatch):
    def falla(*_):
        raise ErrorRadar("algo salió mal")

    monkeypatch.setitem(enriquecimiento.FASES, "direcciones", falla)
    trabajo = empezar(lote, con_red=False, ejecutar_en_hilo=False)
    assert trabajo.estado == "error" and "algo salió mal" in trabajo.error
    assert [p.estado for p in trabajo.pasos] == ["hecho", "error", "saltado", "saltado"]
    assert con.execute("SELECT COUNT(*) FROM puntuaciones").fetchone()[0] == 0


def test_parar_salta_los_pasos_que_faltan(lote):
    trabajo = Trabajo(lote, [enriquecimiento.EstadoPaso(p.id, p.nombre, p.descripcion, p.red)
                             for p in enriquecimiento.pasos_posibles(False)])
    trabajo.parar.set()
    enriquecimiento.ejecutar(trabajo)
    assert trabajo.estado == "parado" and {p.estado for p in trabajo.pasos} == {"saltado"}


def test_estado_desde_lo_ya_leido():
    trabajo = Trabajo(1, [])
    trabajo.anotar([{"paso": "x", "empresa": 1, "campo": "web", "antes": "", "despues": "ok"}],
                   {1: {"id": 1, "web": "ok"}})
    trabajo.avisar("x", "uno")
    trabajo.avisar("x", "dos")
    e = trabajo.estado_desde(avisos=1, cambios=0)
    assert [a["texto"] for a in e["avisos"]] == ["dos"] and e["n_avisos"] == 2
    assert e["n_cambios"] == 1 and e["cambios"][0]["despues"] == "ok"
    assert trabajo.estado_desde(avisos=2, cambios=1)["cambios"] == []
    # Muchos avisos: se descartan los antiguos sin perder la cuenta.
    for i in range(enriquecimiento.MAX_AVISOS):
        trabajo.avisar("x", str(i))
    e = trabajo.estado_desde(avisos=0)
    assert e["n_avisos"] == enriquecimiento.MAX_AVISOS + 2 and len(e["avisos"]) < enriquecimiento.MAX_AVISOS


def test_comparar():
    antes = {1: {"web": "pendiente", "senales": [], "persona": "", "email": "", "direccion": "", "grupo": ""}}
    despues = {1: {**antes[1], "web": "ok", "senales": ["Web sin vídeo"]}}
    assert [(c["campo"], c["antes"], c["despues"]) for c in comparar(antes, despues, "p")] == [
        ("web", "pendiente", "ok"), ("senales", [], ["Web sin vídeo"])]
    assert comparar(antes, antes, "p") == []


# --- Panel -------------------------------------------------------------------------------------------

TOKEN = "token-de-prueba"


@pytest.fixture
def panel(lote):
    c = TestClient(crear_app(TOKEN), base_url="http://127.0.0.1:8765")
    c.get(f"/?t={TOKEN}")
    return c


def _esperar(lote_id):
    for _ in range(200):
        t = enriquecimiento.trabajo_de(lote_id)
        if t is not None and t.estado != "en_curso":
            return t
        time.sleep(0.02)
    raise AssertionError("el enriquecimiento no terminó")


def test_pagina_y_boton_del_panel(panel, lote):
    html = panel.get(f"/lotes/{lote}/enriquecer").text
    assert "Empezar enriquecimiento" in html and "Perfil de la web" in html and "Puntuación" in html
    assert "Bar Ejemplo" in html and "pendiente" in html and "/static/enriquecer.js" in html
    assert "Buscador (SerpApi)" in html and "Exportar" in html and 'name="tope_verificar"' in html
    assert f'href="/lotes/{lote}/enriquecer"' in panel.get(f"/lotes/{lote}").text
    assert panel.get(f"/lotes/{lote}/enriquecer/estado").json() == {"estado": "ninguno"}

    origen = {"origin": "http://127.0.0.1:8765"}
    r = panel.post(f"/lotes/{lote}/enriquecer", data={"limite": "0"}, headers=origen, follow_redirects=False)
    assert "aviso=" in r.headers["location"] and enriquecimiento.trabajo_de(lote) is None
    r = panel.post(f"/lotes/{lote}/enriquecer", data={"red": "0"}, headers=origen, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/lotes/{lote}/enriquecer"
    _esperar(lote)
    estado = panel.get(f"/lotes/{lote}/enriquecer/estado").json()
    assert estado["estado"] == "terminado" and [p["id"] for p in estado["pasos"]] == ["senales", "direcciones",
                                                                                     "puntuar", "exportar"]
    assert estado["n_cambios"] == len(estado["cambios"]) >= 1  # al menos la señal "sin web" de la que no tiene
    assert 'class="grupo grupo-C"' in panel.get(f"/lotes/{lote}/enriquecer").text  # el grupo, desde el principio
    siguiente = panel.get(f"/lotes/{lote}/enriquecer/estado?cambios={estado['n_cambios']}").json()
    assert siguiente["cambios"] == []
    # Parar sin nada en marcha avisa.
    r = panel.post(f"/lotes/{lote}/enriquecer/parar", headers=origen, follow_redirects=False)
    assert r.status_code == 303 and "aviso=" in r.headers["location"]


def test_desde_otra_web_no_se_lanza(panel, lote):
    r = panel.post(f"/lotes/{lote}/enriquecer", data={"red": "0"}, headers={"origin": "http://evil.test"},
                   follow_redirects=False)
    assert r.status_code == 403 and enriquecimiento.trabajo_de(lote) is None


def test_lote_que_no_existe(panel):
    assert panel.get("/lotes/999/enriquecer").status_code == 404


# --- Todo el pipeline: BORME y lo que gasta créditos ----------------------------------------------------

def test_pasos_segun_topes_y_borme():
    ids = lambda pasos: [p.id for p in pasos]  # noqa: E731
    assert ids(enriquecimiento.pasos_posibles(True)) == ["buscar_web", "perfil", "senales", "decisores", "direcciones",
                                                         "puntuar", "exportar"]
    assert ids(enriquecimiento.pasos_posibles(True, {"serpapi": 3, "librebor": 0, "hunter": 2, "verificar": 10},
                                              borme=True)) == [
        "buscar_web", "buscador", "perfil", "senales", "decisores", "direcciones", "borme", "hunter", "verificar",
        "puntuar", "exportar"]
    assert ids(enriquecimiento.pasos_posibles(False, {"hunter": 2}, borme=True)) == ["senales", "direcciones",
                                                                                     "puntuar", "exportar"]


def test_de_pago_con_su_tope_y_en_orden(con, lote, monkeypatch):
    llamadas = []

    def fase(nombre):
        def correr(_con, trabajo, _avisar):
            llamadas.append((nombre, dict(trabajo.topes), trabajo.verificador))
            return f"{nombre} hecho"
        return correr

    for nombre in enriquecimiento.FASES:
        monkeypatch.setitem(enriquecimiento.FASES, nombre, fase(nombre))
    monkeypatch.setattr(enriquecimiento, "_comprobar_servicios", lambda *_: None)
    trabajo = empezar(lote, topes={"librebor": 4, "verificar": 25.5, "hunter": 0}, verificador="zerobounce",
                      borme=True, ejecutar_en_hilo=False)
    assert trabajo.estado == "terminado"
    assert [n for n, _t, _v in llamadas] == ["buscar_web", "perfil", "senales", "decisores", "direcciones", "borme",
                                             "librebor", "verificar", "puntuar", "exportar"]
    assert llamadas[0][1] == {"librebor": 4.0, "verificar": 25.5} and llamadas[0][2] == "zerobounce"


def test_de_pago_sin_su_clave_o_sin_internet_no_empieza(lote, monkeypatch):
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    with pytest.raises(ErrorRadar, match="SERPAPI_API_KEY"):
        empezar(lote, topes={"serpapi": 5}, ejecutar_en_hilo=False)
    with pytest.raises(ErrorRadar, match="usan internet"):
        empezar(lote, con_red=False, topes={"hunter": 5}, ejecutar_en_hilo=False)
    assert enriquecimiento.trabajo_de(lote) is None


def test_parada_como_en_la_linea_de_comandos():
    from types import SimpleNamespace as R

    assert enriquecimiento._parada(R(parada=None, errores=0, sin_hacer=0), "Hunter") == ""
    tope = enriquecimiento._parada(R(parada="se alcanzó el límite de 5 créditos", errores=0, sin_hacer=3), "Hunter")
    assert "quedan 3" in tope  # llegar al tope no para el trabajo
    with pytest.raises(ErrorRadar, match="Hunter paró: sin créditos"):
        enriquecimiento._parada(R(parada="sin créditos", errores=0, sin_hacer=7), "Hunter")


def test_panel_pide_confirmar_los_creditos(panel, lote):
    origen = {"origin": "http://127.0.0.1:8765"}
    r = panel.post(f"/lotes/{lote}/enriquecer", data={"red": "0", "tope_hunter": "5"}, headers=origen,
                   follow_redirects=False)
    assert "aviso=" in r.headers["location"] and "casilla" in panel.get(r.headers["location"]).text
    r = panel.post(f"/lotes/{lote}/enriquecer", data={"red": "0", "tope_hunter": "-1", "gastar": "1"},
                   headers=origen, follow_redirects=False)
    assert "aviso=" in r.headers["location"]
    r = panel.post(f"/lotes/{lote}/enriquecer", data={"red": "0", "tope_hunter": "5", "gastar": "1"},
                   headers=origen, follow_redirects=False)
    assert "usan internet" in panel.get(r.headers["location"]).text
    assert enriquecimiento.trabajo_de(lote) is None  # nada se ha lanzado
