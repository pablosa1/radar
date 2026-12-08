"""Otras fuentes de personas que deciden (docs/03, apartado 1b): la columna de decisor del CSV, el BORME
vía LibreBOR y la búsqueda por dominio de Hunter. Sin internet ni créditos: webs y APIs simuladas con respx.
"""

import httpx
import pytest
import respx
from typer.testing import CliRunner

from radar.cli import app
from radar.config import cargar_ficha
from radar.decisores import ejecutar_decisores, reprocesar
from radar.descarga.cache import Cache
from radar.exclusion import anadir
from radar.fuentes.borme import candidatos_borme, cargo_de, clave_razon, elegir_empresa, es_mercantil
from radar.fuentes.cliente import ClaveNoValida, SinCreditos
from radar.fuentes.ejecucion import candidatos_hunter, ejecutar
from radar.fuentes.ejecucion import preparar as plan_de
from radar.fuentes.hunter import HunterDominio, ResultadoDominio
from radar.fuentes.librebor import EmpresaBorme, LibreBOR
from radar.importar import importar_csv
from radar.nombres import (analizar_nombre, misma_persona, nombre_borme, nombre_de_partes, nombre_de_persona,
                           nombre_desde_registro)
from radar.olvidar import olvidar
from radar.perfil import ejecutar_perfil, empresas_pendientes
from radar.senales.ejecucion import ejecutar_senales

from test_decisores import con_carpeta
from test_perfil import nuevo_cliente

runner = CliRunner()
D = "clinica-sonrisa.es"
BASE = f"https://{D}"
NIF = "B87654321"
LIBREBOR = "https://api.librebor.me/v2"
SANDBOX = "https://sandbox-api.librebor.me/v2"
HUNTER = "https://api.hunter.io/v2"
HTML = {"content-type": "text/html; charset=utf-8"}
PORTADA = """<!DOCTYPE html><html lang="es"><head><title>Clínica dental Sonrisa en Murcia</title></head>
<body><h1>Clínica dental Sonrisa</h1><p>Escríbenos a info@clinica-sonrisa.es</p>
<a href="/aviso-legal/">Aviso legal</a></body></html>"""
AVISO = """<!DOCTYPE html><html lang="es"><head><title>Aviso legal</title></head><body>
<p>Titular: CLINICA SONRISA, S.L., con CIF B87654321 y domicilio en Gran Vía 1, 30004 Murcia.</p></body></html>"""
AVISO_SIN_CIF = AVISO.replace(", con CIF B87654321", "")

EMPRESA = {"company": {
    "name": "Clinica Sonrisa SL", "slug": "clinica-sonrisa", "nif": NIF, "status": "active", "province": "Murcia",
    "active_positions": [
        {"name_person": "Lucía Gómez Sanz", "slug_person": "gomez-sanz-lucia", "role": "Apoderado",
         "date_from": "2020-01-01", "date_to": None, "type": "Person"},
        {"name_person": "Pedro Martínez Ruiz", "slug_person": "martinez-ruiz-pedro", "role": "Adm. Unico",
         "date_from": "2019-03-02", "date_to": None, "type": "Person"},
        {"name_person": "Inversiones Sonrisa SL", "slug_person": "inversiones-sonrisa", "role": "Socio Unico",
         "type": "Company"},
    ]}}
DOMINIO = {"data": {"domain": D, "pattern": "{first}.{last}", "organization": "Clínica Sonrisa", "emails": [
    {"value": "pedro.martinez@clinica-sonrisa.es", "type": "personal", "confidence": 94, "first_name": "Pedro",
     "last_name": "Martínez", "position": "Director médico", "seniority": "executive", "decision_maker": True,
     "provenance": "found", "phone_number": "600000000", "linkedin": "https://www.linkedin.com/in/pedro",
     "sources": [{"domain": "linkedin.com", "uri": "https://www.linkedin.com/in/pedro"},
                 {"domain": D, "uri": f"{BASE}/equipo/"}]},
    {"value": "ana.lopez@clinica-sonrisa.es", "type": "personal", "confidence": 80, "first_name": "Ana",
     "last_name": "López", "position": "Higienista", "seniority": "junior", "decision_maker": False,
     "provenance": "found", "sources": []},
]}, "meta": {"results": 2}}


def simular_web(m, dominio=D, aviso=AVISO, portada=PORTADA):
    base = f"https://{dominio}"
    m.get(f"{base}/robots.txt").respond(200, text="User-agent: *\nAllow: /\n")
    m.get(f"{base}/").respond(200, text=portada.replace(D, dominio), headers=HTML)
    m.get(f"{base}/sitemap.xml").respond(404)
    m.get(f"{base}/aviso-legal/").respond(200, text=aviso, headers=HTML)
    for ruta in ("/quienes-somos/", "/contacto/", "/politica-de-privacidad/"):
        m.get(f"{base}{ruta}").respond(404)


def montar(con, tmp_path, filas=f"web\n{D}\n", lote="l1"):
    """Importa, perfila, señales y decisores (todo simulado): empresas sin persona en la web."""
    csv = tmp_path / "e.csv"
    csv.write_text(filas, encoding="utf-8")
    importar_csv(con, csv, "mafix", lote)
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = ?", (lote,)).fetchone()[0]
    cache = Cache(con_carpeta(con))
    ejecutar_perfil(con, lote_id, empresas_pendientes(con, lote_id).empresas, nuevo_cliente(), cache, con_gtm=False)
    ejecutar_senales(con, lote_id, cache)
    ejecutar_decisores(con, lote_id, nuevo_cliente(), cache)
    return lote_id


def personas(con):
    return con.execute("SELECT * FROM personas ORDER BY prioridad_cargo, id").fetchall()


def emails(con):
    return {f["email"]: f for f in con.execute("SELECT * FROM emails")}


def librebor(**opciones):
    return LibreBOR("LB-prueba", "sk_prueba", esperar=lambda _s: None, **opciones)


def hunter():
    return HunterDominio("clave-prueba", esperar=lambda _s: None)


FICHA = cargar_ficha("mafix")


# --- Nombres -----------------------------------------------------------------------------------

def test_nombres_como_en_los_registros():
    n = nombre_desde_registro("GARCÍA LÓPEZ JUAN CARLOS")
    assert (n.completo, n.nombre, n.apellido1, n.apellido2) == ("Juan Carlos García López", "Juan Carlos", "García",
                                                                 "López")
    assert nombre_desde_registro("Martínez Pérez, Mª Carmen").nombre == "María Carmen"
    assert nombre_desde_registro("DE LA CRUZ GARCIA JUAN").apellido1 == "de la Cruz"
    assert nombre_desde_registro("LOPEZ RUIZ FCO. JAVIER").nombre == "Francisco Javier"
    assert nombre_desde_registro("INVERSIONES GARCIA SL") is None


def test_nombre_del_borme_con_el_slug():
    # El slug lleva los apellidos delante: así se sabe dónde acaba el nombre de pila.
    n = nombre_borme("Beatriz Corredor Sierra", "corredor-sierra-beatriz")
    assert (n.nombre, n.apellido1, n.apellido2) == ("Beatriz", "Corredor", "Sierra")
    n = nombre_borme("Rodrigo de Rato Figaredo", "de-rato-figaredo-rodrigo")
    assert (n.nombre, n.apellido1, n.apellido2) == ("Rodrigo", "de Rato", "Figaredo")
    n = nombre_borme("CORREDOR SIERRA BEATRIZ", "corredor-sierra-beatriz")
    assert n.completo == "Beatriz Corredor Sierra"
    assert nombre_borme("Juan Pérez", None).nombre == "Juan"  # sin slug: el orden que da un nombre de pila


def test_nombre_de_una_columna_o_de_hunter():
    assert nombre_de_persona("Juan García López").nombre == "Juan"
    assert nombre_de_persona("GARCÍA LÓPEZ, JUAN").completo == "Juan García López"
    assert nombre_de_persona("Recepción General") is None
    assert nombre_de_persona("968 123 456") is None and nombre_de_persona("info@x.es") is None
    assert nombre_de_partes("ciaran", "lee").completo == "Ciaran Lee"
    assert nombre_de_partes("Pedro", "") is None


def test_misma_persona_con_o_sin_segundo_apellido():
    assert misma_persona(analizar_nombre("Juan García"), analizar_nombre("Juan García López"))
    assert not misma_persona(analizar_nombre("Juan García Ruiz"), analizar_nombre("Juan García López"))
    assert not misma_persona(analizar_nombre("Ana García"), analizar_nombre("Juan García"))


# --- BORME: cargos y nombres de sociedad ----------------------------------------------------------

def test_cargos_del_borme_que_deciden():
    assert cargo_de("Adm. Unico") == ("administrador único", 0)
    assert cargo_de("ADM.SOLIDAR.")[0] == "administrador solidario"
    assert cargo_de("ADM. MANCOM.")[0] == "administrador mancomunado"
    assert cargo_de("CONS.DEL.MANC")[0] == "consejero delegado"
    assert cargo_de("Presidente")[0] == "presidente"
    assert cargo_de("Socio Único")[0] == "socio único"
    for rol in ("Apoderado", "ADM.CONCUR", "ADM.SUPLENTE", "ADM.PROV.SOL", "Liquidador", "Vicepresid.",
                "Secretario", "Auditor", "Consejero", ""):
        assert cargo_de(rol) is None, rol


def test_candidatos_del_borme():
    empresa = EmpresaBorme("Clinica Sonrisa SL", "clinica-sonrisa", NIF, "active",
                           EMPRESA["company"]["active_positions"])
    candidatos = candidatos_borme(empresa)
    assert [(c["nombre"].completo, c["cargo"]) for c in candidatos] == [("Pedro Martínez Ruiz", "administrador único")]
    assert "desde 2019-03-02" in candidatos[0]["detalle"]  # ni el apoderado ni la sociedad socia


def test_razon_social_mercantil_y_eleccion_por_nombre():
    assert es_mercantil("CLINICA SONRISA, S.L.") and es_mercantil("Bar Pepe SLU") and es_mercantil("X Sociedad Anónima")
    assert not es_mercantil("Hermanos López C.B.") and not es_mercantil("Taller S.COOP.")
    assert clave_razon("Clínica Dental Sonrisa, S.L.U.") == "clinica dental sonrisa"
    resultados = [{"name": "Clinica Sonrisa SL", "slug": "a", "province": "Murcia", "status": "active"},
                  {"name": "Clinica Sonrisa SL", "slug": "b", "province": "Madrid", "status": "active"},
                  {"name": "Clinica Sonrisa Dental SL", "slug": "c", "province": "Murcia", "status": "active"}]
    assert elegir_empresa(resultados, "CLINICA SONRISA, S.L.", "Murcia")[0] == "a"
    assert elegir_empresa(resultados, "CLINICA SONRISA, S.L.", None)[0] is None  # dos iguales: no se adivina
    assert elegir_empresa(resultados, "Otra SL", "Murcia")[0] is None


# --- Clientes de las APIs ----------------------------------------------------------------------

@respx.mock
def test_librebor_por_nif_creditos_y_errores():
    ruta = respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    respx.get(f"{LIBREBOR}/company/by-nif/B00000000/").respond(404, json={"error": {"code": "NOT_FOUND"}})
    respx.get(f"{LIBREBOR}/company/by-nif/X1/").respond(400, json={"error": {"code": "INVALID_NIF"}})
    c = librebor()
    empresa, creditos = c.empresa_por_nif(NIF)
    assert empresa.nombre == "Clinica Sonrisa SL" and len(empresa.cargos) == 3 and creditos == 1.0
    assert ruta.calls[0].request.headers["authorization"].startswith("Basic ")
    assert c.empresa_por_nif("B00000000") == (None, 0.0)  # no existe: no cobra
    assert c.empresa_por_nif("X1") == (None, 0.0)


@respx.mock
def test_librebor_espera_si_pide_esperar_y_avisa_de_credenciales_malas():
    esperas = []
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").mock(side_effect=[
        httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json=EMPRESA)])
    c = LibreBOR("LB", "sk", esperar=esperas.append)
    assert c.empresa_por_nif(NIF)[0] is not None and esperas == [7]
    respx.get(f"{LIBREBOR}/balance/").respond(401)
    with pytest.raises(ClaveNoValida):
        c.saldo()


@respx.mock
def test_librebor_busqueda_gratis_o_de_pago_y_saldo():
    respx.get(f"{LIBREBOR}/company/search/", params={"query": "sonrisa"}).respond(
        200, json={"companies": [{"name": "Clinica Sonrisa SL", "slug": "clinica-sonrisa"}], "total_results": 1})
    respx.get(f"{LIBREBOR}/company/search/", params={"query": "clinica"}).respond(
        200, json={"companies": [], "total_results": 150})
    respx.get(f"{LIBREBOR}/balance/").respond(200, json={"api": {"balance": 12, "subscription": {
        "requests_current_period": 50, "requests_included": 300}}})
    c = librebor()
    assert c.buscar("sonrisa") == ([{"name": "Clinica Sonrisa SL", "slug": "clinica-sonrisa"}], 0.0)
    assert c.buscar("clinica")[1] == 1.0  # 100 resultados o más: cobra
    s = c.saldo()
    assert (s.balance, s.usadas, s.incluidas) == (12, 50, 300)


@respx.mock
def test_hunter_busqueda_por_dominio():
    ruta = respx.get(f"{HUNTER}/domain-search").respond(200, json=DOMINIO, headers={"X-Credits-Used": "1"})
    r = hunter().buscar(D)
    assert [e["value"] for e in r.emails] == ["pedro.martinez@clinica-sonrisa.es", "ana.lopez@clinica-sonrisa.es"]
    assert r.formato == "nombre.apellido1" and r.creditos == 1.0
    peticion = ruta.calls[0].request
    assert peticion.headers["x-api-key"] == "clave-prueba" and "api_key" not in str(peticion.url)
    assert peticion.url.params["type"] == "personal"


@respx.mock
def test_hunter_sin_cupo_clave_mala_y_saldo():
    respx.get(f"{HUNTER}/domain-search").mock(side_effect=[httpx.Response(429), httpx.Response(401)])
    with pytest.raises(SinCreditos):
        hunter().buscar(D)
    with pytest.raises(ClaveNoValida):
        hunter().buscar(D)
    respx.get(f"{HUNTER}/account").respond(200, json={"data": {
        "first_name": "X", "email": "titular@ejemplo.es",
        "requests": {"searches": {"used": 5, "available": 50, "remaining": 45}}}})
    assert hunter().saldo() == 45


def test_de_hunter_solo_quien_decide_y_nunca_una_red_social():
    resultado = ResultadoDominio(DOMINIO["data"]["emails"], "nombre.apellido1", 1.0)
    candidatos = candidatos_hunter(resultado, D, FICHA, lambda _e: False)
    assert [(c["nombre"].completo, c["cargo"], c["email"]) for c in candidatos] == [
        ("Pedro Martínez", "Director médico", "pedro.martinez@clinica-sonrisa.es")]  # la higienista no decide
    assert candidatos[0]["url"] == f"{BASE}/equipo/"  # no la de LinkedIn
    assert candidatos_hunter(resultado, D, FICHA, lambda e: e.startswith("pedro")) == []  # excluido
    inferido = [dict(DOMINIO["data"]["emails"][0], provenance="inferred")]
    assert candidatos_hunter(ResultadoDominio(inferido), D, FICHA, lambda _e: False)[0]["email"] is None


# --- 1. Columna de decisor del CSV ----------------------------------------------------------------

def test_csv_con_decisor_va_a_candidatos_y_no_a_las_columnas(con, tmp_path):
    csv = tmp_path / "e.csv"
    csv.write_text("web;decisor;cargo;notas\nuno.es;MARTÍNEZ RUIZ, PEDRO;Gerente;vip\ndos.es;Recepción;;\n"
                   "tres.es;Ana López / Luis Gil;;\n", encoding="utf-8")
    r = importar_csv(con, csv, "mafix", "l1")
    assert r.decisores == 3 and r.decisores_no_reconocidos == 1
    filas = con.execute("SELECT c.*, e.dominio FROM candidatos c JOIN empresas e ON e.id = c.empresa_id"
                        " ORDER BY c.id").fetchall()
    assert [(f["dominio"], f["nombre_completo"], f["cargo"], f["fuente"]) for f in filas] == [
        ("uno.es", "Pedro Martínez Ruiz", "Gerente", "csv"), ("tres.es", "Ana López", None, "csv"),
        ("tres.es", "Luis Gil", None, "csv")]
    uno = con.execute("SELECT e.extra_json, le.fila_original_json FROM empresas e JOIN lote_empresas le"
                      " ON le.empresa_id = e.id WHERE e.dominio = 'uno.es'").fetchone()
    assert "MART" not in uno["extra_json"] and "MART" not in uno["fila_original_json"]  # el nombre solo en candidatos
    assert '"notas": "vip"' in uno["extra_json"]
    dos = con.execute("SELECT extra_json FROM empresas WHERE dominio = 'dos.es'").fetchone()[0]
    assert "Recepción" in dos  # no parece un nombre: se queda como columna
    assert importar_csv(con, csv, "mafix", "l1").decisores == 0  # reimportar no duplica
    assert con.execute("SELECT COUNT(*) FROM candidatos").fetchone()[0] == 3


def test_columna_con_nombre_de_cargo_y_dominio_excluido(con, tmp_path):
    anadir(con, "dominio", "dos.es", "cliente", "manual")
    csv = tmp_path / "e.csv"
    csv.write_text("web,propietario\nuno.es,Juan García\ndos.es,Ana López\n", encoding="utf-8")
    assert importar_csv(con, csv, "mafix", "l1").decisores == 1
    assert con.execute("SELECT cargo FROM candidatos").fetchall()[0][0] == "propietario"


@respx.mock
def test_decisor_del_csv_se_elige_y_se_deduce_su_email(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    montar(con, tmp_path, filas=f"web;persona_contacto;cargo\n{D};Pedro Martínez Ruiz;Gerente\n")
    p = personas(con)
    assert [(f["nombre_completo"], f["cargo"], f["fuente"], f["metodo_extraccion"]) for f in p] == [
        ("Pedro Martínez Ruiz", "Gerente", "csv", None)]
    assert "columna «persona_contacto»" in p[0]["detalle"]
    todos = emails(con)
    assert todos["pedro@clinica-sonrisa.es"]["origen"] == "deducido"  # formato por defecto: no publican ninguno
    assert todos["pedro@clinica-sonrisa.es"]["fuente"] is None


@respx.mock
def test_la_misma_persona_en_la_web_y_en_el_csv_cuenta_una_vez(con, tmp_path, carpeta_datos):
    from test_decisores import D as BAR
    from test_decisores import simular_web as web_del_bar

    web_del_bar(respx.mock)
    montar(con, tmp_path, filas=f"web,decisor\n{BAR},María José García\n")
    filas = personas(con)
    assert [f["nombre_completo"] for f in filas] == ["María José García López", "Juan de la Cruz Martínez"]
    assert filas[0]["fuente"] == "web" and "también en el CSV" in filas[0]["detalle"]


# --- 2. BORME (LibreBOR) -----------------------------------------------------------------------

@respx.mock
def test_borme_de_principio_a_fin(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    assert personas(con) == []
    plan = plan_de(con, lote_id, FICHA, "librebor")
    assert [(o.tipo, o.consulta) for o in plan.objetivos] == [("nif", NIF)] and plan.estimacion() == 1
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    r = ejecutar(con, lote_id, plan, librebor(), Cache(carpeta_datos), max_creditos=5, ficha=FICHA)
    assert (r.consultadas, r.con_personas, r.personas, r.creditos, r.elegidas, r.emails_nuevos) == (1, 1, 1, 1.0, 1, 1)

    p = personas(con)
    assert [(f["nombre_completo"], f["cargo"], f["fuente"], f["es_probable_dueno"]) for f in p] == [
        ("Pedro Martínez Ruiz", "administrador único", "borme", 1)]
    assert "«Adm. Unico» en el BORME desde 2019-03-02" in p[0]["detalle"]
    assert set(emails(con)) == {"pedro@clinica-sonrisa.es", "info@clinica-sonrisa.es"}
    assert con.execute("SELECT verificador, cantidad FROM creditos").fetchall()[0][:] == ("librebor", 1.0)
    consulta = con.execute("SELECT servicio, consulta, resultado FROM consultas").fetchone()
    assert tuple(consulta) == ("librebor", NIF, "con_personas")
    likely = con.execute("SELECT valor_json, evidencia FROM senales_actuales WHERE senal = 'LIKELY_OWNER'").fetchone()
    assert likely["valor_json"] == "true" and "BORME" in likely["evidencia"] and "Pedro" not in likely["evidencia"]

    # Repetir: ya tiene persona y ya se consultó; con --forzar --todas se volvería a consultar.
    otra = plan_de(con, lote_id, FICHA, "librebor")
    assert otra.objetivos == [] and otra.con_persona == 1
    assert len(plan_de(con, lote_id, FICHA, "librebor", todas=True, forzar=True).objetivos) == 1
    # `radar decisores` otra vez no pierde a la persona del BORME.
    ejecutar_decisores(con, lote_id, nuevo_cliente(), Cache(carpeta_datos))
    assert [f["fuente"] for f in personas(con)] == ["borme"]


@respx.mock
def test_borme_por_razon_social_sin_cif(con, tmp_path, carpeta_datos):
    simular_web(respx.mock, aviso=AVISO_SIN_CIF)
    lote_id = montar(con, tmp_path)
    plan = plan_de(con, lote_id, FICHA, "librebor")
    assert [(o.tipo, o.consulta) for o in plan.objetivos] == [("razon_social", "CLINICA SONRISA, S.L.")]
    busqueda = respx.get(f"{LIBREBOR}/company/search/").respond(200, json={"companies": [
        {"name": "Clinica Sonrisa SL", "slug": "clinica-sonrisa", "province": "Murcia", "status": "active"},
        {"name": "Clinica Sonrisa Dental SL", "slug": "otra", "province": "Murcia", "status": "active"}],
        "total_results": 2})
    respx.get(f"{LIBREBOR}/company/by-slug/clinica-sonrisa/").respond(200, json=EMPRESA)
    r = ejecutar(con, lote_id, plan, librebor(), Cache(carpeta_datos), max_creditos=1, ficha=FICHA)
    assert r.creditos == 1.0 and r.personas == 1  # la búsqueda es gratis; la ficha, 1 crédito
    assert busqueda.calls[0].request.url.params["query"] == "CLINICA SONRISA, S.L."


@respx.mock
def test_borme_respeta_el_tope_y_no_mira_las_descartadas(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    bar = PORTADA.replace("Clínica dental Sonrisa", "Bar Pepe, restaurante")
    simular_web(respx.mock, dominio="bar-pepe.es", portada=bar)
    lote_id = montar(con, tmp_path, filas=f"web;sector;empleados\n{D};;\nbar-pepe.es;Restaurante;2\n")
    plan = plan_de(con, lote_id, FICHA, "librebor")
    assert len(plan.objetivos) == 1 and plan.descartadas == 1  # 2 empleados (Mafix: 5-50): no se paga por ella
    ruta = respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    r = ejecutar(con, lote_id, plan, librebor(), Cache(carpeta_datos), max_creditos=0, ficha=FICHA)
    assert r.parada == "se alcanzó el límite de 0 créditos" and r.sin_hacer == 1 and not ruta.called
    assert con.execute("SELECT COUNT(*) FROM consultas").fetchone()[0] == 0


@respx.mock
def test_borme_sin_creditos_para_la_fase(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(402, json={"error": {"message": "No credits"}})
    r = ejecutar(con, lote_id, plan_de(con, lote_id, FICHA, "librebor"), librebor(), Cache(carpeta_datos),
                 max_creditos=5, ficha=FICHA)
    assert r.parada.startswith("sin créditos") and r.sin_hacer == 1 and r.creditos == 0


# --- 3. Hunter ---------------------------------------------------------------------------------

@respx.mock
def test_hunter_de_principio_a_fin(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    plan = plan_de(con, lote_id, FICHA, "hunter")
    assert [(o.tipo, o.consulta) for o in plan.objetivos] == [("dominio", D)]
    respx.get(f"{HUNTER}/domain-search").respond(200, json=DOMINIO, headers={"X-Credits-Used": "1"})
    r = ejecutar(con, lote_id, plan, hunter(), Cache(carpeta_datos), max_creditos=1, ficha=FICHA)
    assert (r.consultadas, r.personas, r.creditos, r.emails_nuevos) == (1, 1, 1.0, 1)
    p = personas(con)
    assert [(f["nombre_completo"], f["cargo"], f["fuente"], f["url_origen"]) for f in p] == [
        ("Pedro Martínez", "Director médico", "hunter", f"{BASE}/equipo/")]
    m = emails(con)["pedro.martinez@clinica-sonrisa.es"]
    assert (m["origen"], m["fuente"], m["tipo"]) == ("publicado", "hunter", "personal")
    assert "ana.lopez@clinica-sonrisa.es" not in emails(con)  # no decide: no se guarda
    assert not con.execute("SELECT 1 FROM candidatos WHERE nombre_completo LIKE 'Ana%'").fetchone()
    assert con.execute("SELECT verificador FROM creditos").fetchone()[0] == "hunter-dominio"
    assert con.execute("SELECT detalle FROM consultas").fetchone()[0] == "nombre.apellido1"


@respx.mock
def test_borme_y_hunter_juntos_son_una_persona(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    ejecutar(con, lote_id, plan_de(con, lote_id, FICHA, "librebor"), librebor(), Cache(carpeta_datos),
             max_creditos=1, ficha=FICHA)
    # Tiene persona, pero ningún email verificado: con --todas, Hunter también la mira.
    assert plan_de(con, lote_id, FICHA, "hunter").objetivos == []
    plan = plan_de(con, lote_id, FICHA, "hunter", todas=True)
    respx.get(f"{HUNTER}/domain-search").respond(200, json=DOMINIO)
    ejecutar(con, lote_id, plan, hunter(), Cache(carpeta_datos), max_creditos=1, ficha=FICHA)
    p = personas(con)
    assert len(p) == 1 and p[0]["nombre_completo"] == "Pedro Martínez Ruiz" and p[0]["fuente"] == "borme"
    assert "también en Hunter" in p[0]["detalle"]
    # Su email es el que Hunter vio publicado, y el formato sale de él: nada de pedro@ deducido.
    personales = {e for e, f in emails(con).items() if f["tipo"] == "personal"}
    assert personales == {"pedro.martinez@clinica-sonrisa.es"}


@respx.mock
def test_formato_aprendido_de_emails_de_hunter_se_atribuye_a_hunter(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    sin_patron = {"data": dict(DOMINIO["data"], pattern=None), "meta": DOMINIO["meta"]}
    respx.get(f"{HUNTER}/domain-search").respond(200, json=sin_patron)
    ejecutar(con, lote_id, plan_de(con, lote_id, FICHA, "hunter"), hunter(), Cache(carpeta_datos), max_creditos=1,
             ficha=FICHA)
    patron = con.execute("SELECT valor_json, evidencia FROM senales_actuales WHERE senal = 'EMAIL_PATTERN'").fetchone()
    assert "nombre.apellido1" in patron["valor_json"] and "Hunter" in patron["evidencia"]


@respx.mock
def test_el_segundo_apellido_no_borra_la_verificacion(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path, filas=f"web;decisor\n{D};Pedro Martínez\n")
    antes = personas(con)[0]
    with con:
        con.execute("UPDATE emails SET estado_verificacion = 'invalido', verificador = 'reoon',"
                    " verificado_en = '2026-12-06T10:00:00+00:00' WHERE email = 'pedro@clinica-sonrisa.es'")
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    plan = plan_de(con, lote_id, FICHA, "librebor", todas=True)  # tiene persona, pero sin email verificado
    ejecutar(con, lote_id, plan, librebor(), Cache(carpeta_datos), max_creditos=1, ficha=FICHA)
    despues = personas(con)
    assert len(despues) == 1 and despues[0]["nombre_completo"] == "Pedro Martínez Ruiz"
    assert despues[0]["id"] == antes["id"] and "también en el CSV" in despues[0]["detalle"]
    assert emails(con)["pedro@clinica-sonrisa.es"]["estado_verificacion"] == "invalido"  # no se paga otra vez


@respx.mock
def test_no_se_paga_por_empresas_con_la_web_caducada(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    with con:
        con.execute("UPDATE paginas SET descargada_en = '2020-01-01T00:00:00+00:00' WHERE tipo = 'portada'")
    plan = plan_de(con, lote_id, FICHA, "librebor")
    assert plan.objetivos == [] and plan.sin_contenido == 1


@respx.mock
def test_una_ejecucion_interrumpida_aplica_lo_ya_pagado(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    simular_web(respx.mock, dominio="otra-clinica.es")
    lote_id = montar(con, tmp_path, filas=f"web\n{D}\notra-clinica.es\n")
    llamadas = []

    def responder(_peticion):
        llamadas.append(1)
        if len(llamadas) > 1:
            raise RuntimeError("fallo inesperado")
        return httpx.Response(200, json=EMPRESA)

    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").mock(side_effect=responder)
    with pytest.raises(RuntimeError):
        ejecutar(con, lote_id, plan_de(con, lote_id, FICHA, "librebor"), librebor(), Cache(carpeta_datos),
                 max_creditos=5, ficha=FICHA)
    assert [f["fuente"] for f in personas(con)] == ["borme"]  # la primera, ya pagada, está aplicada
    fila = con.execute("SELECT resumen_json FROM ejecuciones WHERE fase = 'borme'").fetchone()
    assert "interrumpida (RuntimeError)" in fila[0]


def test_url_de_origen_de_hunter_por_dominio_exacto():
    from radar.fuentes.ejecucion import _url_fuente

    fuentes = {"sources": [{"uri": "https://www.dropbox.com/s/equipo.pdf"},
                           {"uri": "https://otraclinica-sonrisa.es/equipo/"},
                           {"uri": "https://es.linkedin.com/in/pedro"},
                           {"uri": f"https://www.{D}/equipo/"}]}
    assert _url_fuente(fuentes, D) == f"https://www.{D}/equipo/"
    assert _url_fuente({"sources": fuentes["sources"][:3]}, D) == "https://www.dropbox.com/s/equipo.pdf"


@respx.mock
def test_olvidar_un_email_que_solo_trajo_hunter(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    montar(con, tmp_path)
    with con:
        con.execute("INSERT INTO candidatos (empresa_id, fuente, nombre_completo, nombre, apellido1, email,"
                    " obtenido_en) VALUES (1, 'hunter', 'Ana López', 'Ana', 'López', 'ana.lopez@clinica-sonrisa.es',"
                    " '2026-12-06T10:00:00+00:00')")
    r = olvidar(con, Cache(carpeta_datos), "ana.lopez@clinica-sonrisa.es")
    assert r.encontrado and r.candidatos == 1


@respx.mock
def test_olvidar_borra_tambien_los_candidatos(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    ejecutar(con, lote_id, plan_de(con, lote_id, FICHA, "librebor"), librebor(), Cache(carpeta_datos),
             max_creditos=1, ficha=FICHA)
    r = olvidar(con, Cache(carpeta_datos), "pedro@clinica-sonrisa.es")
    assert r.personas == 1 and r.candidatos == 1
    reprocesar(con, lote_id, [con.execute("SELECT id FROM empresas").fetchone()[0]], Cache(carpeta_datos))
    assert personas(con) == []  # no vuelve aunque se rehagan los decisores


@respx.mock
def test_exportar_dice_de_donde_salio_el_contacto(con, tmp_path, carpeta_datos, monkeypatch):
    import csv as csv_mod

    from radar.exportar import exportar

    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    simular_web(respx.mock)
    lote_id = montar(con, tmp_path)
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    ejecutar(con, lote_id, plan_de(con, lote_id, FICHA, "librebor"), librebor(), Cache(carpeta_datos),
             max_creditos=1, ficha=FICHA)
    with con:
        con.execute("UPDATE emails SET estado_verificacion = 'verificado', verificador = 'reoon',"
                    " verificado_en = '2026-12-06T10:00:00+00:00' WHERE email = 'pedro@clinica-sonrisa.es'")
    r = exportar(con, lote_id, "l1", dict(FICHA, umbral_b=3), "mafix")  # que la clínica de prueba sea B
    assert r.filas_smartlead == 1
    with open(tmp_path / "exportaciones" / "l1" / "smartlead.csv", encoding="utf-8") as archivo:
        fila = next(csv_mod.DictReader(archivo))
    assert (fila["email"], fila["cargo"], fila["origen_contacto"]) == (
        "pedro@clinica-sonrisa.es", "administrador único", "BORME (Registro Mercantil)")
    with open(tmp_path / "exportaciones" / "l1" / "completo.csv", encoding="utf-8-sig") as archivo:
        completo = next(csv_mod.DictReader(archivo, delimiter=";"))
    assert completo["fuente1"] == "BORME (Registro Mercantil)"


# --- Comandos ----------------------------------------------------------------------------------

@pytest.fixture
def entorno(monkeypatch, carpeta_datos):
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)  # nunca las claves reales del .env
    monkeypatch.setenv("LIBREBOR_ACCESS_ID", "LB-prueba")
    monkeypatch.setenv("LIBREBOR_ACCESS_KEY", "sk_prueba")
    monkeypatch.setenv("HUNTER_API_KEY", "clave-prueba")


@respx.mock
def test_cli_borme_probar_en_el_sandbox(entorno):
    respx.get(f"{SANDBOX}/company/by-nif/B70410956/").respond(200, json={"company": {
        "name": "Sibucu 360 SL", "slug": "sibucu-360", "status": "active", "active_positions": [
            {"name_person": "Beatriz Corredor Sierra", "slug_person": "corredor-sierra-beatriz",
             "role": "Adm. Solid.", "type": "Person"}]}})
    respx.get(f"{SANDBOX}/company/by-nif/A46103834/").respond(404)
    resultado = runner.invoke(app, ["borme", "--probar"])
    assert resultado.exit_code == 0, resultado.output
    assert "Beatriz Corredor Sierra · nombre «Beatriz», apellidos «Corredor Sierra» · administrador solidario" in \
        resultado.output
    assert "Mercadona SA (A46103834): no encontrada" in resultado.output and "No se guarda nada" in resultado.output


def test_cli_borme_sin_claves_o_sin_lote(entorno, monkeypatch):
    assert "Falta --lote" in runner.invoke(app, ["borme"]).output
    monkeypatch.delenv("LIBREBOR_ACCESS_ID")
    assert "Faltan LIBREBOR_ACCESS_ID" in runner.invoke(app, ["borme", "--probar"]).output


@respx.mock
def test_cli_borme_y_estado(con, tmp_path, carpeta_datos, entorno):
    simular_web(respx.mock)
    montar(con, tmp_path)
    respx.get(f"{LIBREBOR}/balance/").respond(200, json={"api": {"balance": 3}})
    respx.get(f"{LIBREBOR}/company/by-nif/{NIF}/").respond(200, json=EMPRESA)
    resultado = runner.invoke(app, ["borme", "--lote", "l1", "--librebor", "--max-creditos", "5", "--si"])
    assert resultado.exit_code == 0, resultado.output
    assert "Por consultar: 1 empresas (por CIF 1 · por razón social 0)" in resultado.output
    assert "LibreBOR: saldo 3." in resultado.output
    assert "clinica-sonrisa.es: Pedro Martínez Ruiz (administrador único)" in resultado.output
    assert "créditos gastados: 1." in resultado.output and "Siguiente: radar verificar" in resultado.output
    estado = runner.invoke(app, ["estado", "--lote", "l1"]).output
    assert "Decisores:   1 personas  (BORME 1)" in estado and "Créditos:    1  (librebor 1)" in estado
    informe = runner.invoke(app, ["informe", D]).output
    assert "Pedro Martínez Ruiz · administrador único · probable dueño (BORME (Registro Mercantil), confianza alta)" in informe


@respx.mock
def test_cli_hunter_se_puede_cancelar_sin_gastar(con, tmp_path, carpeta_datos, entorno):
    simular_web(respx.mock)
    montar(con, tmp_path)
    respx.get(f"{HUNTER}/account").respond(200, json={"data": {"requests": {"credits": {"remaining": 20.0}}}})
    busqueda = respx.get(f"{HUNTER}/domain-search").respond(200, json=DOMINIO)
    resultado = runner.invoke(app, ["hunter", "--lote", "l1", "--max-creditos", "2"], input="n\n")
    assert resultado.exit_code == 0, resultado.output
    assert "Saldo en Hunter: 20 búsquedas." in resultado.output and "Cancelado" in resultado.output
    assert not busqueda.called and con.execute("SELECT COUNT(*) FROM creditos").fetchone()[0] == 0
