"""Fase 7: panel local. Sin internet: TestClient llama a la app en memoria.

Criterio de la fase: recorrer un lote, filtrar por señal y grupo, ver la evidencia de cada dato,
añadir una exclusión y una revisión manual, y exportar.
"""

import pytest
from fastapi.testclient import TestClient
from test_fase6 import CASOS, lote  # noqa: F401  (fixture con 12 empresas de prueba)

from radar.db import ahora
from radar.panel.app import COOKIE, crear_app
from radar.senales.catalogo import Observacion
from radar.senales.ejecucion import guardar_observacion

TOKEN = "token-de-prueba"
BASE = "http://127.0.0.1:8765"


@pytest.fixture
def cliente(lote):  # noqa: F811
    c = TestClient(crear_app(TOKEN), base_url=BASE)
    r = c.get(f"/?t={TOKEN}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    return c


def _id(con, dominio):
    return con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]


def _empresas_en(html: str) -> set[str]:
    return {d for d in list(CASOS) if f">{d}" in html}


# --- Seguridad -------------------------------------------------------------------------------------

def test_sin_token_no_se_entra(lote):  # noqa: F811
    c = TestClient(crear_app(TOKEN), base_url=BASE)
    assert c.get("/").status_code == 403
    assert c.get("/?t=otro").status_code == 403
    assert c.get("/lotes/1").status_code == 403
    assert c.get("/static/radar.css").status_code == 403


def test_el_token_pasa_a_una_cookie_y_sale_de_la_url(lote):  # noqa: F811
    c = TestClient(crear_app(TOKEN), base_url=BASE)
    r = c.get(f"/lotes/{lote}?grupo=A&t={TOKEN}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/lotes/{lote}?grupo=A"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=") and "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()
    assert c.get(f"/lotes/{lote}").status_code == 200


def test_otro_host_u_otro_origen_no_entran(cliente):
    assert cliente.get("/", headers={"host": "evil.example"}).status_code == 400
    r = cliente.post("/exclusiones", data={"tipo": "dominio", "valor": "x.es"},
                     headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    assert cliente.get("/").headers["x-frame-options"] == "DENY"
    # "Origin: null" (iframe aislado de otra web en 127.0.0.1) tampoco entra.
    assert cliente.post("/exclusiones", data={"tipo": "dominio", "valor": "x.es"},
                        headers={"origin": "null"}).status_code == 403


def test_los_formularios_del_panel_llevan_su_origen(cliente):
    # Con "no-referrer" el navegador manda "Origin: null" en los formularios del propio panel y se rechazan
    # (lo vio la prueba en el navegador). Con "same-origin" llevan su origen y a otras webs no va nada.
    assert cliente.get("/").headers["referrer-policy"] == "same-origin"
    r = cliente.post("/exclusiones", data={"tipo": "dominio", "valor": "x.es"}, headers={"origin": BASE})
    assert r.status_code == 200 and "Exclusión añadida" in r.text


# --- 1 y 2. Lotes y empresas -------------------------------------------------------------------------

def test_lotes(cliente, lote):  # noqa: F811
    html = cliente.get("/").text
    assert "l1" in html and f'href="/lotes/{lote}"' in html and "prueba" in html


def test_recorrer_y_filtrar_un_lote(cliente, lote):  # noqa: F811
    html = cliente.get(f"/lotes/{lote}").text
    assert _empresas_en(html) == set(CASOS)
    assert "Anuncios" in html or "Meta" in html  # etiqueta de la señal clave
    assert _empresas_en(cliente.get(f"/lotes/{lote}?grupo=A").text) == {"a.es", "l.es"}
    con_meta = _empresas_en(cliente.get(f"/lotes/{lote}?senal=RUNNING_META_ADS").text)
    assert con_meta == {"a.es", "d.es", "e.es", "f.es", "g.es", "h.es", "j.es", "k.es"}
    assert _empresas_en(cliente.get(f"/lotes/{lote}?senal=RUNNING_META_ADS&grupo=C").text) == {"d.es", "e.es"}
    assert _empresas_en(cliente.get(f"/lotes/{lote}?email=sin_verificar").text) == {"d.es", "k.es"}  # d: genérico
    assert _empresas_en(cliente.get(f"/lotes/{lote}?municipio=Madrid").text) == {"j.es"}
    assert _empresas_en(cliente.get(f"/lotes/{lote}?senal=revision_manual:redes_abandonadas").text) == {"l.es"}


def test_lote_que_no_existe(cliente):
    r = cliente.get("/lotes/999")
    assert r.status_code == 404 and "No existe ese lote" in r.text


# --- 3. Ficha de empresa ----------------------------------------------------------------------------

def test_ficha_con_evidencia_origen_y_fecha(cliente, con, lote):  # noqa: F811
    a = _id(con, "a.es")
    with con:
        guardar_observacion(con, a, "SIN_VIDEO", Observacion(True, "sin vídeo en portada", "https://a.es/", "alta"),
                            False)
        guardar_observacion(con, a, "BLOG_STALE", Observacion(True, "<script>alert(1)</script>",
                                                              "javascript:alert(1)", "media"), False)
    html = cliente.get(f"/empresas/{a}?lote={lote}").text
    assert "evidencia de RUNNING_META_ADS" in html and "sin vídeo en portada" in html
    assert 'href="https://a.es/"' in html
    assert "javascript:alert" not in html.replace(">javascript:alert(1)<", "")  # se ve, pero no es un enlace
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert "Ana Gil Ruiz" in html and "ana@a.es" in html and "verificado" in html
    assert "Historial de señales" in html


def test_empresa_que_no_existe(cliente):
    assert cliente.get("/empresas/999").status_code == 404


# --- Revisión manual y exclusiones ------------------------------------------------------------------

def test_revision_manual_cambia_el_grupo(cliente, con, lote):  # noqa: F811
    c = _id(con, "c.es")
    assert "grupo-C" in cliente.get(f"/empresas/{c}?lote={lote}").text
    r = cliente.post(f"/empresas/{c}/revision", data={"lote": str(lote), "campo": "redes_abandonadas",
                                                      "valor": "sí", "nota": "último post de 2022"})
    assert r.status_code == 200 and "Revisión guardada" in r.text
    assert "grupo-A" in r.text and "último post de 2022" in r.text
    fila = con.execute("SELECT valor, autor FROM revisiones_manuales WHERE empresa_id = ?", (c,)).fetchone()
    assert tuple(fila) == ("sí", "panel")
    r = cliente.post(f"/empresas/{c}/revision", data={"campo": "otro_campo", "valor": "sí"})
    assert "Campo de revisión no válido" in r.text


def test_anadir_exclusion_descarta_la_empresa(cliente, con, lote):  # noqa: F811
    r = cliente.post("/exclusiones", data={"tipo": "dominio", "valor": "https://www.a.es/", "motivo": "cliente"})
    assert r.status_code == 200 and "Exclusión añadida" in r.text and "a.es" in r.text
    assert con.execute("SELECT origen FROM exclusiones WHERE valor = 'a.es'").fetchone()[0] == "panel"
    assert "a.es" not in _empresas_en(cliente.get(f"/lotes/{lote}?grupo=A").text)
    assert "Ya estaba" in cliente.post("/exclusiones", data={"tipo": "dominio", "valor": "a.es"}).text
    assert "no es un email válido" in cliente.post("/exclusiones", data={"tipo": "email", "valor": "nada"}).text


def test_excluir_desde_la_ficha_vuelve_a_la_ficha(cliente, con, lote):  # noqa: F811
    b = _id(con, "b.es")
    r = cliente.post("/exclusiones", data={"tipo": "email", "valor": "bea@b.es", "volver": f"/empresas/{b}?lote={lote}"})
    assert r.url.path == f"/empresas/{b}" and "Exclusión añadida" in r.text
    r = cliente.post("/exclusiones", data={"tipo": "email", "valor": "x@x.es", "volver": "//evil.example/"},
                     follow_redirects=False)
    assert r.headers["location"].startswith("/exclusiones?")


def test_importar_y_buscar_exclusiones(cliente, con):
    texto = "tipo;valor;motivo\ndominio;uno.es;competidor\nemail;dos@dos.es;baja\nfax;3;mal\n"
    r = cliente.post("/exclusiones/importar", data={"csv": texto})
    assert "Importadas 2 exclusiones nuevas" in r.text and "1 filas no válidas" in r.text
    html = cliente.get("/exclusiones?buscar=compet").text
    assert "uno.es" in html and "dos@dos.es" not in html


# --- 5 y 6. Créditos y exportar ---------------------------------------------------------------------

def test_creditos(cliente, con, lote):  # noqa: F811
    with con:
        con.executemany("INSERT INTO creditos (verificador, email_id, cantidad, lote_id, gastado_en) VALUES (?, NULL, 1, ?, ?)",
                        [("reoon", lote, ahora()), ("reoon", lote, ahora()), ("zerobounce", lote, ahora())])
    html = cliente.get("/creditos").text
    assert "3 créditos gastados" in html and "reoon" in html and "zerobounce" in html and "l1" in html


def test_exportar_y_descargar(cliente, lote, tmp_path):  # noqa: F811
    assert "Todavía no hay archivos" in cliente.get("/exportar").text
    r = cliente.post(f"/lotes/{lote}/exportar", data={})
    assert "smartlead.csv con 3 contactos" in r.text
    assert (tmp_path / "exportaciones" / "l1" / "smartlead.csv").is_file()
    descarga = cliente.get(f"/lotes/{lote}/archivos/smartlead.csv")
    assert descarga.status_code == 200 and "ana@a.es" in descarga.text
    r = cliente.post(f"/lotes/{lote}/exportar", data={})
    assert "smartlead.csv con 0 contactos" in r.text and "no se repiten" in r.text
    assert "smartlead.csv con 3 contactos" in cliente.post(f"/lotes/{lote}/exportar", data={"repetir": "1"}).text


def test_no_se_descarga_fuera_de_la_carpeta(cliente, lote, tmp_path):  # noqa: F811
    (tmp_path / "secreto.csv").write_text("x", encoding="utf-8")
    cliente.post(f"/lotes/{lote}/exportar", data={})
    for archivo in ("..%2F..%2Fsecreto.csv", "..%5C..%5Csecreto.csv", "radar.db", "nada.csv"):
        assert cliente.get(f"/lotes/{lote}/archivos/{archivo}").status_code == 404


# --- Hallazgos de la revisión --------------------------------------------------------------------

def test_otra_web_local_en_otro_puerto_no_envia_formularios(cliente):
    datos_form = {"tipo": "dominio", "valor": "x.es"}
    assert cliente.post("/exclusiones", data=datos_form, headers={"origin": "http://127.0.0.1:3000"}).status_code == 403
    assert cliente.post("/exclusiones", data=datos_form, headers={"origin": "http://localhost:8765"}).status_code == 403
    r = cliente.post("/exclusiones", data=datos_form, headers={"origin": BASE})
    assert r.status_code == 200 and "Exclusión añadida" in r.text


def test_formulario_demasiado_grande(cliente):
    r = cliente.post("/exclusiones", content=b"x", headers={"content-length": str(3 * 1024 * 1024),
                                                             "content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 400 and "demasiado grande" in r.text


def test_parametro_lote_raro_no_rompe_la_ficha(cliente, con, lote):  # noqa: F811
    assert cliente.get(f"/empresas/{_id(con, 'a.es')}?lote=abc").status_code == 200


def test_cargar_solo_algunas_empresas(con, lote):  # noqa: F811
    from radar.puntuacion import cargar_empresas

    a = _id(con, "a.es")
    assert [e.id for e in cargar_empresas(con, lote, [a])] == [a]
    assert cargar_empresas(con, lote, []) == []
    assert len(cargar_empresas(con, lote)) == len(CASOS) + 1
