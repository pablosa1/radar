"""Webs que no venían en el CSV: señal SIN_WEB_MAPS, `radar buscar-web` y el panel. Sin internet."""

import httpx
import respx
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from radar.buscar_web import (asignar_web, busqueda_manual, candidatos, coincide, cola, ejecutar_busqueda,
                              sin_web)
from radar.cli import app
from radar.descarga.cache import Cache
from radar.errores import ErrorRadar
from radar.exclusion import anadir
from radar.importar import importar_csv
from radar.panel.app import crear_app
from radar.senales.contexto import cargar_contexto
from radar.senales.presencia import sin_web_maps

from test_perfil import dns_ok, nuevo_cliente

CSV = ("nombre;web;municipio;telefono\n"
       "Clínica Dental Sonrisa S.L.;;Molina de Segura;968 123 456\n"
       "Reformas Pérez;https://instagram.com/reformasperez;Murcia;\n"
       "Con Web;con-web-ejemplo.es;Murcia;\n")
HTML = "text/html; charset=utf-8"


def preparar(con, tmp_path):
    ruta = tmp_path / "maps.csv"
    ruta.write_text(CSV, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "l1")
    return con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]


def empresa(con, nombre):
    return con.execute("SELECT * FROM empresas WHERE nombre = ?", (nombre,)).fetchone()


def correr(con, lote_id, **opciones):
    return ejecutar_busqueda(con, lote_id, sin_web(con, lote_id, **opciones), nuevo_cliente())


# --- candidatos y coincidencia ---------------------------------------------------------------------

def test_candidatos_desde_el_nombre():
    assert candidatos("Clínica Dental Sonrisa S.L.") == [
        "clinicadentalsonrisa.es", "clinicadentalsonrisa.com", "clinica-dental-sonrisa.es",
        "clinica-dental-sonrisa.com"]
    assert candidatos("Casa de la Peña, SL")[:4] == ["casadelapena.es", "casadelapena.com", "casapena.es",
                                                   "casapena.com"]
    assert candidatos("Muebles & Cocinas")[0] == "mueblesycocinas.es"
    assert candidatos("") == [] and candidatos(None) == [] and candidatos("de la") == []


def test_coincide_por_telefono_o_por_nombre_y_municipio():
    assert coincide("<p>Llámanos: +34 968 12 34 56</p>", "X", None, "968123456")[0] == "alta"
    assert coincide("<p>Ref. 1968123456 · 968-12-34-560</p>", "X", None, "968123456") is None
    assert coincide("<p>Precio 968 €</p><p>123456</p>", "X", None, "968123456") is None
    assert coincide("<a href='tel:+34968123456'>(968) 123.456</a>", "X", None, "+34 968 123 456")[0] == "alta"
    html = "<h1>Clínica Dental Sonrisa</h1><p>Avda. de Molina de Segura</p>"
    assert coincide(html, "Clínica Dental Sonrisa S.L.", "Molina de Segura", None)[0] == "media"
    assert coincide(html, "Clínica Dental Sonrisa", "Murcia", None) is None  # otro municipio
    assert coincide("<h1>Sonrisa</h1> Molina de Segura", "Clínica Dental Sonrisa", "Molina de Segura", None) is None


def test_busqueda_manual_la_abre_una_persona():
    url = busqueda_manual('Clínica "Sonrisa"', "Molina")
    assert url.startswith("https://www.google.com/search?q=") and "Sonrisa" in url and "%22" in url


# --- importación y señal ---------------------------------------------------------------------------

def test_importar_guarda_por_que_no_traia_web(con, tmp_path):
    preparar(con, tmp_path)
    assert empresa(con, "Clínica Dental Sonrisa S.L.")["sin_web_origen"] == "sin web"
    assert empresa(con, "Reformas Pérez")["sin_web_origen"].startswith("red social o directorio")
    assert empresa(con, "Con Web")["sin_web_origen"] is None


def test_senal_sin_web_maps(con, tmp_path, carpeta_datos):
    preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    obs = sin_web_maps(cargar_contexto(con, cache, empresa(con, "Clínica Dental Sonrisa S.L.")["id"]))
    assert obs.valor is True and "el CSV no trae web (sin web)" in obs.evidencia
    assert sin_web_maps(cargar_contexto(con, cache, empresa(con, "Con Web")["id"])).valor is False
    e = empresa(con, "Clínica Dental Sonrisa S.L.")["id"]
    asignar_web(con, e, "https://sonrisa-ejemplo.es/", "manual")
    obs = sin_web_maps(cargar_contexto(con, cache, e))
    assert obs.valor is True and "encontrada después a mano: sonrisa-ejemplo.es" in obs.evidencia


# --- búsqueda automática ---------------------------------------------------------------------------

@respx.mock
def test_asigna_la_web_donde_esta_su_telefono(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    respx.get("https://clinicadentalsonrisa.es/robots.txt").respond(404)
    respx.get("https://clinicadentalsonrisa.es/").respond(200, text="<h1>Otra cosa</h1>", headers={"content-type": HTML})
    respx.get("https://clinicadentalsonrisa.com/robots.txt").respond(200, text="User-agent: *\nAllow: /\n")
    respx.get("https://clinicadentalsonrisa.com/").respond(200, text="<p>Tel. 968 123 456</p>",
                                                           headers={"content-type": HTML})
    respx.get("https://reformasperez.es/robots.txt").respond(404)
    respx.get("https://reformasperez.es/").respond(200, text="<h1>Reformas Pérez</h1> en Murcia",
                                                   headers={"content-type": HTML})
    respx.route(host__regex=r"reformas-?perez\.com|reformas-perez\.es").mock(side_effect=httpx.ConnectError("x"))

    r = correr(con, lote_id)
    assert (r.procesadas, r.encontradas, r.por_confirmar) == (2, 1, 1)
    e = empresa(con, "Clínica Dental Sonrisa S.L.")
    assert (e["dominio"], e["web_encontrada"], e["estado_perfil"]) == ("clinicadentalsonrisa.com", "nombre", None)
    assert empresa(con, "Reformas Pérez")["dominio"] is None  # solo nombre y municipio: por confirmar
    elementos = {x.nombre: x for x in cola(con, lote_id)}
    assert elementos["Reformas Pérez"].propuestas[0]["dominio"] == "reformasperez.es"
    assert sin_web(con, lote_id) == []  # ya buscadas: no se repite sin --forzar
    assert [x.nombre for x in sin_web(con, lote_id, forzar=True)] == ["Reformas Pérez"]


@respx.mock
def test_respeta_robots_y_no_existe(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    respx.get("https://clinicadentalsonrisa.es/robots.txt").respond(200, text="User-agent: *\nDisallow: /\n")
    portada = respx.get("https://clinicadentalsonrisa.es/").respond(200, text="Tel. 968123456")
    respx.route().mock(side_effect=httpx.ConnectError("x"))

    async def solo_es(host):
        return host == "clinicadentalsonrisa.es"

    cliente = nuevo_cliente(solo_es)
    ejecutar_busqueda(con, lote_id, sin_web(con, lote_id)[:1], cliente)
    assert not portada.called
    resultados = dict(con.execute("SELECT dominio, resultado FROM webs_buscadas").fetchall())
    assert resultados["clinicadentalsonrisa.es"] == "robots"
    assert resultados["clinicadentalsonrisa.com"] == "no_existe"


@respx.mock
def test_no_usa_dominios_excluidos_ni_de_otra_empresa(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    anadir(con, "dominio", "clinicadentalsonrisa.es", "cliente actual", "prueba")
    con.execute("UPDATE empresas SET dominio = 'clinicadentalsonrisa.com' WHERE nombre = 'Con Web'")
    con.commit()
    respx.route().mock(side_effect=httpx.ConnectError("x"))
    ejecutar_busqueda(con, lote_id, sin_web(con, lote_id)[:1], nuevo_cliente())
    rechazadas = dict(con.execute("SELECT dominio, detalle FROM webs_buscadas WHERE resultado = 'rechazada'"))
    assert "exclusiones" in rechazadas["clinicadentalsonrisa.es"]
    assert "otra empresa" in rechazadas["clinicadentalsonrisa.com"]


def test_asignar_a_mano_valida(con, tmp_path):
    preparar(con, tmp_path)
    e = empresa(con, "Reformas Pérez")["id"]
    for mala, texto in (("instagram.com/x", "red social"), ("con-web-ejemplo.es", "otra empresa"), ("no es web", "válida")):
        try:
            asignar_web(con, e, mala, "manual")
        except ErrorRadar as error:
            assert texto in str(error)
        else:
            raise AssertionError(mala)
    assert asignar_web(con, e, "https://www.reformasperez-ejemplo.es/inicio", "manual") == "reformasperez-ejemplo.es"


def test_reimportar_no_duplica_aunque_ya_tenga_web(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    asignar_web(con, empresa(con, "Reformas Pérez")["id"], "reformasperez-ejemplo.es", "manual")
    preparar(con, tmp_path)
    assert con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?", (lote_id,)).fetchone()[0] == 3


# --- CLI y panel -----------------------------------------------------------------------------------

@respx.mock
def test_cli_buscar_web(carpeta_datos, monkeypatch, tmp_path):
    monkeypatch.setenv("RADAR_CONTACTO", "pruebas@ejemplo.es")
    monkeypatch.setattr("radar.descarga.cliente._resolver_dns", dns_ok)
    monkeypatch.setattr("radar.descarga.cliente.Ritmo.esperar", lambda *_a, **_k: _nada())
    respx.route().mock(side_effect=httpx.ConnectError("x"))
    ruta = tmp_path / "maps.csv"
    ruta.write_text(CSV, encoding="utf-8")
    runner = CliRunner()
    assert runner.invoke(app, ["importar", str(ruta), "--cliente", "mafix", "--lote", "l1"]).exit_code == 0
    r = runner.invoke(app, ["buscar-web", "--lote", "l1"])
    assert r.exit_code == 0, r.output
    assert "se busca la web de 2 empresas" in r.output and "0 con web asignada" in r.output
    assert "no hay empresas sin web por buscar" in runner.invoke(app, ["buscar-web", "--lote", "l1"]).output


async def _nada():
    return None


def test_panel_guarda_la_web_a_mano(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    base = "http://127.0.0.1:8765"
    c = TestClient(crear_app("t"), base_url=base)
    c.get("/?t=t")
    html = c.get(f"/lotes/{lote_id}/webs").text
    assert "Clínica Dental Sonrisa S.L." in html and "Buscar en el navegador" in html and "Con Web" not in html
    e = empresa(con, "Reformas Pérez")["id"]
    r = c.post(f"/lotes/{lote_id}/webs/{e}", data={"web": "reformasperez-ejemplo.es"}, headers={"origin": base},
               follow_redirects=False)
    assert r.status_code == 303
    assert empresa(con, "Reformas Pérez")["dominio"] == "reformasperez-ejemplo.es"
    r = c.post(f"/lotes/{lote_id}/webs/{e}", data={"web": "otra-ejemplo.es"}, headers={"origin": base})
    assert "ya tiene web" in r.text


def test_mismo_dominio_para_dos_empresas_no_es_error_interno(con, tmp_path):
    from radar.buscar_web import EmpresaSinWeb, Prueba, _guardar

    preparar(con, tmp_path)
    con.execute("UPDATE empresas SET dominio = 'sonrisa-ejemplo.es' WHERE nombre = 'Con Web'")
    con.commit()
    e = empresa(con, "Clínica Dental Sonrisa S.L.")
    pruebas = [Prueba("sonrisa-ejemplo.es", "encontrada", "alta", "su teléfono")]
    _guardar(con, EmpresaSinWeb(e["id"], e["nombre"], None, None), pruebas)
    assert pruebas[0].resultado == "rechazada" and empresa(con, "Clínica Dental Sonrisa S.L.")["dominio"] is None
