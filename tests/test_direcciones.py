"""Direcciones físicas sacadas de la web (src/radar/direcciones.py) y datos geográficos (src/radar/geo.py).

Páginas inventadas que imitan casos reales. Sin internet: las direcciones se sacan de lo ya descargado.
"""

import json

import respx
from typer.testing import CliRunner

from radar import geo
from radar.cli import app
from radar.decisores import ejecutar_decisores
from radar.descarga.cache import Cache
from radar.direcciones import (Direccion, coordenadas_de_url, de_texto, ejecutar_direcciones, extraer, guardar,
                               texto_de_url)
from radar.puntuacion import cargar_empresas, provincia_empresa
from radar.senales.contexto import Contexto, PaginaGuardada

from conftest import FIXTURES
from test_decisores import con_carpeta, preparar, simular_web
from test_perfil import nuevo_cliente

F = FIXTURES / "direcciones"
runner = CliRunner()


def contexto(**paginas: str) -> Contexto:
    """Contexto con la portada y las páginas internas dadas (tipo=archivo de fixtures/direcciones o HTML)."""
    ctx = Contexto("ejemplo.es", "ok")
    for tipo, contenido in paginas.items():
        html = (F / contenido).read_bytes() if contenido.endswith(".html") else contenido.encode("utf-8")
        pagina = PaginaGuardada(tipo, f"https://ejemplo.es/{tipo}/", 200, html,
                                {"content-type": "text/html; charset=utf-8"})
        if tipo == "portada":
            ctx.paginas["portada"] = pagina
        else:
            ctx.internas.append(pagina)
    ctx.paginas.setdefault("portada", PaginaGuardada("portada", "https://ejemplo.es/", 200, b"<p>Hola</p>", {}))
    return ctx


# --- geo ---------------------------------------------------------------------------------------------

def test_codigos_postales_y_municipios():
    assert [m.nombre for m in geo.municipios_de_cp("30001")] == ["Murcia"]
    assert geo.municipios_de_cp("3001")[0].nombre == "Alacant"  # Excel quitó el cero
    assert not geo.cp_existe("28000") and not geo.cp_existe("99999") and not geo.cp_existe("abc")
    assert geo.provincia_por_cp("03501") == "Alicante"


def test_nombres_en_castellano_y_oficiales():
    assert geo.buscar_municipio("Alicante").ine == geo.buscar_municipio("Alacant").ine == "03014"
    assert geo.buscar_municipio("Elche").nombre == "Elx"
    assert geo.buscar_municipio("Valencia").nombre == "València"
    assert geo.buscar_municipio("Campello").nombre == geo.buscar_municipio("El Campello").nombre == "el Campello"
    assert geo.buscar_municipio("Villanueva") is None  # no existe con ese nombre exacto
    assert geo.buscar_municipio("") is None


def test_municipio_repetido_se_decide_por_provincia():
    # Hay un "Villanueva de la Fuente" solo, pero varios "Castrillo..."; uno repetido de verdad: "Moraleja".
    repetidos = [k for k, v in geo._tablas()[2].items() if len(v) > 1]
    assert repetidos  # existen nombres repetidos en España
    nombre = repetidos[0]
    municipios = geo._tablas()[2][nombre]
    assert geo.buscar_municipio(nombre) is None
    provincias = {m.provincia for m in municipios}
    if len(provincias) == len(municipios):
        assert geo.buscar_municipio(nombre, municipios[0].provincia) == municipios[0]


def test_ubicar_por_orden():
    exacta = {"precision": "exacta", "lat": 37.99, "lon": -1.13}
    assert geo.ubicar({}, exacta).precision == "exacta"
    web = geo.ubicar({"municipio": "Madrid"}, {"codigo_postal": "30800", "municipio": "Lorca", "precision": "municipio"})
    assert web.origen == "web" and "Lorca" in web.texto
    csv = geo.ubicar({"municipio": "Gandia", "provincia": "Valencia"})
    assert csv.origen == "csv" and csv.precision == "municipio"
    assert geo.ubicar({"codigo_postal": "3501"}).texto.startswith("centro de Benidorm")
    assert geo.ubicar({"municipio": "Narnia"}) is None
    assert geo.ubicar({}, {"precision": "exacta", "lat": 48.85, "lon": 2.35}) is None  # París: fuera de España


# --- texto --------------------------------------------------------------------------------------------

def test_direccion_en_texto():
    [d] = de_texto("Visítanos en C/ Mayor, 5 - 30001 Murcia. Tel. 968 000 000", "https://x/")
    assert (d.calle, d.codigo_postal, d.municipio, d.provincia) == ("C/ Mayor, 5", "30001", "Murcia", "Murcia")
    [d] = de_texto("Avenida Alfonso X el Sabio 3, 03501 Benidorm (Alicante)", "https://x/")
    assert d.calle == "Avenida Alfonso X el Sabio 3" and d.municipio == "Benidorm"
    [d] = de_texto("Oficinas: Plaza de España 1, 46001 Valencia", "https://x/")
    assert d.municipio == "València" and d.provincia == "Valencia"  # el nombre oficial del INE


def test_codigo_postal_etiquetado_sin_calle():
    [d] = de_texto("Estamos en Molina. C.P. 30500", "https://x/")
    assert d.calle is None and d.codigo_postal == "30500" and d.municipio == "Molina de Segura"


def test_numeros_que_no_son_direcciones():
    ctx = contexto(portada="falsos.html")
    assert extraer(ctx) is None
    assert de_texto("Pedido 30001 enviado", "https://x/") == []  # sin vía, sin municipio y sin "CP"
    assert de_texto("C/ Mayor 5, 99999 Nadie", "https://x/") == []  # no existe ese código


def test_municipio_que_no_es_del_codigo_postal():
    # 30001 es de Murcia: "Lorca" detrás no cuadra, así que el municipio es el del código.
    [d] = de_texto("C/ Mayor 5, 30001 Lorca", "https://x/")
    assert d.municipio == "Murcia"


# --- schema.org y mapas --------------------------------------------------------------------------------

def test_schema_con_coordenadas():
    d = extraer(contexto(portada="schema.html"))
    assert (d.calle, d.codigo_postal, d.municipio, d.provincia) == ("Calle Corredera 25", "30800", "Lorca", "Murcia")
    assert (d.lat, d.lon, d.precision, d.metodo, d.confianza) == (37.6772, -1.6996, "exacta", "schema", "alta")


def test_contacto_con_mapa_incrustado():
    d = extraer(contexto(contacto="contacto_mapa.html"))
    assert d.calle == "Avda. de la Libertad, 12, bajo" and d.codigo_postal == "30009" and d.municipio == "Murcia"
    assert (d.lat, d.lon, d.precision) == (37.9921, -1.1302, "exacta")
    assert d.url == "https://ejemplo.es/contacto/" and "google.com" in d.evidencia


def test_coordenadas_de_urls_de_mapas():
    assert coordenadas_de_url("https://www.google.com/maps/embed?pb=!1m18!2d-0.4810!3d38.3452!2m3") == (38.3452, -0.481)
    assert coordenadas_de_url("https://www.google.es/maps/place/X/@37.98,-1.13,17z/data=!3d37.9861!4d-1.1288") == \
        (37.9861, -1.1288)
    assert coordenadas_de_url("https://maps.google.com/?q=37.6,-0.98") == (37.6, -0.98)
    assert coordenadas_de_url("https://www.openstreetmap.org/?mlat=39.47&mlon=-0.37#map=17/39.47/-0.37") == (39.47, -0.37)
    assert coordenadas_de_url("https://maps.apple.com/?ll=36.84,-2.46&q=Almería") == (36.84, -2.46)
    assert coordenadas_de_url("https://www.google.com/search?q=37.6,-0.98") is None  # no es un mapa
    assert coordenadas_de_url("https://www.google.com/maps?q=0.0,0.0") is None
    assert coordenadas_de_url("https://www.google.com/maps/@48.85,2.35,12z") is None  # fuera de España
    assert texto_de_url("https://www.google.com/maps?q=Calle+Mayor+5,+30001+Murcia") == "Calle Mayor 5, 30001 Murcia"


def test_mapa_de_otra_ciudad_no_cuenta():
    html = ('<p>Calle Mayor 5, 30001 Murcia</p>'
            '<a href="https://www.google.com/maps/place/Madrid/@40.4168,-3.7038,12z">Sede central</a>')
    d = extraer(contexto(portada=html))
    assert d.municipio == "Murcia" and d.precision == "municipio"  # centro de Murcia, no Madrid
    assert (d.lat, d.lon) == (geo.buscar_municipio("Murcia").lat, geo.buscar_municipio("Murcia").lon)


def test_solo_coordenadas_da_el_municipio_cercano():
    html = '<iframe src="https://www.google.com/maps/embed?pb=!2d-1.1302!3d37.9921"></iframe>'
    d = extraer(contexto(portada=html))
    assert d.calle is None and d.precision == "exacta" and d.provincia == "Murcia"
    assert d.notas and "cercanía" in d.notas[0]


# --- minimización ----------------------------------------------------------------------------------------

def test_aviso_legal_de_autonomo_sin_calle():
    d = extraer(contexto(aviso_legal="aviso_autonomo.html"))
    assert d.calle is None and d.codigo_postal == "30800" and d.municipio == "Lorca"
    assert "Rosales" not in d.evidencia and "no es una sociedad" in d.notas[0]
    assert d.precision == "municipio"


def test_aviso_legal_de_autonomo_con_mapa_tampoco():
    html = (F / "aviso_autonomo.html").read_text(encoding="utf-8").replace(
        "</body>", '<iframe src="https://www.google.com/maps/embed?pb=!2d-1.6996!3d37.6772"></iframe>'
        '<a href="https://www.google.com/maps?q=Calle+Rosales+3,+30800+Lorca">Cómo llegar</a></body>')
    d = extraer(contexto(aviso_legal=html))
    assert d.calle is None and d.precision == "municipio" and "Rosales" not in (d.evidencia or "")


def test_aviso_legal_de_sociedad_con_calle():
    d = extraer(contexto(aviso_legal=(FIXTURES / "decisores" / "aviso_legal.html").read_text(encoding="utf-8")))
    assert d.calle == "Calle Mayor 1" and d.codigo_postal == "30001"


def test_la_de_contacto_manda_sobre_la_del_aviso_legal():
    d = extraer(contexto(contacto="contacto_mapa.html",
                         aviso_legal=(FIXTURES / "decisores" / "aviso_legal.html").read_text(encoding="utf-8")))
    assert d.calle.startswith("Avda. de la Libertad")


# --- base de datos, comando y provincia para la puntuación ----------------------------------------------

def test_pipeline_y_comando(con, tmp_path):
    with respx.mock(assert_all_called=False) as m:
        simular_web(m)
        lote = preparar(con, tmp_path)
        cache = Cache(con_carpeta(con))
        ejecutar_decisores(con, lote, nuevo_cliente(), cache)
    r = ejecutar_direcciones(con, lote, cache)
    assert (r.procesadas, r.con_direccion, r.con_calle) == (1, 1, 1)
    fila = con.execute("SELECT * FROM direcciones").fetchone()
    assert (fila["calle"], fila["codigo_postal"], fila["municipio"]) == ("Calle Mayor 1", "30001", "Murcia")
    assert fila["url_origen"].endswith("/aviso-legal/") and fila["obtenida_en"]
    # La provincia de la dirección cuenta para la zona del servicio si el CSV no la trae.
    [empresa] = cargar_empresas(con, lote)
    assert empresa.fila.get("provincia") is None and provincia_empresa(empresa) == "Murcia"
    # El comando no descarga nada y repite sin duplicar.
    resultado = runner.invoke(app, ["direcciones", "--lote", "l1"])
    assert resultado.exit_code == 0, resultado.output
    assert "1 con dirección" in resultado.output
    assert con.execute("SELECT COUNT(*) FROM direcciones").fetchone()[0] == 1


def test_guardar_y_borrar(con, tmp_path):
    csv = tmp_path / "e.csv"
    csv.write_text("web\nx.es\n", encoding="utf-8")
    from radar.importar import importar_csv

    importar_csv(con, csv, "mafix", "l1")
    empresa = con.execute("SELECT id FROM empresas").fetchone()[0]
    with con:
        guardar(con, empresa, Direccion("C/ A 1", "30001", "Murcia", "Murcia", 37.9, -1.1, "municipio"))
        guardar(con, empresa, Direccion("C/ B 2", "30001", "Murcia", "Murcia", 37.9, -1.1, "municipio"))
    assert con.execute("SELECT calle FROM direcciones").fetchall()[0][0] == "C/ B 2"
    with con:
        guardar(con, empresa, None)
    assert con.execute("SELECT COUNT(*) FROM direcciones").fetchone()[0] == 0


def test_coordenadas_de_la_lista():
    url = ("https://www.google.com/maps/place/X/data=!4m7!3m6!1s0xd6:0x29!8m2!3d37.9757126!4d-0.6839484!16s"
           "?authuser=0&hl=es")
    fila = {"extra_json": '{"csv_Google Maps URL": "%s"}' % url}
    assert geo.coordenadas_csv(fila) == (37.975713, -0.683948)
    u = geo.ubicar(fila)
    assert (u.precision, u.origen) == ("exacta", "csv") and "Torrevieja" in u.texto
    assert geo.coordenadas_csv({"extra_json": '{"Latitud": "38,3452", "Longitud": "-0,481"}'}) == (38.3452, -0.481)
    assert geo.coordenadas_csv({"extra_json": '{"lat": "48.85", "lon": "2.35"}'}) is None  # París
    mar = "https://www.google.com/maps/place/X/data=!3d35.67445!4d-6.8143"  # en el mar, frente a Marruecos
    assert geo.coordenadas_csv({"extra_json": json.dumps({"Google Maps URL": mar})}) is None
    assert geo.coordenadas_csv({"extra_json": '{"web": "https://www.google.com/maps/@37.6,-0.98,12z"}'}) is None
    # La de la web manda sobre la de la lista.
    assert geo.ubicar(fila, {"precision": "exacta", "lat": 37.99, "lon": -1.13}).origen == "web"


# --- la dirección de la ficha de Google Maps frente a la de la web (decisión del usuario, 2026-12-10) -----------

def _con_ficha_de_maps(con, empresa_id, direccion, lat, lon):
    with con:
        con.execute("INSERT INTO maps_negocios (id_maps, nombre, url, web, telefono, direccion, tipo, estado, lat, lon,"
                    " empresa_id, ficha_en, visto_en, creado_en) VALUES ('0x1:0x2', 'Casa', "
                    "'https://www.google.com/maps/place/C/data=!4m7!3m6!1s0x1:0x2', NULL, NULL, ?, NULL, 'abierto',"
                    " ?, ?, ?, '2026-12-10', '2026-12-10', '2026-12-10')", (direccion, lat, lon, empresa_id))


def test_gana_la_web_solo_si_la_de_maps_queda_fuera_de_la_zona():
    from radar.direcciones import gana_la_web

    valencia = {"codigo_postal": "46870", "provincia": "Valencia", "lat": 38.82, "lon": -0.60}
    madrid = Direccion(calle="Paseo de la Castellana 91", codigo_postal="28046", municipio="Madrid", provincia="Madrid")
    murcia = Direccion(calle="Calle Mayor 1", codigo_postal="30001", municipio="Murcia", provincia="Murcia")
    zona = {3, 30, 46}  # Alicante, Murcia y Valencia
    assert not gana_la_web(valencia, madrid, zona)  # la franquicia pone su central de Madrid: se queda Maps
    assert not gana_la_web(valencia, murcia, zona)  # las dos en la zona: se queda la del local de Maps
    assert gana_la_web({"codigo_postal": "28046"}, murcia, zona)  # Maps fuera y la web dentro: la web
    assert not gana_la_web({"codigo_postal": "28046"}, madrid, zona)  # las dos fuera: Maps
    assert not gana_la_web({"codigo_postal": "28046"}, murcia, set())  # sin zona en la ficha: Maps
    # Sin código postal ni provincia, la provincia sale de las coordenadas.
    assert not gana_la_web({"lat": 38.82, "lon": -0.60}, madrid, zona)


def test_la_web_no_pisa_la_direccion_de_maps_de_la_zona(con, tmp_path, monkeypatch):
    import radar.direcciones as direcciones

    with respx.mock(assert_all_called=False) as m:
        simular_web(m)
        lote = preparar(con, tmp_path)
        cache = Cache(con_carpeta(con))
        ejecutar_decisores(con, lote, nuevo_cliente(), cache)
    empresa = con.execute("SELECT id FROM empresas").fetchone()[0]
    # La ficha de Maps del local está en Agullent (Valencia); la web pone Murcia. La zona del cliente: Valencia.
    _con_ficha_de_maps(con, empresa, "4,2(51)", 38.8217, -0.6011)  # la valoración que se colaba
    monkeypatch.setattr(direcciones, "zona_del_lote", lambda _con, _lote: {46})
    r = ejecutar_direcciones(con, lote, cache)
    fila = con.execute("SELECT * FROM direcciones WHERE empresa_id = ?", (empresa,)).fetchone()
    assert fila["metodo"] == "maps" and fila["provincia"] == "Valencia" and r.de_maps == 1
    assert fila["evidencia"] == "su ficha de Google Maps: sus coordenadas"
    # Si la zona es la de la web (Murcia), gana la web.
    monkeypatch.setattr(direcciones, "zona_del_lote", lambda _con, _lote: {30})
    ejecutar_direcciones(con, lote, cache)
    fila = con.execute("SELECT * FROM direcciones WHERE empresa_id = ?", (empresa,)).fetchone()
    assert fila["metodo"] != "maps" and fila["municipio"] == "Murcia"
    # Y al volver a la zona de Maps, vuelve la de su ficha aunque la web la hubiera sustituido.
    monkeypatch.setattr(direcciones, "zona_del_lote", lambda _con, _lote: {46})
    ejecutar_direcciones(con, lote, cache)
    assert con.execute("SELECT metodo FROM direcciones WHERE empresa_id = ?", (empresa,)).fetchone()[0] == "maps"
