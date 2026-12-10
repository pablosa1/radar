"""Todo desde el panel, sin comandos: importar un CSV, indexar el BORME, borrar a una persona, el estado de las
extensiones, los pasos nuevos del enriquecimiento y el lanzador. Sin internet (BOE simulado con respx)."""

import respx
from fastapi.testclient import TestClient
from test_boe import BOE, JUEVES, LUNES, _entorno_cli, simular_boe
from typer.testing import CliRunner

from radar import enriquecimiento, tarea_borme
from radar.cli import ARCHIVO_PANEL, app
from radar.instagram_extension import token
from radar.panel.app import crear_app

BASE = "http://127.0.0.1:8765"
CSV = "nombre;web;municipio;telefono\nClínica Ejemplo Sol;clinica-ejemplo-sol.es;Murcia;968 00 00 01\nPisos Luna;;;\n"


def panel():
    c = TestClient(crear_app("tok"), base_url=BASE)
    c.get("/?t=tok")
    return c


def test_importar_un_csv_desde_la_pagina_de_lotes(con, carpeta_datos):
    c = panel()
    assert "Importar un CSV" in c.get("/").text
    r = c.post("/lotes/importar?cliente=mafix&lote=desde-el-panel&archivo=empresas%20de%20prueba.csv",
               content=CSV.encode("cp1252"), headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    destino = r.json()["destino"]
    pagina = c.get(destino).text
    assert "Lote «desde-el-panel»: 2 filas · 1 con web (1 nuevas, 0 ya conocidas) · 1 sin web" in pagina
    assert con.execute("SELECT nombre FROM empresas WHERE dominio = 'clinica-ejemplo-sol.es'").fetchone()[0] == \
        "Clínica Ejemplo Sol"  # la codificación del archivo se detecta igual que con radar importar
    assert list((carpeta_datos / "importados").iterdir()) == []  # no queda ninguna copia del archivo
    assert con.execute("SELECT archivo_origen FROM lotes WHERE nombre = 'desde-el-panel'").fetchone()[0].endswith(
        "_empresas-de-prueba.csv")
    malos = [("cliente=nadie&lote=x", "ficha del cliente"), ("cliente=mafix&lote=", "nombre al lote")]
    for consulta, error in malos:
        r = c.post(f"/lotes/importar?{consulta}", content=CSV.encode())
        assert r.status_code == 400 and error in r.json()["error"]
    assert "vacío" in c.post("/lotes/importar?cliente=mafix&lote=x", content=b" ").json()["error"]
    # Desde otra web no se puede.
    assert c.post("/lotes/importar?cliente=mafix&lote=x", content=CSV.encode(),
                  headers={"Origin": "http://127.0.0.1:9999"}).status_code == 403


@respx.mock
def test_indexar_el_borme_desde_herramientas(con, carpeta_datos, monkeypatch):
    _entorno_cli(monkeypatch)
    simular_boe(respx.mock)
    c = panel()
    assert "Aún no hay ninguna provincia indexada" in c.get("/herramientas").text
    assert tarea_borme.provincias_de(con, "murcia; Alicante", None) == ["Alicante", "Murcia"]
    t = tarea_borme.empezar(con, ["Murcia"], LUNES, JUEVES, 4, ejecutar_en_hilo=False)
    assert t.estado == "terminado" and t.resumen.startswith("4 días (1 sin boletín) · 2 documentos · 3 anuncios")
    pagina = c.get("/herramientas").text
    assert "4 días revisados, del 2025-12-01 al 2025-12-04" in pagina and "Último índice (terminado)" in pagina
    assert c.get("/herramientas/borme/estado").json()["estado"] == "terminado"
    r = c.post("/herramientas/borme", data={"provincias": "Murcia", "desde": "2025-12-01", "hasta": "2025-12-04",
                                            "por_segundo": "4"})
    assert "Nada que indexar" in r.text
    assert "provincia desconocida" in c.post("/herramientas/borme", data={"provincias": "Narnia"}).text
    assert "peticiones por segundo" in c.post("/herramientas/borme", data={"provincias": "Murcia",
                                                                           "por_segundo": "9"}).text


@respx.mock
def test_parar_el_indice_deja_lo_hecho(con, carpeta_datos, monkeypatch):
    _entorno_cli(monkeypatch)
    simular_boe(respx.mock)
    t = tarea_borme.TareaIndice(["Murcia"], LUNES, JUEVES, 4, 4, 8)
    t.parar.set()
    from radar.fuentes.boe import planear_indice

    tarea_borme._ejecutar(t, planear_indice(con, ["Murcia"], LUNES, JUEVES), JUEVES)
    assert t.estado == "parado" and "parado a mano" in t.resumen and "Quedan 4 días" in t.resumen
    assert not respx.get(f"{BOE}/datosabiertos/api/borme/sumario/20251204").called


def test_borrar_a_una_persona_desde_herramientas(con, carpeta_datos):
    c = panel()
    assert "Marca la casilla" in c.post("/herramientas/olvidar", data={"email": "ana@ejemplo.es"}).text
    assert "email completo" in c.post("/herramientas/olvidar", data={"email": "ana", "confirmo": "si"}).text
    r = c.post("/herramientas/olvidar", data={"email": "Ana@Ejemplo.es", "confirmo": "si"})
    assert "Ese email no estaba en la base de datos" in r.text and "queda en la lista de exclusión" in r.text
    assert con.execute("SELECT COUNT(*) FROM exclusiones WHERE valor = 'ana@ejemplo.es'").fetchone()[0] == 1


def test_las_extensiones_cuentan_como_van(con, carpeta_datos):
    c = panel()
    assert "aún no ha dado noticias" in c.get("/maps").text
    cabecera = {"Authorization": f"Bearer {token()}"}
    estado = {"extension": "maps", "corriendo": True, "indice": 3, "total": 40, "hechos": 2, "errores": 1,
              "aviso": "", "registro": ["10:00:01 Ficha de Pisos Sol: abierto"]}
    assert c.post("/api/extension/estado", json=estado).status_code == 401
    assert c.post("/api/extension/estado", headers=cabecera, json=estado).json()["ok"]
    pagina = c.get("/maps").text
    assert "Trabajando" in pagina and "3 de 40 · 2 hechas · 1 errores" in pagina and "Ficha de Pisos Sol" in pagina
    assert "aún no ha dado noticias" in c.get("/extension").text  # la de Instagram no ha contado nada
    c.post("/api/extension/estado", headers=cabecera, json={**estado, "extension": "instagram", "corriendo": False,
                                                           "aviso": "Instagram pide iniciar sesión"})
    assert "Parada:</strong> Instagram pide iniciar sesión" in c.get("/extension").text
    assert c.post("/api/extension/estado", headers=cabecera, json={"extension": "otra"}).status_code == 400


def test_pasos_nuevos_del_enriquecimiento():
    ids = [p.id for p in enriquecimiento.pasos_posibles(True, {"instagram": 5}, borme=True, renderizar=True)]
    assert ids[:5] == ["buscar_web", "perfil", "renderizar", "senales", "decisores"]
    assert ids.index("instagram") > ids.index("decisores")  # sabe ya qué redes enlaza su web
    sin = [p.id for p in enriquecimiento.pasos_posibles(True)]
    assert "renderizar" not in sin and "instagram" not in sin and "borme" not in sin


def test_lanzador_abre_el_panel_que_ya_esta_abierto(carpeta_datos, monkeypatch):
    abiertas = []
    monkeypatch.setattr("radar.cli._puerto_libre", lambda _p: False)
    monkeypatch.setattr("radar.cli._es_radar", lambda _p: True)
    monkeypatch.setattr("webbrowser.open", abiertas.append)
    carpeta_datos.mkdir(parents=True, exist_ok=True)
    (carpeta_datos / ARCHIVO_PANEL).write_text("http://127.0.0.1:8765/?t=abc", encoding="utf-8")
    r = CliRunner().invoke(app, ["panel"])
    assert r.exit_code == 0 and "Radar ya está abierto" in r.output and abiertas == ["http://127.0.0.1:8765/?t=abc"]
    (carpeta_datos / ARCHIVO_PANEL).unlink()
    r = CliRunner().invoke(app, ["panel"])
    assert r.exit_code != 0 and "ocupado" in r.output
