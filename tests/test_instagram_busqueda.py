"""Búsqueda del Instagram de las empresas sin web por su nombre (radar/instagram_busqueda.py). Sin internet."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_buscar_web import empresa, preparar_marca

from radar.errores import ErrorRadar
from radar.instagram_busqueda import consulta, encaja, guardar_busqueda, por_buscar
from radar.instagram_extension import cola, guardar, tareas, token
from radar.instagram_metricas import medianas_lote, ultima_lectura
from radar.panel.app import crear_app
from radar.puntuacion import cargar_empresas

HOY = date(2026, 12, 6)
BASE = "http://127.0.0.1:8765"
CUENTAS = [{"usuario": "pisos.levante", "nombre": "Pisos Levante"},
           {"usuario": "solvia", "nombre": "Solvia"},
           {"usuario": "solvia_alicante", "nombre": "Solvia Inmobiliaria Alicante"},
           {"usuario": "inmobiliaria.centro", "nombre": "Inmobiliaria Centro"}]


def leida(usuario, biografia="Inmobiliaria", web=None, telefono=None):
    medios = [{"fecha": (HOY - timedelta(days=d)).isoformat(), "tipo": "imagen", "likes": 5, "comentarios": 1}
              for d in (3, 30)]
    return {"estado": "leida", "datos": {"usuario": usuario, "seguidores": 200, "publicaciones": 2,
                                         "biografia": biografia, "web": web, "telefono": telefono,
                                         "parcial": False, "medios": medios}}


def test_encaja_con_las_palabras_que_distinguen_el_nombre():
    assert encaja("Solvia Inmobiliaria", "solvia_alicante", "Solvia Inmobiliaria Alicante") == 2
    assert encaja("Solvia Inmobiliaria", "solvia", "Solvia") == 1
    assert encaja("Solvia Inmobiliaria", "inmobiliaria.centro", "Inmobiliaria Centro") is None  # solo lo genérico
    assert encaja("Solvia Inmobiliaria", "pisos.levante", "Pisos Levante") is None
    assert encaja("Inmobiliaria Sur Águilas", "inmosuraguilas", None) is None  # "sur" (3 letras) no vale dentro
    assert encaja("Inmobiliaria Sur Águilas", "inmo_sur_aguilas", None) == 2  # sur y aguilas
    assert encaja("Gestión Inmobiliaria", "gestion_inmobiliaria_mu", "") == 2  # todo genérico: hacen falta todas
    assert encaja("", "x", "x") is None
    assert consulta("Inmobiliaria Peña, S.L.") == "inmobiliaria pena"


def test_cola_de_busquedas_y_propuestas(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    assert [(x["nombre"], x["consulta"]) for x in por_buscar(con, lote_id)] == [
        ("Solvia Inmobiliaria", "solvia inmobiliaria"), ("Pisos Centro", "pisos centro")]
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    resumen, leer = guardar_busqueda(con, s, {"estado": "resultados", "consulta": "solvia inmobiliaria",
                                              "cuentas": CUENTAS})
    assert resumen == "4 cuentas en la búsqueda · 2 encajan con el nombre · se lee @solvia_alicante"
    assert leer == [{"tipo": "perfil", "empresa_id": s, "usuario": "solvia_alicante"}]
    guardadas = [tuple(f) for f in con.execute("SELECT usuario, resultado FROM instagram_candidatos ORDER BY id")]
    assert guardadas == [("solvia_alicante", "propuesta"), ("solvia", "propuesta")]  # de las demás, nada
    assert [x["nombre"] for x in por_buscar(con, lote_id)] == ["Pisos Centro"]  # ya buscada
    perfiles = [(x["tipo"], x.get("usuario") or x.get("consulta")) for x in tareas(con, lote_id)]
    assert perfiles == [("perfil", "solvia_alicante"), ("buscar", "pisos centro")]


def test_cuenta_propuesta_sin_su_telefono_no_cuenta_hasta_confirmarla(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    guardar_busqueda(con, s, {"estado": "resultados", "cuentas": CUENTAS})
    resumen = guardar(con, s, "solvia_alicante", leida("solvia_alicante", web="https://solvia-ejemplo.es/"), hoy=HOY)
    assert "confírmala en el panel" in resumen and "web por confirmar: solvia-ejemplo.es" in resumen
    assert "instagram" not in cargar_empresas(con, lote_id, [s])[0].redes  # no cuenta en las señales
    assert ultima_lectura(con, s)["usuario"] == "solvia_alicante" and medianas_lote(con, lote_id).cuentas == 0
    assert cola(con, lote_id) == []  # ya leída
    fila = con.execute("SELECT resultado, detalle FROM webs_buscadas WHERE metodo = 'instagram'").fetchone()
    assert fila["resultado"] == "por_confirmar" and "ya es la web de otra empresa (Solvia Murcia)" in fila["detalle"]

    c = TestClient(crear_app("t"), base_url=BASE)
    c.get("/?t=t")
    html = c.get(f"/lotes/{lote_id}/webs").text
    assert "@solvia_alicante" in html and "Es su Instagram" in html
    assert "sin confirmar" in c.get(f"/empresas/{s}?lote={lote_id}").text
    r = c.post(f"/lotes/{lote_id}/instagram/{s}", data={"usuario": "solvia_alicante", "accion": "confirmar"},
               headers={"origin": BASE})
    assert "@solvia_alicante es su Instagram" in r.text
    ig = cargar_empresas(con, lote_id, [s])[0].redes["instagram"]
    assert (ig.autor, ig.seguidores, ig.publicaciones_90d) == ("extension-instagram", 200, 2)
    estados = dict(con.execute("SELECT usuario, resultado FROM instagram_candidatos").fetchall())
    assert estados == {"solvia_alicante": "confirmada", "solvia": "descartada"}
    assert medianas_lote(con, lote_id).cuentas == 1


def test_se_confirma_sola_con_su_telefono_y_su_web_se_asigna(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    p = empresa(con, "Pisos Centro")["id"]
    guardar_busqueda(con, p, {"estado": "resultados", "cuentas": [{"usuario": "pisoscentro", "nombre": "Pisos Centro"}]})
    resumen = guardar(con, p, "pisoscentro", leida("pisoscentro", "Llámanos al 965 11 22 33",
                                                    "https://www.pisoscentro-ejemplo.es/"), hoy=HOY)
    assert "confirmada: su teléfono sale en el perfil" in resumen and "web asignada: pisoscentro-ejemplo.es" in resumen
    e = empresa(con, "Pisos Centro")
    assert (e["dominio"], e["web_encontrada"], e["estado_perfil"]) == ("pisoscentro-ejemplo.es", "instagram", None)
    assert cargar_empresas(con, lote_id, [p])[0].redes["instagram"].seguidores == 200
    # El teléfono de contacto también vale, y no se guarda.
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    guardar_busqueda(con, s, {"estado": "resultados", "cuentas": CUENTAS})
    assert "confirmada" in guardar(con, s, "solvia_alicante", leida("solvia_alicante", telefono="+34 679 48 50 72"),
                                   hoy=HOY)
    assert "679" not in con.execute("SELECT datos_json FROM instagram_lecturas WHERE empresa_id = ?", (s,)).fetchone()[0]


def test_descartar_borra_lo_leido_y_la_cuenta_que_no_existe_se_descarta(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    guardar_busqueda(con, s, {"estado": "resultados", "cuentas": CUENTAS})
    guardar(con, s, "solvia_alicante", leida("solvia_alicante", web="https://solvia-ejemplo.es/"), hoy=HOY)
    c = TestClient(crear_app("t"), base_url=BASE)
    c.get("/?t=t")
    r = c.post(f"/lotes/{lote_id}/instagram/{s}", data={"usuario": "solvia_alicante", "accion": "descartar"},
               headers={"origin": BASE})
    assert "no es su Instagram" in r.text and ultima_lectura(con, s) is None
    assert con.execute("SELECT resultado FROM webs_buscadas WHERE metodo = 'instagram'").fetchone()[0] == "rechazada"
    assert [x["usuario"] for x in cola(con, lote_id)] == ["solvia"]  # la siguiente propuesta
    assert guardar(con, s, "solvia", {"estado": "no_existe"}) == "la cuenta propuesta no existe: descartada"
    assert cola(con, lote_id) == [] and por_buscar(con, lote_id)[0]["nombre"] == "Pisos Centro"


@pytest.mark.parametrize("cuerpo, error", [
    ({"estado": "otro", "cuentas": []}, "Estado no válido"),
    ({"estado": "resultados", "cuentas": "x"}, "cuentas"),
    ({"estado": "resultados", "cuentas": [{"usuario": "no vale!"}]}, "cuenta"),
    ({"estado": "resultados", "cuentas": [{"usuario": "x"}] * 201}, "cuentas"),
])
def test_busqueda_rechaza_lo_que_no_cuadra(con, tmp_path, cuerpo, error):
    preparar_marca(con, tmp_path)
    with pytest.raises(ErrorRadar, match=error):
        guardar_busqueda(con, empresa(con, "Pisos Centro")["id"], cuerpo)
    assert con.execute("SELECT count(*) FROM instagram_busquedas").fetchone()[0] == 0


def test_api_de_la_busqueda(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    externo = TestClient(crear_app("otro"), base_url=BASE)
    cabecera = {"Authorization": f"Bearer {token()}"}
    tareas_api = externo.get(f"/api/extension/cola?lote={lote_id}", headers=cabecera).json()["perfiles"]
    assert [t["tipo"] for t in tareas_api] == ["buscar", "buscar"]
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    assert externo.post("/api/extension/instagram/busqueda", json={"empresa_id": s, "estado": "resultados",
                                                                   "cuentas": CUENTAS}).status_code == 401
    r = externo.post("/api/extension/instagram/busqueda", headers=cabecera,
                     json={"empresa_id": s, "consulta": "solvia inmobiliaria", "estado": "resultados",
                           "cuentas": CUENTAS}).json()
    assert r["ok"] and r["leer"][0]["usuario"] == "solvia_alicante"
    malo = externo.post("/api/extension/instagram/busqueda", headers=cabecera,
                        json={"empresa_id": s, "estado": "resultados", "cuentas": [{"usuario": "no vale!"}]})
    assert malo.status_code == 400


def test_tambien_las_webs_con_antibots_y_se_confirma_si_enlaza_su_web(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    m = empresa(con, "Solvia Murcia")["id"]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok' WHERE id = ?", (m,))
    assert "Solvia Murcia" not in [x["nombre"] for x in por_buscar(con, lote_id)]  # su web se lee: ya sale de ahí
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'bloqueada_antibots' WHERE id = ?", (m,))
    assert [x["nombre"] for x in por_buscar(con, lote_id)] == ["Solvia Murcia", "Solvia Inmobiliaria", "Pisos Centro"]
    guardar_busqueda(con, m, {"estado": "resultados", "cuentas": [
        {"usuario": "solvia_murcia", "nombre": "Solvia Murcia"}, {"usuario": "solvia", "nombre": "Solvia"}]})
    resumen = guardar(con, m, "solvia_murcia", leida("solvia_murcia", web="https://www.solvia-ejemplo.es/murcia"),
                      hoy=HOY)
    assert "confirmada: enlaza su web solvia-ejemplo.es" in resumen and "web" not in resumen.split("confirmada")[0]
    assert empresa(con, "Solvia Murcia")["dominio"] == "solvia-ejemplo.es"  # su web no cambia
    assert cargar_empresas(con, lote_id, [m])[0].redes["instagram"].seguidores == 200
    # Una cuenta que enlaza otra web no se confirma sola.
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    guardar_busqueda(con, s, {"estado": "resultados", "cuentas": CUENTAS})
    assert "confírmala en el panel" in guardar(con, s, "solvia_alicante",
                                               leida("solvia_alicante", web="https://otra-ejemplo.es/"), hoy=HOY)
