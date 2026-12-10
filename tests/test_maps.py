"""Google Maps con la extensión de Maps (radar/maps.py): base de negocios, búsquedas por zonas y completar lotes.
Sin internet: lo que mandaría la extensión se escribe a mano. Negocios inventados."""

import json

import pytest
from fastapi.testclient import TestClient

from radar import direcciones
from radar.errores import ErrorRadar
from radar.importar import importar_csv
from radar.instagram_extension import token
from radar.maps import (coordenadas_de_url, crear_busquedas, crear_lote, es_ficha, guardar_busqueda, guardar_ficha,
                        id_de_url, negocio_valido, negocios_nuevos, puntos, resumen, tareas, url_de_empresa)
from radar.panel.app import crear_app
from radar.puntuacion import cargar_empresas, puntuar_empresa
from radar.config import cargar_ficha

BASE = "http://127.0.0.1:8765"
FICHA_A = "https://www.google.com/maps/place/Pisos+Sol/data=!4m7!3m6!1s0xd63aaaa:0x1111aaaa!8m2!3d37.98!4d-1.13?authuser=0&hl=es"
FICHA_B = "https://www.google.com/maps/place/Locales+Luna/data=!4m7!3m6!1s0xd63bbbb:0x2222bbbb!8m2!3d38.0!4d-1.12"
FICHA_C = "https://www.google.com/maps/place/Casas+Mar/data=!4m7!3m6!1s0xd63cccc:0x3333cccc!8m2!3d37.99!4d-1.14"
CSV_MAPS = ('"Business","Category","Phone","Website","Email","Address","Google Maps URL"\n'
            f'"Pisos Sol","Agencia inmobiliaria","","","","","{FICHA_A}"\n'
            f'"Locales Luna","Inmobiliaria","968 00 00 02","","","","{FICHA_B}"\n'
            '"Casas Mar","","","casas-mar-ejemplo.es","","",""\n')


def negocio(url=FICHA_A, nombre="Pisos Sol", **campos):
    return {"nombre": nombre, "url": url, **campos}


def importar(con, tmp_path, nombre="maps"):
    ruta = tmp_path / f"{nombre}.csv"
    ruta.write_text(CSV_MAPS, encoding="utf-8")
    importar_csv(con, ruta, "mafix", nombre)
    return con.execute("SELECT id FROM lotes WHERE nombre = ?", (nombre,)).fetchone()[0]


def empresa(con, nombre):
    return con.execute("SELECT * FROM empresas WHERE nombre = ?", (nombre,)).fetchone()


# --- Enlaces y lo que manda la extensión ---------------------------------------------------------------

def test_enlaces_de_las_fichas():
    assert id_de_url(FICHA_A) == "0xd63aaaa:0x1111aaaa"
    assert coordenadas_de_url(FICHA_A) == (37.98, -1.13)
    assert es_ficha(FICHA_A) and es_ficha(FICHA_A.replace("google.com", "google.es"))
    assert not es_ficha("https://www.google.com/maps/search/inmobiliaria/@37.9,-1.1,15z")
    assert not es_ficha("https://maps.ejemplo.com/maps/place/x/data=!1s0x1:0x2")
    assert not es_ficha("http://www.google.com/maps/place/x/data=!1s0x1:0x2")
    assert url_de_empresa(json.dumps({"Google Maps URL": FICHA_A})) == FICHA_A.split("?")[0]
    assert url_de_empresa(json.dumps({"Otra": "x"})) is None and url_de_empresa(None) is None


def test_del_negocio_solo_se_guarda_lo_publico_y_comprobado():
    n = negocio_valido(negocio(web="https://www.google.com/url?q=https://pisos-sol.es/&sa=U", telefono="968 00 00 01",
                               direccion="  C. Ejemplo,   1, 30001 Murcia ", tipo="Agencia inmobiliaria",
                               valoracion="4,7", resenas=12, horario="Abierto"))
    assert n == {"id_maps": "0xd63aaaa:0x1111aaaa", "nombre": "Pisos Sol", "url": FICHA_A.split("?")[0],
                 "web": "https://pisos-sol.es/", "telefono": "968 00 00 01", "direccion": "C. Ejemplo, 1, 30001 Murcia",
                 "tipo": "Agencia inmobiliaria", "estado": "abierto", "lat": 37.98, "lon": -1.13}
    assert negocio_valido(negocio(telefono="llamar", web="javascript:alert(1)"))["telefono"] is None
    assert negocio_valido(negocio(web="ftp://x"))["web"] is None
    with pytest.raises(ErrorRadar, match="ficha"):
        negocio_valido(negocio(url="https://ejemplo.com/maps/place/x/data=!1s0x1:0x2"))
    with pytest.raises(ErrorRadar, match="estado"):
        negocio_valido(negocio(estado="quizá"))
    with pytest.raises(ErrorRadar, match="nombre"):
        negocio_valido(negocio(nombre="  "))


# --- Búsquedas por zonas ------------------------------------------------------------------------------

def test_rejilla_de_puntos_del_centro_hacia_fuera():
    lista = puntos(38.0, -1.13, 6, 2)
    assert len(lista) == 29 and lista[0] == ("centro", 38.0, -1.13)
    assert {"2 km al norte", "2 km al este", "6 km al sur"} <= {nombre for nombre, _la, _lo in lista}
    assert len(puntos(38.0, -1.13, 1, 2)) == 1  # separación mayor que el radio: solo el centro


def test_crear_busquedas_sin_repetir(con):
    nuevas, ya, ciudad = crear_busquedas(con, ["Inmobiliaria", "inmobiliaria", "clínica dental"], "murcia", None, 2, 2)
    assert (nuevas, ya, ciudad) == (10, 0, "Murcia")
    assert crear_busquedas(con, ["inmobiliaria"], "Murcia", None, 2, 2)[:2] == (0, 5)
    primera = tareas(con, None)[0]
    assert primera["tipo"] == "buscar" and primera["zona"] == "Murcia, centro"
    assert primera["url"].startswith("https://www.google.com/maps/search/inmobiliaria/@")
    with pytest.raises(ErrorRadar, match="No encuentro"):
        crear_busquedas(con, ["inmobiliaria"], "Ciudad Inventada", None, 2, 2)
    with pytest.raises(ErrorRadar, match="puntos"):
        crear_busquedas(con, ["inmobiliaria"], "Murcia", None, 40, 0.5)
    with pytest.raises(ErrorRadar, match="tipo de negocio"):
        crear_busquedas(con, [" ", ""], "Murcia", None, 2, 2)
    with pytest.raises(ErrorRadar, match="separación"):
        crear_busquedas(con, ["inmobiliaria"], "Murcia", None, 2, float("nan"))


def test_la_base_no_repite_negocios_y_la_ficha_manda_sobre_la_lista(con):
    crear_busquedas(con, ["inmobiliaria"], "Murcia", None, 2, 2)
    b1, b2 = [t["busqueda_id"] for t in tareas(con, None)[:2]]
    lista = [negocio(direccion="Av. Ejemplo, 17", telefono="968 00 00 01"),
             negocio(FICHA_B, "Locales Luna", estado="cerrado_definitivo"), {"nombre": "Mal", "url": FICHA_C}]
    assert guardar_busqueda(con, b1, {"estado": "resultados", "negocios": lista, "completa": True}) == \
        "3 negocios · 3 nuevos en la base · 1 cerrados definitivamente"
    assert guardar_busqueda(con, b2, {"estado": "resultados", "negocios": lista[:2], "completa": False}) == \
        "2 negocios · 0 nuevos en la base · 1 cerrados definitivamente"
    b = con.execute("SELECT * FROM maps_busquedas WHERE id = ?", (b2,)).fetchone()
    assert (b["estado"], b["encontrados"], b["nuevos"], b["detalle"]) == ("hecha", 2, 0, "la lista no llegó al final")
    assert con.execute("SELECT COUNT(*) FROM maps_negocios").fetchone()[0] == 3
    assert [t["busqueda_id"] for t in tareas(con, None)][:1] != [b1]  # las hechas ya no están en la cola
    # Una búsqueda que falla queda anotada y fuera de la cola.
    b3 = tareas(con, None)[0]["busqueda_id"]
    assert guardar_busqueda(con, b3, {"estado": "error", "motivo": "no salió la lista"}) == "error"
    with pytest.raises(ErrorRadar, match="negocios"):
        guardar_busqueda(con, b1, {"estado": "resultados", "negocios": "x"})
    with pytest.raises(ErrorRadar, match="ficha"):  # uno malo: no se guarda nada de esa lista
        guardar_busqueda(con, b1, {"estado": "resultados", "negocios": [negocio(url="https://x.es/")]})


# --- Completar un lote que viene de Google Maps -----------------------------------------------------------

def test_completar_un_lote_con_su_ficha(con, tmp_path):
    lote_id = importar(con, tmp_path)
    sol, luna = empresa(con, "Pisos Sol")["id"], empresa(con, "Locales Luna")["id"]
    cola = tareas(con, lote_id)
    assert [(t["tipo"], t["empresa_id"]) for t in cola] == [("ficha", sol), ("ficha", luna)]  # Casas Mar: sin enlace
    assert cola[0]["url"] == FICHA_A.split("?")[0]

    resumen_sol = guardar_ficha(con, sol, {"estado": "ficha", "negocio": negocio(
        web="https://www.pisos-sol-ejemplo.es/", telefono="968 00 00 01",
        direccion="Av. de la Constitución, 7, 30001 Murcia", tipo="Agencia inmobiliaria")})
    assert resumen_sol.startswith("abierto · teléfono, dirección, web pisos-sol-ejemplo.es")
    e = empresa(con, "Pisos Sol")
    assert (e["dominio"], e["web_encontrada"], e["telefono"]) == ("pisos-sol-ejemplo.es", "maps", "968 00 00 01")
    d = con.execute("SELECT * FROM direcciones WHERE empresa_id = ?", (sol,)).fetchone()
    assert (d["metodo"], d["codigo_postal"], d["municipio"], d["precision"], d["lat"]) == \
        ("maps", "30001", "Murcia", "exacta", 37.98)
    # Si su web luego no publica dirección, la de Maps se queda.
    direcciones.guardar(con, sol, None)
    assert con.execute("SELECT COUNT(*) FROM direcciones WHERE empresa_id = ?", (sol,)).fetchone()[0] == 1

    assert "CERRADO DEFINITIVAMENTE" in guardar_ficha(con, luna, {"estado": "ficha", "negocio": negocio(
        FICHA_B, "Locales Luna", estado="cerrado_definitivo", telefono="968 99 99 99")})
    assert empresa(con, "Locales Luna")["telefono"] == "968 00 00 02"  # lo que ya tenía no se pisa
    puntuadas = {e.id: puntuar_empresa(e, cargar_ficha("mafix")) for e in cargar_empresas(con, lote_id)}
    assert puntuadas[luna].grupo == "descartada" and "cerrado definitivamente en Google Maps" in puntuadas[luna].motivo
    assert puntuadas[sol].grupo != "descartada"
    assert tareas(con, lote_id) == []  # leídas: hasta dentro de 90 días no se vuelven a abrir


def test_solo_su_propia_ficha_la_descarta(con, tmp_path):
    """Un negocio cerrado que solo comparte teléfono o web (otra oficina, el local viejo) no la descarta."""
    lote_id = importar(con, tmp_path)
    luna = empresa(con, "Locales Luna")["id"]
    crear_busquedas(con, ["inmobiliaria"], "Murcia", None, 2, 2)  # 5 puntos: dos búsquedas
    viejo = "https://www.google.com/maps/place/Luna+Viejo/data=!4m7!3m6!1s0xd63dddd:0x4444dddd"
    guardar_busqueda(con, tareas(con, None)[-1]["busqueda_id"], {"estado": "resultados", "completa": True, "negocios": [
        negocio(viejo, "Locales Luna (antiguo)", telefono="968 00 00 02", estado="cerrado_definitivo")]})
    assert con.execute("SELECT empresa_id FROM maps_negocios").fetchone()[0] == luna  # enlazado por el teléfono
    puntuada = {e.id: puntuar_empresa(e, cargar_ficha("mafix")) for e in cargar_empresas(con, lote_id)}[luna]
    assert puntuada.grupo != "descartada"
    # La de su CSV, aunque llegue por una búsqueda, sí la descarta.
    guardar_busqueda(con, tareas(con, None)[-1]["busqueda_id"], {"estado": "resultados", "completa": True,
                                                                  "negocios": [negocio(FICHA_B, "Locales Luna",
                                                                                       estado="cerrado_definitivo")]})
    puntuada = {e.id: puntuar_empresa(e, cargar_ficha("mafix")) for e in cargar_empresas(con, lote_id)}[luna]
    assert puntuada.grupo == "descartada"


def test_ficha_leida_con_otro_identificador(con, tmp_path):
    """Maps abre la ficha con otro identificador (negocio movido o fusionado): cuenta como leída igual."""
    lote_id = importar(con, tmp_path)
    sol = empresa(con, "Pisos Sol")["id"]
    otra = "https://www.google.com/maps/place/Pisos+Sol/data=!4m7!3m6!1s0xd63ffff:0x6666ffff"
    guardar_ficha(con, sol, {"estado": "ficha", "negocio": negocio(otra)})
    assert sol not in [t["empresa_id"] for t in tareas(con, lote_id)]


def test_ficha_que_ya_no_existe(con, tmp_path):
    lote_id = importar(con, tmp_path)
    sol = empresa(con, "Pisos Sol")["id"]
    assert guardar_ficha(con, sol, {"estado": "no_existe"}) == "su ficha ya no existe en Google Maps"
    assert [t["empresa_id"] for t in tareas(con, lote_id)] == [empresa(con, "Locales Luna")["id"]]
    with pytest.raises(ErrorRadar, match="estado"):
        guardar_ficha(con, sol, {"estado": "otro"})
    with pytest.raises(ErrorRadar, match="No existe"):
        guardar_ficha(con, 9999, {"estado": "no_existe"})


def test_web_de_maps_que_es_una_red_no_cuenta(con, tmp_path):
    importar(con, tmp_path)
    sol = empresa(con, "Pisos Sol")["id"]
    texto = guardar_ficha(con, sol, {"estado": "ficha", "negocio": negocio(web="https://www.instagram.com/pisossol/")})
    assert "no cuenta como web" in texto and empresa(con, "Pisos Sol")["dominio"] is None


# --- Nuevos lotes desde la base ------------------------------------------------------------------------

def test_crear_un_lote_solo_con_los_nuevos(con, tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    importar(con, tmp_path)  # Pisos Sol (por su ficha) y Casas Mar (por su web) ya están en Radar
    crear_busquedas(con, ["inmobiliaria"], "Murcia", None, 1, 2)
    b = tareas(con, None)[-1]["busqueda_id"]
    nuevo = "https://www.google.com/maps/place/Nueva/data=!4m7!3m6!1s0xd63eeee:0x5555eeee!8m2!3d38.01!4d-1.1"
    otro_tel = "https://www.google.com/maps/place/Tel/data=!4m7!3m6!1s0xd63ffff:0x6666ffff"
    guardar_busqueda(con, b, {"estado": "resultados", "completa": True, "negocios": [
        negocio(), negocio(FICHA_C, "Casas Mar", web="https://casas-mar-ejemplo.es/"),
        negocio(FICHA_B.replace("bbbb", "dddd"), "Cerrada", estado="cerrado_definitivo"),
        negocio(otro_tel, "Locales Luna Centro", telefono="+34 968 00 00 02"),  # mismo teléfono que Locales Luna
        negocio(nuevo, "Inmobiliaria Nueva", tipo="Agencia inmobiliaria", telefono="968 11 11 11",
                direccion="C. Mayor, 3, 30001 Murcia", web="https://nueva-ejemplo.es/")]})
    filas = negocios_nuevos(con)
    assert [f["Business"] for f in filas] == ["Inmobiliaria Nueva"]
    assert (filas[0]["Municipio"], filas[0]["Codigo postal"], filas[0]["Website"]) == ("Murcia", "30001",
                                                                                        "https://nueva-ejemplo.es/")
    r, ruta = crear_lote(con, "nuevas-maps", "mafix")
    assert (r.empresas_nuevas, ruta.parent.name) == (1, "maps") and ruta.is_file()
    assert empresa(con, "Inmobiliaria Nueva")["dominio"] == "nueva-ejemplo.es"
    assert negocios_nuevos(con) == []  # ya enlazada con su empresa
    assert resumen(con)["base"]["nuevos"] == 0
    with pytest.raises(ErrorRadar, match="No hay negocios nuevos"):
        crear_lote(con, "otra", "mafix")
    with pytest.raises(ErrorRadar, match="cliente"):
        crear_lote(con, "otra", "nadie")


# --- Panel y API de la extensión -----------------------------------------------------------------------

def test_api_de_la_extension_y_pagina(con, tmp_path):
    lote_id = importar(con, tmp_path)
    externo = TestClient(crear_app("otro"), base_url=BASE)
    cabecera = {"Authorization": f"Bearer {token()}"}
    assert externo.get("/api/extension/maps/cola").status_code == 401
    cola = externo.get(f"/api/extension/maps/cola?lote={lote_id}", headers=cabecera).json()["tareas"]
    assert [t["tipo"] for t in cola] == ["ficha", "ficha"]
    r = externo.post("/api/extension/maps/ficha", headers=cabecera,
                     json={"empresa_id": cola[0]["empresa_id"], "estado": "ficha", "negocio": negocio()})
    assert r.json()["ok"] and r.json()["resumen"].startswith("abierto")
    assert externo.post("/api/extension/maps/ficha", headers=cabecera, json=[1]).status_code == 400
    # Una búsqueda que ya no existe (la quitó la poda de la rejilla) no es un error para la extensión.
    r = externo.post("/api/extension/maps/busqueda", headers=cabecera,
                     json={"busqueda_id": 99, "estado": "resultados", "negocios": []})
    assert r.status_code == 200 and "ya no estaba en la cola" in r.json()["resumen"]

    panel = TestClient(crear_app("tok"), base_url=BASE)
    panel.get("/?t=tok")
    r = panel.post("/maps/busquedas", data={"tipos": "inmobiliaria\r\nclínica dental", "ciudad": "Murcia",
                                            "provincia": "", "radio": "2", "paso": "2"})
    assert r.status_code == 200 and "10 búsquedas preparadas en Murcia" in r.text
    assert "inmobiliaria" in panel.get("/maps").text
    b = externo.get("/api/extension/maps/cola", headers=cabecera).json()["tareas"][0]
    r = externo.post("/api/extension/maps/busqueda", headers=cabecera, json={
        "busqueda_id": b["busqueda_id"], "estado": "resultados", "completa": True,
        "negocios": [negocio("https://www.google.com/maps/place/N/data=!4m7!3m6!1s0xd63eeee:0x5555eeee", "Nueva")]})
    assert r.json()["resumen"] == "1 negocios · 1 nuevos en la base"
    csv = panel.get("/maps/nuevos.csv")
    assert csv.headers["content-type"].startswith("text/csv") and '"Nueva"' in csv.text
    r = panel.post("/maps/busquedas/quitar", data={"consulta": "clínica dental", "ciudad": "Murcia"})
    assert "5 búsquedas pendientes quitadas" in r.text


def test_el_nombre_no_lleva_enlace_visitado():
    from radar.maps import limpiar_nombre

    assert limpiar_nombre("Franco Inmobiliaria·Enlace visitado") == "Franco Inmobiliaria"
    assert limpiar_nombre("Casas Mar · Visited link") == "Casas Mar"
    assert limpiar_nombre("Enlace Visitado Inmobiliaria") == "Enlace Visitado Inmobiliaria"  # solo al final
    assert limpiar_nombre(None) is None


def test_una_valoracion_no_es_una_direccion():
    from radar.maps import _sin_valoracion

    assert _sin_valoracion("4,2(51)") is None
    assert _sin_valoracion("4.9 (380)") is None
    assert _sin_valoracion("C. Mayor, 3") == "C. Mayor, 3"
    assert _sin_valoracion(None) is None


def test_una_busqueda_que_no_llega_al_final_se_divide_en_cuatro(con):
    """Rejilla recursiva (2026-12-10): cuatro hijas con un zoom más, cada una en un cuarto de la vista."""
    from radar.maps import MAX_NIVEL, crear_busquedas, guardar_busqueda, refinar, tareas, vista_km

    crear_busquedas(con, ["inmobiliaria"], "Murcia", "Murcia", 1, 2)
    [madre] = tareas(con, None)
    lista = [{"nombre": f"Casa {i}", "url": f"https://www.google.com/maps/place/C{i}/data=!4m7!3m6!1s0x{i + 100}:0x{i}"}
             for i in range(20)]
    resumen = guardar_busqueda(con, madre["busqueda_id"], {"estado": "resultados", "completa": False, "negocios": lista})
    assert "se divide en 4 búsquedas más pequeñas" in resumen
    m = con.execute("SELECT * FROM maps_busquedas WHERE id = ?", (madre["busqueda_id"],)).fetchone()
    hijas = con.execute("SELECT * FROM maps_busquedas WHERE padre_id = ? ORDER BY id", (m["id"],)).fetchall()
    assert [h["zona"] for h in hijas] == ["centro › noreste", "centro › noroeste", "centro › suroeste", "centro › sureste"]
    assert all(h["zoom"] == 16 and h["nivel"] == 1 and h["estado"] == "pendiente" for h in hijas)
    ancho, alto = vista_km(m["lat"], 15)
    assert abs((hijas[0]["lat"] - m["lat"]) * 111.32 - alto / 4) < 0.01  # un cuarto de la vista al norte
    assert hijas[0]["lon"] > m["lon"] > hijas[1]["lon"]
    # Completa, o con pocos negocios, no se divide; y no pasa de MAX_NIVEL.
    h = hijas[0]
    guardar_busqueda(con, h["id"], {"estado": "resultados", "completa": True, "negocios": lista})
    assert con.execute("SELECT COUNT(*) FROM maps_busquedas WHERE padre_id = ?", (h["id"],)).fetchone()[0] == 0
    guardar_busqueda(con, hijas[1]["id"], {"estado": "resultados", "completa": False, "negocios": lista[:5]})
    assert con.execute("SELECT COUNT(*) FROM maps_busquedas WHERE padre_id = ?", (hijas[1]["id"],)).fetchone()[0] == 0
    with con:
        con.execute("UPDATE maps_busquedas SET nivel = ? WHERE id = ?", (MAX_NIVEL, hijas[2]["id"]))
    guardar_busqueda(con, hijas[2]["id"], {"estado": "resultados", "completa": False, "negocios": lista})
    assert con.execute("SELECT COUNT(*) FROM maps_busquedas WHERE padre_id = ?", (hijas[2]["id"],)).fetchone()[0] == 0
    # Las hechas antes, sin hijas, se dividen con refinar (una sola vez).
    with con:
        con.execute("DELETE FROM maps_busquedas WHERE padre_id = ?", (m["id"],))
    assert refinar(con) == 4 and refinar(con) == 0


def test_la_rejilla_no_divide_donde_ya_no_rinde_y_poda_la_cola(con):
    """2026-12-10: con más zoom Maps no acota la lista; una búsqueda con menos de 2 negocios nuevos no se divide,
    y las hijas pendientes de una así salen de la cola (lo que ya leyó la extensión se guarda igual)."""
    from radar.maps import crear_busquedas, guardar_busqueda, podar, tareas

    crear_busquedas(con, ["inmobiliaria"], "Murcia", "Murcia", 1, 2)
    [madre] = tareas(con, None)
    lista = [{"nombre": f"Casa {i}", "url": f"https://www.google.com/maps/place/C{i}/data=!4m7!3m6!1s0x{i + 100}:0x{i}"}
             for i in range(20)]
    guardar_busqueda(con, madre["busqueda_id"], {"estado": "resultados", "completa": False, "negocios": lista})
    hijas = [r[0] for r in con.execute("SELECT id FROM maps_busquedas WHERE padre_id = ? ORDER BY id",
                                       (madre["busqueda_id"],))]
    assert len(hijas) == 4
    # La primera hija trae los mismos 20 más uno nuevo: no llega al final, pero no se divide.
    otra = lista + [{"nombre": "Casa nueva", "url": "https://www.google.com/maps/place/N/data=!4m7!3m6!1s0x999:0x1"}]
    resumen = guardar_busqueda(con, hijas[0], {"estado": "resultados", "completa": False, "negocios": otra})
    assert "se divide" not in resumen
    assert con.execute("SELECT COUNT(*) FROM maps_busquedas WHERE padre_id = ?", (hijas[0],)).fetchone()[0] == 0
    # Una madre de antes de la regla, con 0 nuevos y sus hijas pendientes: podar las quita.
    with con:
        con.execute("UPDATE maps_busquedas SET nuevos = 0 WHERE id = ?", (madre["busqueda_id"],))
    assert podar(con) == 3 and podar(con) == 0
    # La extensión aún tenía una en su lista: lo que lee se guarda sin error.
    resumen = guardar_busqueda(con, hijas[1], {"estado": "resultados", "completa": False, "negocios": otra})
    assert "ya no estaba en la cola" in resumen
    assert guardar_busqueda(con, hijas[2], {"estado": "error", "motivo": "x"}) == "ya no estaba en la cola"


def test_si_dos_hermanas_no_traen_nada_las_demas_salen_y_la_cola_va_por_turnos(con):
    """2026-12-10: si dos búsquedas de una zona ya hechas no traen nada nuevo, las otras dos de esa zona sobran.
    La cola va por turnos entre zonas para que la poda llegue antes que la extensión."""
    from radar.maps import crear_busquedas, guardar_busqueda, podar, tareas

    crear_busquedas(con, ["inmobiliaria"], "Murcia", "Murcia", 3, 2)
    madres = [t["busqueda_id"] for t in tareas(con, None)][:2]
    for k, madre in enumerate(madres):
        lista = [{"nombre": f"Casa {k}-{i}",
                  "url": f"https://www.google.com/maps/place/C/data=!4m7!3m6!1s0x{k}{i + 100}:0x{i}"} for i in range(20)]
        guardar_busqueda(con, madre, {"estado": "resultados", "completa": False, "negocios": lista})
    cola = [t["busqueda_id"] for t in tareas(con, None)]
    padre = {r[0]: r[1] for r in con.execute("SELECT id, padre_id FROM maps_busquedas")}
    hijas = [b for b in cola if padre[b] in madres]
    assert [padre[b] for b in hijas[:2]] == madres  # una de cada zona antes de la segunda de ninguna
    zona = [b for b in hijas if padre[b] == madres[0]]
    repetida = {"estado": "resultados", "completa": False,
                "negocios": [{"nombre": "Casa 0-1", "url": "https://www.google.com/maps/place/C/data=!4m7!3m6!1s0x0101:0x1"}]}
    guardar_busqueda(con, zona[0], repetida)
    assert podar(con) == 0  # con una sola hecha aún no se sabe
    guardar_busqueda(con, zona[1], repetida)
    assert podar(con) == 2
    quedan = {t["busqueda_id"] for t in tareas(con, None)}
    assert not quedan & set(zona) and all(b in quedan for b in hijas if padre[b] == madres[1])
