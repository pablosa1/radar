"""Webs que no venían en el CSV: señal SIN_WEB_MAPS, `radar buscar-web` y el panel. Sin internet."""

import httpx
import respx
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from radar.buscar_web import (EmpresaSinWeb, asignar_web, busqueda_manual, candidatos, coincide, cola,
                              dominios_propuestos, ejecutar_buscador, ejecutar_busqueda, sin_web)
from radar.fuentes.serpapi import SerpApi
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


def _e(nombre="X", municipio=None, telefono=None, cp=None, direccion=None):
    return EmpresaSinWeb(1, nombre, municipio, telefono, cp, direccion)


def test_coincide_por_telefono_o_por_nombre_y_municipio():
    assert coincide("<p>Llámanos: +34 968 12 34 56</p>", _e(telefono="968123456"))[0] == "alta"
    assert coincide("<p>Ref. 1968123456 · 968-12-34-560</p>", _e(telefono="968123456")) is None
    assert coincide("<p>Precio 968 €</p><p>123456</p>", _e(telefono="968123456")) is None
    assert coincide("<a href='tel:+34968123456'>(968) 123.456</a>", _e(telefono="+34 968 123 456"))[0] == "alta"
    html = "<h1>Clínica Dental Sonrisa</h1><p>Avda. de Molina de Segura</p>"
    assert coincide(html, _e("Clínica Dental Sonrisa S.L.", "Molina de Segura"))[0] == "media"
    assert coincide(html, _e("Clínica Dental Sonrisa", "Murcia")) is None  # otro municipio
    assert coincide("<h1>Sonrisa</h1> Molina de Segura", _e("Clínica Dental Sonrisa", "Molina de Segura")) is None


def test_coincide_cruza_codigo_postal_y_calle():
    html = "<h1>Inmobiliaria Sol</h1><p>C/ Mayor, 3 · 30500 Molina de Segura</p>"
    alta = coincide(html, _e("Inmobiliaria Sol", cp="30500"))
    assert alta[0] == "alta" and "código postal 30500" in alta[1]
    assert coincide(html, _e("Inmobiliaria Sol", direccion="Calle Mayor, 3, Molina de Segura"))[0] == "alta"
    assert coincide(html, _e("Otra Cosa", cp="30500", direccion="Calle Mayor 3"))[0] == "media"  # sin el nombre
    assert coincide(html, _e("Inmobiliaria Sol", cp="30005")) is None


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



# --- buscador (SerpApi, respuestas simuladas) ------------------------------------------------------

SERP = {"search_metadata": {"status": "Success"},
        "organic_results": [
            {"position": 1, "title": "Sonrisa en Facebook", "link": "https://www.facebook.com/sonrisa"},
            {"position": 2, "title": "Otra clínica", "link": "https://otra-clinica-ejemplo.es/"},
            {"position": 3, "title": "Clínica Sonrisa Molina", "link": "https://www.sonrisamolina-ejemplo.es/contacto"}]}


def test_dominios_propuestos_sin_redes_ni_repetidos():
    enlaces = [{"link": "https://www.facebook.com/x"}, {"link": "https://a-ejemplo.es/1"},
               {"link": "https://a-ejemplo.es/2"}, {"link": "https://b-ejemplo.es/"}]
    propuestos, rechazados = dominios_propuestos(enlaces, lambda d: "excluida" if d == "b-ejemplo.es" else
                                                 ("red" if d == "facebook.com" else None))
    assert [(x.dominio, x.pagina, x.de_otra) for x in propuestos] == [("a-ejemplo.es", "https://a-ejemplo.es/1", None)]
    assert [r.dominio for r in rechazados] == ["b-ejemplo.es"]
    propuestos, _ = dominios_propuestos(enlaces[1:2], lambda _d: None, lambda d: "ya es la web de otra empresa (A)")
    assert propuestos[0].de_otra == "ya es la web de otra empresa (A)"  # se propone igual: puede ser la de su marca


def test_pagina_interna():
    from radar.buscar_web import pagina_interna

    assert pagina_interna("https://www.solvia-ejemplo.es/es/oficinas/alicante#mapa", "solvia-ejemplo.es") == \
        "https://www.solvia-ejemplo.es/es/oficinas/alicante"
    assert pagina_interna("https://solvia-ejemplo.es/", "solvia-ejemplo.es") is None  # la portada
    assert pagina_interna("https://otra-ejemplo.es/oficina", "solvia-ejemplo.es") is None
    assert pagina_interna("javascript:alert(1)", "solvia-ejemplo.es") is None and pagina_interna(None, "x.es") is None


CSV_MARCA = ("nombre;web;municipio;telefono\n"
             "Solvia Murcia;solvia-ejemplo.es;Murcia;968 20 22 22\n"
             "Solvia Inmobiliaria;;;679 48 50 72\n"
             "Pisos Centro;;;965 11 22 33\n")
OFICINA = "https://www.solvia-ejemplo.es/es/oficinas/alicante-san-vicente"


def preparar_marca(con, tmp_path):
    ruta = tmp_path / "marca.csv"
    ruta.write_text(CSV_MARCA, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "l3")
    with con:  # ya buscadas por el nombre, sin perfil de las que no tienen web
        con.execute("UPDATE empresas SET estado_perfil = 'sin_web' WHERE dominio IS NULL")
    return con.execute("SELECT id FROM lotes WHERE nombre = 'l3'").fetchone()[0]


@respx.mock
def test_buscador_web_de_su_marca_compartida_con_otra_oficina(con, tmp_path, carpeta_datos):
    """Solvia: el buscador da la página de su oficina en solvia-ejemplo.es, que ya es la web de otra oficina
    del lote. Su teléfono sale en esa página → web de su marca, sin quitarle la web a la otra."""
    lote_id = preparar_marca(con, tmp_path)
    respx.get("https://serpapi.com/search").respond(200, json={"organic_results": [
        {"position": 1, "title": "Solvia Alicante San Vicente", "link": OFICINA}]})
    respx.get("https://solvia-ejemplo.es/robots.txt").respond(200, text="User-agent: *\nDisallow: /privado/\n")
    respx.get("https://solvia-ejemplo.es/").respond(200, text="<h1>Solvia</h1><p>Tel. 900 100 200</p>",
                                                     headers={"content-type": HTML})
    respx.get(OFICINA).respond(200, text="<h1>Oficina San Vicente</h1><p>679 48 50 72</p>",
                               headers={"content-type": HTML})
    empresas = [e for e in sin_web(con, lote_id, metodo="buscador") if e.nombre == "Solvia Inmobiliaria"]
    r = ejecutar_buscador(con, lote_id, empresas, SerpApi("clave-de-prueba", esperar=lambda _s: None),
                          nuevo_cliente(), max_creditos=1)
    assert (r.encontradas, r.marcas) == (0, 1)
    e = empresa(con, "Solvia Inmobiliaria")
    assert (e["dominio"], e["web_marca"]) == (None, OFICINA)
    assert empresa(con, "Solvia Murcia")["dominio"] == "solvia-ejemplo.es"
    fila = con.execute("SELECT resultado, url, detalle FROM webs_buscadas WHERE empresa_id = ? AND resultado = 'marca'",
                       (e["id"],)).fetchone()
    assert fila["url"] == OFICINA and "teléfono 679485072" in fila["detalle"]
    obs = sin_web_maps(cargar_contexto(con, Cache(carpeta_datos), e["id"]))
    assert obs.valor is False and "web de su marca" in obs.evidencia
    from radar.senales.presencia import no_website
    assert no_website(cargar_contexto(con, Cache(carpeta_datos), e["id"])).valor is False
    actual = con.execute("SELECT valor_json FROM senales_actuales WHERE empresa_id = ? AND senal = 'SIN_WEB_MAPS'",
                         (e["id"],)).fetchone()
    assert actual[0] == "false"  # recalculada al momento
    assert all(x.nombre != "Solvia Inmobiliaria" for x in sin_web(con, lote_id, forzar=True))  # ya no se busca
    x = next(x for x in cola(con, lote_id) if x.empresa_id == e["id"])
    assert x.resuelta and x.web_marca == OFICINA


@respx.mock
def test_buscador_pagina_interna_de_una_web_nueva_queda_por_confirmar(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    enlace = "https://pisos-ejemplo.es/contacto"
    respx.get("https://serpapi.com/search").respond(200, json={"organic_results": [{"link": enlace}]})
    respx.get("https://pisos-ejemplo.es/robots.txt").respond(404)
    respx.get("https://pisos-ejemplo.es/").respond(200, text="<h1>Pisos</h1>", headers={"content-type": HTML})
    respx.get(enlace).respond(200, text="<p>Pisos Centro · 965 11 22 33</p>", headers={"content-type": HTML})
    empresas = [e for e in sin_web(con, lote_id, metodo="buscador") if e.nombre == "Pisos Centro"]
    r = ejecutar_buscador(con, lote_id, empresas, SerpApi("clave-de-prueba", esperar=lambda _s: None),
                          nuevo_cliente(), max_creditos=1)
    assert r.por_confirmar == 1 and empresa(con, "Pisos Centro")["dominio"] is None
    x = next(x for x in cola(con, lote_id) if x.nombre == "Pisos Centro")
    assert x.propuestas == [{"dominio": "pisos-ejemplo.es", "url": enlace,
                             "detalle": f"en la página {enlace}: coinciden con su fila: teléfono 965112233, nombre"}]


def test_panel_web_de_su_marca_a_mano(con, tmp_path):
    lote_id = preparar_marca(con, tmp_path)
    base = "http://127.0.0.1:8765"
    c = TestClient(crear_app("t"), base_url=base)
    c.get("/?t=t")
    e = empresa(con, "Solvia Inmobiliaria")["id"]
    r = c.post(f"/lotes/{lote_id}/webs/{e}", data={"web": "solvia-ejemplo.es/oficinas/alicante", "como": "marca"},
               headers={"origin": base})
    assert "Guardada la web de su marca" in r.text
    assert empresa(con, "Solvia Inmobiliaria")["web_marca"] == "https://solvia-ejemplo.es/oficinas/alicante"
    assert "web de su marca: no se perfila" in c.get(f"/lotes/{lote_id}/webs").text
    r = c.post(f"/lotes/{lote_id}/webs/{e}", data={"web": "instagram.com/solvia", "como": "marca"},
               headers={"origin": base})
    assert "red social o un directorio" in r.text


@respx.mock
def test_buscador_propone_y_cruza_con_la_fila(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, metodo, buscada_en)"
                " SELECT id, '-', 'no_coincide', 'nombre', 'x' FROM empresas WHERE dominio IS NULL")
    con.commit()
    busqueda = respx.get("https://serpapi.com/search").respond(200, json=SERP)
    respx.get("https://otra-clinica-ejemplo.es/robots.txt").respond(404)
    respx.get("https://otra-clinica-ejemplo.es/").respond(200, text="<h1>Otra</h1>", headers={"content-type": HTML})
    respx.get("https://sonrisamolina-ejemplo.es/robots.txt").respond(404)
    respx.get("https://sonrisamolina-ejemplo.es/").respond(200, text="<p>Tel. 968 123 456</p>",
                                                          headers={"content-type": HTML})
    api = SerpApi("clave-de-prueba", esperar=lambda _s: None)
    empresas = sin_web(con, lote_id, metodo="buscador")
    assert len(empresas) == 2 and sin_web(con, lote_id) == []  # ya buscadas por el nombre, no con el buscador
    r = ejecutar_buscador(con, lote_id, empresas[:1], api, nuevo_cliente(), max_creditos=5)
    assert (r.consultas, r.creditos, r.encontradas) == (1, 1.0, 1)
    assert busqueda.calls[0].request.url.params["q"] == "Clínica Dental Sonrisa S.L. Molina de Segura"
    e = empresa(con, "Clínica Dental Sonrisa S.L.")
    assert (e["dominio"], e["web_encontrada"]) == ("sonrisamolina-ejemplo.es", "buscador")
    assert con.execute("SELECT SUM(cantidad) FROM creditos WHERE verificador = 'serpapi'").fetchone()[0] == 1
    assert [x.nombre for x in sin_web(con, lote_id, metodo="buscador")] == ["Reformas Pérez"]


@respx.mock
def test_buscador_respeta_el_limite_y_para_sin_creditos(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    respx.get("https://serpapi.com/search").respond(429, json={"error": "Your account has run out of searches."})
    api = SerpApi("clave-de-prueba", esperar=lambda _s: None)
    r = ejecutar_buscador(con, lote_id, sin_web(con, lote_id, metodo="buscador"), api, nuevo_cliente(), max_creditos=5)
    assert r.consultas == 0 and "sin créditos" in r.parada and r.sin_hacer == 2
    r = ejecutar_buscador(con, lote_id, sin_web(con, lote_id, metodo="buscador"), api, nuevo_cliente(), max_creditos=0)
    assert r.consultas == 0 and "límite" in r.parada


def test_importa_las_columnas_de_google_maps(con, tmp_path):
    ruta = tmp_path / "maps.csv"
    ruta.write_text("Business,Category,Phone,Website,Email,Address\n"
                    "Inmobiliaria Sol,Agencia inmobiliaria,968 11 22 33,,,\"Calle Mayor, 3, Murcia\"\n",
                    encoding="utf-8")
    importar_csv(con, ruta, "mafix", "l2")
    e = empresa(con, "Inmobiliaria Sol")
    assert (e["telefono"], e["sector"], e["sin_web_origen"]) == ("968 11 22 33", "Agencia inmobiliaria", "sin web")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l2'").fetchone()[0]
    assert sin_web(con, lote_id)[0].direccion == "Calle Mayor, 3, Murcia"


# --- páginas de contacto, comprobación sola, Maps y teléfono (2026-12-12) ---------------------------

def test_enlaces_de_datos_contacto_primero_y_del_mismo_dominio():
    from radar.buscar_web import enlaces_de_datos

    html = ('<a href="/quienes-somos">Nosotros</a> <a href="https://otra-web.es/contacto">Contacto</a>'
            '<a href="/pisos">Pisos</a> <a href="contacto.html">Escríbenos: Contacto</a>'
            '<a href="/aviso-legal">Aviso legal</a>')
    assert enlaces_de_datos(html, "https://ejemplo.es/", "ejemplo.es") == [
        "https://ejemplo.es/contacto.html", "https://ejemplo.es/quienes-somos"]


@respx.mock
def test_telefono_en_la_pagina_de_contacto(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    respx.get("https://clinicadentalsonrisa.es/robots.txt").respond(404)
    respx.get("https://clinicadentalsonrisa.es/").respond(
        200, text='<h1>Clínica Dental Sonrisa</h1><a href="/contacto">Contacto</a>', headers={"content-type": HTML})
    respx.get("https://clinicadentalsonrisa.es/contacto").respond(
        200, text="<p>Llámanos: 968 12 34 56</p>", headers={"content-type": HTML})
    respx.route().mock(side_effect=httpx.ConnectError("x"))

    ejecutar_busqueda(con, lote_id, sin_web(con, lote_id)[:1], nuevo_cliente())
    assert empresa(con, "Clínica Dental Sonrisa S.L.")["dominio"] == "clinicadentalsonrisa.es"


def _proponer(con, empresa_id, dominio, metodo="instagram", detalle="la enlaza su Instagram @sonrisa_ejemplo "):
    con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en)"
                " VALUES (?, ?, 'por_confirmar', 'media', ?, ?, '2026-12-12')", (empresa_id, dominio, detalle, metodo))
    con.commit()


@respx.mock
def test_comprueba_solas_las_webs_propuestas(con, tmp_path):
    from radar.buscar_web import comprobar_propuestas, propuestas_por_comprobar

    lote_id = preparar(con, tmp_path)
    clinica = empresa(con, "Clínica Dental Sonrisa S.L.")["id"]
    reformas = empresa(con, "Reformas Pérez")["id"]
    con.execute("INSERT INTO instagram_candidatos (empresa_id, usuario, nombre, resultado, creado_en)"
                " VALUES (?, 'sonrisa_ejemplo', 'Sonrisa', 'propuesta', '2026-12-12')", (clinica,))
    _proponer(con, clinica, "sonrisa-ejemplo.es")
    _proponer(con, reformas, "nautica-ejemplo.es", detalle="la enlaza su Instagram @nautica_ejemplo ")
    respx.get("https://sonrisa-ejemplo.es/robots.txt").respond(404)
    respx.get("https://sonrisa-ejemplo.es/").respond(
        200, text='<a href="/aviso-legal">Aviso legal</a>', headers={"content-type": HTML})
    respx.get("https://sonrisa-ejemplo.es/aviso-legal").respond(
        200, text="Teléfono +34 968 123 456", headers={"content-type": HTML})
    respx.get("https://nautica-ejemplo.es/robots.txt").respond(404)
    respx.get("https://nautica-ejemplo.es/").respond(200, text="<h1>Barcos de alquiler</h1>",
                                                    headers={"content-type": HTML})
    respx.route().mock(side_effect=httpx.ConnectError("x"))

    c = comprobar_propuestas(con, lote_id, nuevo_cliente())
    assert (c["asignada"], c["no coincide"]) == (1, 1)
    e = empresa(con, "Clínica Dental Sonrisa S.L.")
    assert (e["dominio"], e["web_encontrada"]) == ("sonrisa-ejemplo.es", "instagram")
    assert con.execute("SELECT resultado FROM instagram_candidatos WHERE empresa_id = ?",
                       (clinica,)).fetchone()[0] == "confirmada"  # si la web es suya, su Instagram también
    assert empresa(con, "Reformas Pérez")["dominio"] is None
    assert [x.propuestas for x in cola(con, lote_id) if x.nombre == "Reformas Pérez"] == [[]]  # deja de proponerse
    assert propuestas_por_comprobar(con, lote_id) == []  # no se vuelven a mirar


def test_webs_de_su_ficha_de_maps_y_del_mismo_telefono(con, tmp_path):
    from radar.buscar_web import proponer_por_maps_y_telefono

    ruta = tmp_path / "maps.csv"
    ruta.write_text("nombre;web;municipio;telefono;Google Maps URL\n"
                    "Inmo Ejemplo;;Murcia;968 000 001;https://www.google.com/maps/place/x/data=!1s0xaa:0xbb\n"
                    "Pisos Ejemplo Centro;;Murcia;968 000 002;\n"
                    "Pisos Ejemplo;pisos-ejemplo.es;Murcia;968000002;\n", encoding="utf-8")
    importar_csv(con, ruta, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    con.execute("UPDATE empresas SET estado_perfil = 'ok' WHERE dominio = 'pisos-ejemplo.es'")
    con.execute("INSERT INTO maps_negocios (id_maps, nombre, url, web, telefono, empresa_id, visto_en, creado_en)"
                " VALUES ('0xaa:0xbb', 'Inmo Ejemplo', 'https://www.google.com/maps/place/x', 'https://inmo-ejemplo.es/',"
                " '968 000 001', ?, '2026-12-12', '2026-12-12')", (empresa(con, "Inmo Ejemplo")["id"],))
    con.commit()

    assert proponer_por_maps_y_telefono(con, lote_id) == {"asignadas": 1, "propuestas": 1}
    assert (empresa(con, "Inmo Ejemplo")["dominio"], empresa(con, "Inmo Ejemplo")["web_encontrada"]) == (
        "inmo-ejemplo.es", "maps")
    propuesta = con.execute("SELECT dominio, metodo, resultado FROM webs_buscadas WHERE empresa_id = ?",
                            (empresa(con, "Pisos Ejemplo Centro")["id"],)).fetchone()
    assert tuple(propuesta) == ("pisos-ejemplo.es", "telefono", "por_confirmar")
    assert proponer_por_maps_y_telefono(con, lote_id) == {"asignadas": 0, "propuestas": 0}  # no se repite


def test_no_busca_la_web_de_fichas_vacias_ni_de_edificios(con, tmp_path):
    ruta = tmp_path / "maps.csv"
    ruta.write_text("nombre;web;municipio;telefono;Google Maps URL;sector\n"
                    "Fantasma Ejemplo;;Murcia;;https://www.google.com/maps/place/a;Agencia inmobiliaria\n"
                    "Residencial Ejemplo;;Murcia;968 000 003;https://www.google.com/maps/place/b;Urbanización\n"
                    "Agencia Ejemplo;;Murcia;968 000 004;https://www.google.com/maps/place/c;Agencia inmobiliaria\n",
                    encoding="utf-8")
    importar_csv(con, ruta, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    assert [e.nombre for e in sin_web(con, lote_id)] == ["Agencia Ejemplo"]
    assert [x.nombre for x in cola(con, lote_id)] == ["Agencia Ejemplo"]
