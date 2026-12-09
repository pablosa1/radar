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
    assert resumen == "3 cuentas en la búsqueda · 2 encajan con el nombre · se lee @solvia_alicante"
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
    assert r["ok"] and r["leer"][0]["usuario"] == "solvia_alicante" and r["encajan"] == 2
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


# --- Con SerpApi (ampliación 12) ------------------------------------------------------------------

def test_cuentas_de_los_resultados_del_buscador():
    from radar.instagram_busqueda import cuentas_de_resultados

    enlaces = [{"link": "https://www.instagram.com/sonrisa.molina/", "title": "Clínica Sonrisa (@sonrisa.molina) • Instagram"},
               {"link": "https://www.instagram.com/p/AbC123/", "title": "Una publicación"},
               {"link": "https://instagram.com/reel/XyZ/", "title": "Un reel"},
               {"link": "https://www.instagram.com/otra_cuenta/?hl=es", "title": "Sin arroba en el título"},
               {"link": "https://www.facebook.com/sonrisa", "title": "Facebook"}]
    assert cuentas_de_resultados(enlaces) == [{"usuario": "sonrisa.molina", "nombre": "Clínica Sonrisa"},
                                              {"usuario": "otra_cuenta", "nombre": None}]


def test_buscador_propone_la_cuenta_que_encaja_y_cuenta_el_credito(con, tmp_path):
    import respx

    from radar.fuentes.serpapi import SerpApi
    from radar.instagram_busqueda import buscar_con_buscador, candidata, por_buscar_con_buscador
    from test_buscar_web import preparar

    lote_id = preparar(con, tmp_path)
    pendientes = por_buscar_con_buscador(con, lote_id)
    sonrisa = next(e for e in pendientes if e["nombre"] == "Clínica Dental Sonrisa S.L.")
    assert sonrisa["consulta"] == "site:instagram.com clinica dental sonrisa Molina de Segura"
    serp = {"organic_results": [
        {"link": "https://www.instagram.com/dentalsonrisa_molina/", "title": "Dental Sonrisa (@dentalsonrisa_molina)"},
        {"link": "https://www.instagram.com/pisos.levante/", "title": "Pisos Levante (@pisos.levante)"}]}
    with respx.mock:
        busqueda = respx.get("https://serpapi.com/search").respond(200, json=serp)
        api = SerpApi("clave-de-prueba", esperar=lambda _s: None)
        r = buscar_con_buscador(con, lote_id, [sonrisa], api, max_creditos=5)
    assert busqueda.calls[0].request.url.params["q"] == sonrisa["consulta"]
    assert (r["consultas"], r["creditos"], r["con_propuesta"]) == (1, 1.0, 1)
    assert candidata(con, sonrisa["empresa_id"]) == "dentalsonrisa_molina"
    assert con.execute("SELECT SUM(cantidad) FROM creditos WHERE verificador = 'serpapi'").fetchone()[0] == 1
    # Ya buscada: ni el buscador ni la extensión la repiten.
    assert all(e["empresa_id"] != sonrisa["empresa_id"] for e in por_buscar_con_buscador(con, lote_id))
    assert all(e["empresa_id"] != sonrisa["empresa_id"] for e in por_buscar(con, lote_id))
    # Con el límite a 0 no se gasta nada.
    r = buscar_con_buscador(con, lote_id, pendientes, api, max_creditos=0)
    assert r["consultas"] == 0 and "límite" in r["parada"]


def test_tambien_las_webs_que_no_enlazan_instagram_al_final(con, tmp_path):
    from radar.senales.catalogo import Observacion
    from radar.senales.ejecucion import guardar_observacion

    lote_id = preparar_marca(con, tmp_path)
    m = empresa(con, "Solvia Murcia")["id"]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok' WHERE id = ?", (m,))
    nombres = lambda: [x["nombre"] for x in por_buscar(con, lote_id)]  # noqa: E731
    assert "Solvia Murcia" not in nombres()  # aún no se sabe qué redes enlaza su web
    with con:
        guardar_observacion(con, m, "REDES_ENLAZADAS", Observacion([], "ninguna red", None, "alta"), False)
    assert nombres() == ["Solvia Inmobiliaria", "Pisos Centro", "Solvia Murcia"]  # las de web, al final
    with con:
        guardar_observacion(con, m, "REDES_ENLAZADAS", Observacion(
            [{"red": "instagram", "usuario": "solvia_murcia"}], "instagram", None, "alta"), False)
    assert "Solvia Murcia" not in nombres()  # su web ya lo enlaza


# --- Sin la oficina, segunda búsqueda por la web y cuenta enlazada que no existe (2026-12-09) ---------------

def test_el_nombre_se_busca_sin_la_oficina():
    from radar.instagram_busqueda import nombre_principal

    assert nombre_principal("LÓPEZ de inmuebles - centro") == "LÓPEZ de inmuebles"
    assert nombre_principal("Solvia Inmobiliaria (Alicante)") == "Solvia Inmobiliaria"
    assert nombre_principal("Bar-Ejemplo") == "Bar-Ejemplo"  # un guion sin espacios es parte del nombre
    assert consulta("LÓPEZ de inmuebles - centro") == "lopez de inmuebles"
    # «centro» ya no hace falta para encajar.
    assert encaja("LÓPEZ de inmuebles - centro", "lopezinmuebles", "López Inmuebles") is not None


def test_segunda_busqueda_con_el_nombre_de_su_web():
    from radar.instagram_busqueda import encaja_con_la_web, siguiente_consulta

    assert siguiente_consulta("LÓPEZ de inmuebles", "pisos-ejemplo.com", []) == "lopez de inmuebles"
    assert siguiente_consulta("LÓPEZ de inmuebles", "pisos-ejemplo.com", [("lopez de inmuebles", 0)]) == "pisosejemplo"
    assert siguiente_consulta("LÓPEZ de inmuebles", "pisos-ejemplo.com", [("lopez de inmuebles", 1)]) is None
    assert siguiente_consulta("LÓPEZ de inmuebles", None, [("lopez de inmuebles", 0)]) is None  # sin web
    assert siguiente_consulta("LÓPEZ de inmuebles", "pisos-ejemplo.com",
                              [("lopez de inmuebles", 0), ("pisosejemplo", 0)]) is None  # como mucho dos
    assert encaja_con_la_web("pisos-ejemplo.com", "pisos_ejemplo", None) == 1
    assert encaja_con_la_web("pisos-ejemplo.com", "otra", "Pisos Ejemplo Alicante") == 1
    assert encaja_con_la_web("pisos-ejemplo.com", "pisos.alicante", "Pisos") is None


def test_cuenta_enlazada_que_no_existe_se_busca_por_el_nombre_y_se_lee_la_encontrada(con, tmp_path):
    from radar.senales.catalogo import Observacion
    from radar.senales.ejecucion import guardar_observacion

    lote_id = preparar_marca(con, tmp_path)
    m = empresa(con, "Solvia Murcia")["id"]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok' WHERE id = ?", (m,))
        guardar_observacion(con, m, "REDES_ENLAZADAS", Observacion(
            [{"red": "instagram", "usuario": "solvia_vieja"}], "instagram", None, "alta"), False)
    assert "Solvia Murcia" not in [x["nombre"] for x in por_buscar(con, lote_id)]  # su web enlaza una
    assert [x["usuario"] for x in cola(con, lote_id) if x["empresa_id"] == m] == ["solvia_vieja"]
    guardar(con, m, "solvia_vieja", {"estado": "no_existe"}, hoy=HOY)
    assert "Solvia Murcia" in [x["nombre"] for x in por_buscar(con, lote_id)]  # no existe: se busca
    guardar_busqueda(con, m, {"estado": "resultados", "consulta": "solvia murcia",
                              "cuentas": [{"usuario": "solvia_murcia", "nombre": "Solvia Murcia"}]})
    assert [x["usuario"] for x in cola(con, lote_id) if x["empresa_id"] == m] == ["solvia_murcia"]


def test_web_generica_no_encaja_y_la_oficina_suma_puntos():
    from radar.instagram_busqueda import encaja_con_la_web, marca_web

    assert marca_web("inmobiliaria.es") is None  # encajaría con cualquier inmobiliaria
    assert encaja_con_la_web("inmobiliaria.es", "inmobiliaria_lopez", None) is None
    assert encaja("Remax Costa - Elche", "remaxcostaelche", None) > encaja("Remax Costa - Elche", "remaxcosta_alicante", None)


# --- Barra de búsqueda: los 3 primeros resultados y el nombre de la web enseguida (2026-12-09) ----------------

def test_solo_deciden_los_tres_primeros_resultados(con, tmp_path):
    preparar_marca(con, tmp_path)
    s = empresa(con, "Solvia Inmobiliaria")["id"]
    cuentas = [{"usuario": "otra", "nombre": "Otra"}, {"usuario": "tercera", "nombre": "Tercera"},
               {"usuario": "cuarta", "nombre": None}, {"usuario": "solvia_inmo", "nombre": "Solvia Inmobiliaria"}]
    resumen, leer = guardar_busqueda(con, s, {"estado": "resultados", "consulta": "solvia inmobiliaria", "cuentas": cuentas})
    assert leer == [] and "3 cuentas" in resumen  # la que encaja salió la cuarta: no cuenta
    assert con.execute("SELECT COUNT(*) FROM instagram_candidatos").fetchone()[0] == 0


def test_la_tarea_lleva_el_nombre_de_la_web_para_buscarlo_enseguida(con, tmp_path):
    from radar.senales.catalogo import Observacion
    from radar.senales.ejecucion import guardar_observacion

    lote_id = preparar_marca(con, tmp_path)
    m = empresa(con, "Solvia Murcia")["id"]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok', dominio = 'pisos-ejemplo.com' WHERE id = ?", (m,))
        guardar_observacion(con, m, "REDES_ENLAZADAS", Observacion([], "ninguna red", None, "alta"), False)
    tarea = next(x for x in por_buscar(con, lote_id) if x["empresa_id"] == m)
    assert (tarea["consulta"], tarea["alternativa"]) == ("solvia murcia", "pisosejemplo")
    sin_web = next(x for x in por_buscar(con, lote_id) if x["nombre"] == "Pisos Centro")
    assert "alternativa" not in sin_web  # sin web no hay segunda
    # La primera no encajó: en la siguiente vuelta queda la del nombre de la web, ya sin otra detrás.
    guardar_busqueda(con, m, {"estado": "resultados", "consulta": "solvia murcia", "cuentas": []})
    tarea = next(x for x in por_buscar(con, lote_id) if x["empresa_id"] == m)
    assert tarea["consulta"] == "pisosejemplo" and "alternativa" not in tarea


def test_las_palabras_tienen_que_salir_juntas_y_gana_el_nombre_exacto():
    # Caso real: «murcia» en el usuario y «locales» en el nombre de la cuenta no es la empresa.
    assert encaja("Locales Murcia", "murcia_underground", "Locales de Ensayo Underground") is None
    assert encaja("Locales Murcia", "ushuaia_murcia", "USHUAIA ALQUILER LOCALES PRIVADOS") is None
    assert encaja("Locales Murcia", "localesmurcia", None) is not None
    assert encaja("Locales Murcia", "otra_cuenta", "Locales Murcia") is not None
    # Entre dos que encajan, la que es el nombre entero.
    assert encaja("Franco Inmobiliaria", "franco_inmobiliaria", None) >         encaja("Franco Inmobiliaria", "francoinmobiliariaortiz", "Franco Inmobiliaria Ortiz")
