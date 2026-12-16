"""Emails en los resultados del buscador (`radar buscar-emails`). Datos inventados y SerpApi simulado: sin internet."""

import httpx
import respx

from radar.buscar_emails import (EmpresaSinEmail, consulta_de, ejecutar, emails_de_resultados, genericos_sin_dominio,
                                 por_buscar)
from radar.decisores import genericos_sin_web
from radar.fuentes.serpapi import SerpApi
from radar.importar import importar_csv

CSV = ("nombre;web;municipio;telefono\n"
       "Inmobiliaria Fresneda;;Molina de Segura;968 123 456\n"
       "Casas Lunamar;;Murcia;\n"
       "Pisos Ejemplo;pisos-ejemplo.es;Murcia;968 000 111\n"
       "Ya Tiene Email;tiene-ejemplo.es;Murcia;\n")


def preparar(con, tmp_path):
    ruta = tmp_path / "maps.csv"
    ruta.write_text(CSV, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'bloqueada_antibots' WHERE dominio = 'pisos-ejemplo.es'")
        con.execute("INSERT INTO emails (empresa_id, email, tipo, origen) SELECT id, 'info@tiene-ejemplo.es',"
                    " 'generico', 'publicado' FROM empresas WHERE dominio = 'tiene-ejemplo.es'")
    return lote_id


def test_consulta_por_dominio_telefono_o_nombre():
    assert consulta_de(EmpresaSinEmail(1, "Bar", "Murcia", "968 123 456", "bar-ejemplo.es")) == (
        "dominio", '"@bar-ejemplo.es"')
    assert consulta_de(EmpresaSinEmail(1, "Bar", "Murcia", "+34 968 123 456", None)) == (
        "telefono", '"968123456" OR "968 12 34 56" OR "968 123 456"')
    # El teléfono de un agente individual es el de una persona: se busca por el nombre.
    assert consulta_de(EmpresaSinEmail(1, "Ana Gil Inmobiliaria", "Murcia", "600 111 222", None, agente=True)) == (
        "nombre", '"Ana Gil Inmobiliaria" Murcia email')


def test_solo_los_emails_suyos():
    sin_web = EmpresaSinEmail(1, "Inmobiliaria Fresneda", "Molina", "968123456", None)
    enlaces = [{"link": "https://www.facebook.com/fresneda", "title": "Fresneda",
                "snippet": "Escríbenos a info@fresnedainmo.es o fresneda.casas@gmail.com"},
               {"link": "https://directorio-ejemplo.es/x", "title": "Inmobiliarias de Molina",
                "snippet": "Contacto: otra@agencia-ejemplo.es, lopd@fresnedainmo.es, info@fresnedainmo.es"}]
    assert emails_de_resultados(enlaces, sin_web, "telefono") == [
        ("info@fresnedainmo.es", "https://www.facebook.com/fresneda"),
        ("fresneda.casas@gmail.com", "https://www.facebook.com/fresneda")]
    sole = EmpresaSinEmail(3, "Sole Homes", "Murcia", None, None)
    assert [m for m, _u in emails_de_resultados([{"snippet": "consolestudio@gmail.com sole.homes@gmail.com"}], sole,
                                                "nombre")] == ["sole.homes@gmail.com"]
    # «Inmobiliaria» sola no hace suyo un email.
    assert emails_de_resultados([{"snippet": "inmobiliaria@gmail.com"}], sin_web, "telefono") == []
    con_web = EmpresaSinEmail(2, "Pisos Ejemplo", "Murcia", None, "pisos-ejemplo.es")
    assert emails_de_resultados([{"snippet": "ventas@pisos-ejemplo.es y pisosejemplo@gmail.com"}], con_web,
                                "dominio") == [("ventas@pisos-ejemplo.es", None)]


@respx.mock
def test_busca_guarda_y_da_genericos(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    empresas = por_buscar(con, lote_id)
    assert [e.nombre for e in empresas] == ["Inmobiliaria Fresneda", "Casas Lunamar", "Pisos Ejemplo"]
    respuestas = {
        '"968123456" OR "968 12 34 56" OR "968 123 456"': [
            {"link": "https://www.facebook.com/fresneda", "title": "Fresneda", "snippet": "info@fresnedainmo.es"}],
        '"Casas Lunamar" Murcia email': [],
        '"@pisos-ejemplo.es"': [{"link": "https://guia-ejemplo.es/p", "title": "Pisos",
                                  "snippet": "Email: oficina@pisos-ejemplo.es"}]}
    busqueda = respx.get("https://serpapi.com/search").mock(side_effect=lambda r: httpx.Response(
        200, json={"organic_results": respuestas[r.url.params["q"]]}))
    api = SerpApi("clave-de-prueba", esperar=lambda _s: None)
    r = ejecutar(con, lote_id, empresas, api, max_creditos=10)
    assert (r.consultas, r.creditos, r.con_email, r.webs_propuestas) == (3, 3.0, 2, 1)
    assert r.por_metodo == {"telefono": 1, "nombre": 1, "dominio": 1}
    assert len(busqueda.calls) == 3 and por_buscar(con, lote_id) == []  # no se repite
    # El dominio de su email se propone como su web (se comprueba sola con buscar-web).
    assert [tuple(f) for f in con.execute("SELECT dominio, resultado FROM webs_buscadas")] == [
        ("fresnedainmo.es", "por_confirmar")]
    # Genéricos: la empresa sin web lo recibe ya; la de web que no se puede leer, como con la columna Email del CSV.
    assert genericos_sin_dominio(con, lote_id) == 1 and genericos_sin_web(con, lote_id) == 1
    filas = dict(con.execute("SELECT email, fuente FROM emails WHERE fuente = 'buscador'").fetchall())
    assert filas == {"info@fresnedainmo.es": "buscador", "oficina@pisos-ejemplo.es": "buscador"}
    assert con.execute("SELECT SUM(cantidad) FROM creditos WHERE verificador = 'serpapi'").fetchone()[0] == 3


@respx.mock
def test_para_en_el_limite(con, tmp_path):
    lote_id = preparar(con, tmp_path)
    respx.get("https://serpapi.com/search").respond(200, json={"organic_results": []})
    r = ejecutar(con, lote_id, por_buscar(con, lote_id), SerpApi("x", esperar=lambda _s: None), max_creditos=1)
    assert (r.consultas, r.sin_hacer) == (1, 2) and "límite" in r.parada
