"""`radar decisores` sobre páginas inventadas (respx): páginas internas, personas, emails y señales. Sin internet."""

import json

import respx
from typer.testing import CliRunner

from radar.cli import app
from radar.decisores import datos_legales, deducir_emails, ejecutar_decisores, ResultadoDecisores, Persona
from radar.descarga.cache import Cache
from radar.exclusion import anadir
from radar.importar import importar_csv
from radar.nombres import analizar_nombre
from radar.perfil import ejecutar_perfil, empresas_pendientes

from conftest import FIXTURES
from test_perfil import nuevo_cliente

D = "bar-ejemplo.es"
BASE = f"https://{D}"
F = FIXTURES / "decisores"
runner = CliRunner()


def leer(nombre):
    return (F / nombre).read_bytes()


def simular_web(m, aviso="aviso_legal.html", robots="User-agent: *\nAllow: /\n"):
    html = {"content-type": "text/html; charset=utf-8"}
    rutas = {
        "robots": m.get(f"{BASE}/robots.txt").respond(200, text=robots),
        "portada": m.get(f"{BASE}/").respond(200, content=leer("portada.html"), headers=html),
        "sitemap": m.get(f"{BASE}/sitemap.xml").respond(404),
        "equipo": m.get(f"{BASE}/quienes-somos/").respond(200, content=leer("quienes_somos.html"), headers=html),
        "contacto": m.get(f"{BASE}/contacto/").respond(200, content=leer("contacto.html"), headers=html),
        "aviso": m.get(f"{BASE}/aviso-legal/").respond(200, content=leer(aviso), headers=html),
        "privacidad": m.get(f"{BASE}/politica-de-privacidad/").respond(404),
        "empleo": m.get(f"{BASE}/trabaja-con-nosotros/").respond(200, content=leer("empleo.html"), headers=html),
    }
    return rutas


def preparar(con, tmp_path):
    csv = tmp_path / "e.csv"
    csv.write_text(f"web\n{D}\n", encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    pendientes = empresas_pendientes(con, lote_id)
    ejecutar_perfil(con, lote_id, pendientes.empresas, nuevo_cliente(), Cache(con_carpeta(con)), con_gtm=False)
    return lote_id


def con_carpeta(con):
    from pathlib import Path

    ruta = con.execute("PRAGMA database_list").fetchone()["file"]
    return Path(ruta).parent


def decisores(con, lote_id, **opciones):
    return ejecutar_decisores(con, lote_id, nuevo_cliente(), Cache(con_carpeta(con)), **opciones)


def personas(con):
    return con.execute("SELECT * FROM personas ORDER BY prioridad_cargo, id").fetchall()


def emails(con):
    return {f["email"]: f for f in con.execute("SELECT * FROM emails")}


def senal(con, id_senal):
    f = con.execute("SELECT * FROM senales_actuales WHERE senal = ?", (id_senal,)).fetchone()
    return (json.loads(f["valor_json"]) if f["valor_json"] else None), f


@respx.mock
def test_paginas_internas_en_orden_y_sin_pdf(con, tmp_path, carpeta_datos):
    rutas = simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    r = decisores(con, lote_id)
    tipos = [f["tipo"] for f in con.execute(
        "SELECT tipo FROM paginas WHERE tipo NOT IN ('robots', 'portada', 'sitemap', 'internas') ORDER BY id")]
    assert tipos == ["equipo", "contacto", "aviso_legal", "privacidad", "empleo"]
    assert r.paginas == 4  # la privacidad da 404: se anota, sin contenido
    assert all(rutas[k].called for k in ("equipo", "contacto", "aviso", "privacidad", "empleo"))
    assert not any("carta.pdf" in str(c.request.url) for c in respx.mock.calls)


@respx.mock
def test_personas_cargos_y_minimizacion(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    r = decisores(con, lote_id)
    filas = personas(con)
    assert [(p["nombre_completo"], p["cargo"], p["prioridad_cargo"]) for p in filas] == [
        ("María José García López", "Fundadora y gerente", 1),
        ("Juan de la Cruz Martínez", "Jefe de cocina", 3),
    ]
    maria = filas[0]
    assert (maria["nombre"], maria["apellido1"], maria["apellido2"]) == ("María José", "García", "López")
    assert maria["es_probable_dueno"] == 1 and maria["metodo_extraccion"] == "tarjeta"
    assert maria["url_origen"] == f"{BASE}/quienes-somos/"
    # La camarera no decide: no se guarda (docs/05).
    assert not con.execute("SELECT 1 FROM personas WHERE nombre_completo LIKE 'Lucía%'").fetchone()
    assert r.personas == 2 and r.con_persona == 1


@respx.mock
def test_emails_publicado_formato_deducido_y_generico(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    todos = emails(con)
    assert todos["mgarcia@bar-ejemplo.es"]["origen"] == "publicado"
    assert todos["jdelacruz@bar-ejemplo.es"]["origen"] == "deducido"
    assert todos["jdelacruz@bar-ejemplo.es"]["patron"] == "inicial+apellido1"
    assert todos["info@bar-ejemplo.es"]["tipo"] == "generico"
    assert "reservas@bar-ejemplo.es" not in todos  # solo el mejor genérico
    assert set(todos) == {"mgarcia@bar-ejemplo.es", "jdelacruz@bar-ejemplo.es", "info@bar-ejemplo.es"}
    assert all(e["estado_verificacion"] is None for e in todos.values())

    assert senal(con, "EMAIL_PATTERN")[0] == "inicial+apellido1"
    assert "mgarcia" not in senal(con, "EMAIL_PATTERN")[1]["evidencia"]  # sin datos personales en señales


@respx.mock
def test_senales_de_contacto_y_razon_social(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    assert senal(con, "CONTACT_FORM_URL")[0] == f"{BASE}/contacto/"
    assert senal(con, "CONTACT_FOUND")[0] is True
    assert senal(con, "DECISION_MAKER_TITLE")[0] == "Fundadora y gerente"
    assert senal(con, "LIKELY_OWNER")[0] is True
    assert senal(con, "RAZON_SOCIAL")[0] == "BAR EJEMPLO, S.L. · CIF B12345678"


@respx.mock
def test_autonomo_del_aviso_legal_sin_guardar_su_nif(con, tmp_path, carpeta_datos):
    simular_web(respx.mock, aviso="aviso_legal_autonomo.html")
    respx.get(f"{BASE}/quienes-somos/").respond(404)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    filas = personas(con)
    assert [(p["nombre_completo"], p["metodo_extraccion"], p["es_probable_dueno"]) for p in filas] == [
        ("Pedro Sánchez Gómez", "aviso_legal", 1)]
    assert senal(con, "DECISION_MAKER_TITLE")[0] == "titular de la web (aviso legal)"
    assert senal(con, "RAZON_SOCIAL")[0] is False
    volcado = "\n".join(con.iterdump())
    assert "12345678Z" not in volcado  # el NIF de una persona no se guarda


@respx.mock
def test_repetir_no_descarga_ni_duplica(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    llamadas = respx.mock.calls.call_count
    segunda = decisores(con, lote_id)
    assert respx.mock.calls.call_count == llamadas and segunda.descargadas == 0
    assert len(personas(con)) == 2 and len(emails(con)) == 3
    # Con --forzar se vuelve a descargar, pero tampoco duplica.
    decisores(con, lote_id, forzar=True)
    assert respx.mock.calls.call_count > llamadas
    assert len(personas(con)) == 2 and len(emails(con)) == 3


@respx.mock
def test_verificacion_se_conserva_al_repetir(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    with con:
        con.execute("UPDATE emails SET estado_verificacion = 'verificado' WHERE email = 'mgarcia@bar-ejemplo.es'")
    decisores(con, lote_id, forzar=True)
    assert emails(con)["mgarcia@bar-ejemplo.es"]["estado_verificacion"] == "verificado"


@respx.mock
def test_persona_en_la_lista_de_exclusion_no_se_guarda(con, tmp_path, carpeta_datos):
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    anadir(con, "email", "mgarcia@bar-ejemplo.es", "pidió baja", "manual")
    decisores(con, lote_id)
    assert [p["nombre_completo"] for p in personas(con)] == ["Juan de la Cruz Martínez"]
    assert "mgarcia@bar-ejemplo.es" not in emails(con)


@respx.mock
def test_robots_prohibe_paginas_internas(con, tmp_path, carpeta_datos):
    rutas = simular_web(respx.mock, robots="User-agent: *\nDisallow: /quienes-somos/\nDisallow: /aviso-legal/\n")
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    assert not rutas["equipo"].called and not rutas["aviso"].called
    assert rutas["contacto"].called


@respx.mock
def test_hiring_role_lee_la_pagina_de_empleo(con, tmp_path, carpeta_datos, monkeypatch):
    from radar.senales.ejecucion import ejecutar_senales

    carpeta = tmp_path / "clientes"
    carpeta.mkdir()
    (carpeta / "mafix.yaml").write_text("palabras_vacante: [community manager, fotógrafo]\n", encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(carpeta))
    simular_web(respx.mock)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    ejecutar_senales(con, lote_id, Cache(carpeta_datos))
    assert senal(con, "HIRING_ROLE")[0] == ["community manager"]
    # `radar senales` no pisa las señales de contacto.
    assert senal(con, "CONTACT_FOUND")[0] is True


def test_otro_dominio_no_se_deduce():
    r = ResultadoDecisores(personas=[Persona(analizar_nombre("Ana Gil Ruiz"), "gerente", "tarjeta", "alta", "u")],
                           publicados=["barejemplo@gmail.com"], principales=["barejemplo@gmail.com"])
    deducir_emails(r, "bar-ejemplo.es")
    assert "otro dominio" in r.avisos[0]
    # No se deduce el de Ana, pero el buzón con el nombre de la marca sirve de genérico.
    assert [(e["email"], e["tipo"]) for e in r.emails] == [("barejemplo@gmail.com", "generico")]


def test_emails_de_terceros_en_el_aviso_legal_no_cuentan_como_otro_dominio():
    # El email de la consultora de protección de datos sale solo en el aviso legal.
    r = ResultadoDecisores(personas=[Persona(analizar_nombre("Ana Gil Ruiz"), "gerente", "tarjeta", "alta", "u")],
                           publicados=["dpo@consultora-lopd.com"], principales=[])
    deducir_emails(r, "bar-ejemplo.es")
    assert [e["email"] for e in r.emails] == ["ana@bar-ejemplo.es"]


@respx.mock
def test_pagina_que_devuelve_la_portada_no_se_usa(con, tmp_path, carpeta_datos):
    rutas = simular_web(respx.mock)
    rutas["equipo"].respond(200, content=leer("portada.html"), headers={"content-type": "text/html"})
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    equipo = con.execute("SELECT * FROM paginas WHERE tipo = 'equipo'").fetchone()
    assert equipo["ruta_cache"] is None  # se anota el intento, sin contenido
    assert "María José García López" not in [p["nombre_completo"] for p in personas(con)]


@respx.mock
def test_descarga_cortada_se_repite(con, tmp_path, carpeta_datos):
    rutas = simular_web(respx.mock)
    rutas["contacto"].respond(429)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    assert not rutas["aviso"].called  # tras el 429 no se piden más páginas
    rutas["contacto"].respond(200, content=leer("contacto.html"), headers={"content-type": "text/html"})
    segunda = decisores(con, lote_id)
    assert segunda.descargadas == 1 and rutas["aviso"].called
    assert decisores(con, lote_id).descargadas == 0  # completa: ya no se repite
    assert "reservas@bar-ejemplo.es" in emails(con) or "info@bar-ejemplo.es" in emails(con)


def test_solo_valen_las_paginas_internas_de_la_ultima_tanda(con, carpeta_datos, tmp_path):
    from radar.senales.contexto import cargar_contexto

    with respx.mock:
        simular_web(respx.mock)
        lote_id = preparar(con, tmp_path)
    empresa_id = con.execute("SELECT empresa_id FROM lote_empresas WHERE lote_id = ?", (lote_id,)).fetchone()[0]
    cache = Cache(carpeta_datos)
    html = b"<html><body>vieja</body></html>"
    with con:
        cache.guardar(con, empresa_id, f"{BASE}/equipo-antiguo/", "equipo", 200, html)
        cache.guardar(con, empresa_id, f"{BASE}/", "internas", 200, b"")
        cache.guardar(con, empresa_id, f"{BASE}/contacto/", "contacto", 200, html)
    ctx = cargar_contexto(con, cache, empresa_id)
    assert [p.tipo for p in ctx.internas] == ["contacto"]


@respx.mock
def test_hiring_role_con_la_pagina_de_empleo_en_404(con, tmp_path, carpeta_datos, monkeypatch):
    from radar.senales.ejecucion import ejecutar_senales

    carpeta = tmp_path / "clientes"
    carpeta.mkdir()
    (carpeta / "mafix.yaml").write_text("palabras_vacante: [community manager]\n", encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(carpeta))
    rutas = simular_web(respx.mock)
    rutas["empleo"].respond(404)
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    ejecutar_senales(con, lote_id, Cache(carpeta_datos))
    valor, fila = senal(con, "HIRING_ROLE")
    assert valor is None and "HTTP 404" in fila["evidencia"]


def test_cargos_de_la_ficha_tambien_sirven_para_encontrar_personas():
    from radar.decisores import cargos_conocidos, personas_de_frases

    texto = "Carlos Ruiz Sanz, sumiller de la casa."
    assert personas_de_frases(texto, "u") == []
    cargos = cargos_conocidos({"cargos_preferidos": [["sumiller"]]})
    assert [p.cargo for p in personas_de_frases(texto, "u", cargos)] == ["sumiller"]


def test_cif_con_prefijo_es():
    _, razon, cif = datos_legales("Titular: Bar Ejemplo, S.L. con NIF ESB30123456", "u")
    assert (razon, cif) == ("Bar Ejemplo, S.L.", "B30123456")


def test_sin_emails_publicados_se_deduce_el_formato_por_defecto():
    r = ResultadoDecisores(personas=[Persona(analizar_nombre("Ana Gil Ruiz"), "gerente", "tarjeta", "alta", "u")])
    deducir_emails(r, "bar-ejemplo.es", max_candidatos=2)
    assert [e["email"] for e in r.emails] == ["ana@bar-ejemplo.es", "ana.gil@bar-ejemplo.es"]


def test_frases_y_titulares():
    from radar.decisores import personas_de_frases

    texto = ("Bienvenidos. El restaurante fue fundado en 1998 por Antonio Pérez Ruiz. "
             "Hoy al frente está Elena Pérez Gómez. Carlos Ruiz Sanz, chef y propietario.")
    encontradas = {p.nombre.completo: p.cargo for p in personas_de_frases(texto, "u")}
    assert encontradas == {"Antonio Pérez Ruiz": "fundador", "Elena Pérez Gómez": "al frente del negocio",
                           "Carlos Ruiz Sanz": "chef y propietario"}
    personas, razon, cif = datos_legales("Responsable del tratamiento: Inmobiliaria Ejemplo SL\nCIF: B-30123456", "u")
    assert (personas, razon, cif) == ([], "Inmobiliaria Ejemplo SL", "B30123456")


@respx.mock
def test_cli_decisores_e_informe(carpeta_datos, monkeypatch, tmp_path):
    from test_perfil import dns_ok

    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    monkeypatch.setenv("RADAR_CONTACTO", "pruebas@ejemplo.es")
    monkeypatch.setattr("radar.descarga.cliente._resolver_dns", dns_ok)
    monkeypatch.setattr("radar.descarga.cliente.ClienteDescarga.intervalo", lambda self, _: 0)
    simular_web(respx.mock)
    csv = tmp_path / "e.csv"
    csv.write_text(f"web\n{D}\n", encoding="utf-8")
    runner.invoke(app, ["importar", str(csv), "--cliente", "mafix", "--lote", "l1"])
    assert runner.invoke(app, ["perfil", "--lote", "l1", "--sin-gtm"]).exit_code == 0

    resultado = runner.invoke(app, ["decisores", "--lote", "l1"])
    assert resultado.exit_code == 0, resultado.output
    assert "Personas: 2 en 1 empresas." in resultado.output
    assert "1 de persona publicados · 1 deducidos" in resultado.output

    resultado = runner.invoke(app, ["informe", D])
    assert "María José García López · Fundadora y gerente · probable dueño" in resultado.output
    assert "jdelacruz@bar-ejemplo.es · personal de Juan de la Cruz Martínez · deducido" in resultado.output
    assert "Persona encontrada [CONTACT_FOUND]: sí" in resultado.output

    resultado = runner.invoke(app, ["estado", "--lote", "l1"])
    assert "Decisores:   2 personas" in resultado.output


def test_razon_social_en_frase_y_con_parentesis():
    # Casos vistos en webs reales, con datos inventados.
    texto = ("1.2. Los sitios web son titularidad de EJEMPLO REAL ESTATE S.L. (en adelante EJEMPLO), cuya razón "
             "social es EJEMPLO REAL ESTATE S.L., con sede en Murcia, con C.I.F. nº B-30123456.")
    assert datos_legales(texto, "u")[1:] == ("EJEMPLO REAL ESTATE S.L.", "B30123456")
    texto = "Identidad (Razón Social): EJEMPLO AGRUPACIÓN INMOBILIARIA S.L. CIF: B30123456\nDirección: Murcia"
    assert datos_legales(texto, "u")[1] == "EJEMPLO AGRUPACIÓN INMOBILIARIA S.L."
    texto = "Los contenidos son titularidad de EJEMPLO o sus propietarios."
    assert datos_legales(texto, "u") == ([], None, None)


def test_generico_de_la_empresa_y_no_de_la_plantilla():
    # Caso real: el tema de WordPress deja info@<tema>.com en todas las páginas.
    r = ResultadoDecisores(publicados=["oficina@bar-ejemplo.es", "info@plantilla-wp.com"],
                           principales=["oficina@bar-ejemplo.es", "info@plantilla-wp.com"])
    deducir_emails(r, "bar-ejemplo.es")
    assert [e["email"] for e in r.emails] == ["oficina@bar-ejemplo.es"]
    r = ResultadoDecisores(publicados=["info@plantilla-wp.com"])
    deducir_emails(r, "bar-ejemplo.es")
    assert r.emails == []


def _generico(publicados: list[str], dominio: str) -> list[str]:
    r = ResultadoDecisores(publicados=publicados, principales=publicados)
    deducir_emails(r, dominio)
    return [e["email"] for e in r.emails if e["tipo"] == "generico"]


def test_buzon_con_el_nombre_de_la_marca_es_el_generico():
    # Casos reales: el único email de la web es un Gmail o un buzón con el nombre de la empresa.
    assert _generico(["casaclaramurcia@gmail.com"], "casaclaramurcia.es") == [
        "casaclaramurcia@gmail.com"]
    assert _generico(["holasolarea@gmail.com"], "solarea.com") == ["holasolarea@gmail.com"]
    assert _generico(["zz9inmobiliaria@gmail.com"], "zz9grupo.com") == ["zz9inmobiliaria@gmail.com"]
    assert _generico(["inmo.qtr@gmail.com"], "qtrinmobiliaria.es") == ["inmo.qtr@gmail.com"]
    assert _generico(["inmo@lunaclara.com", "pedro@lunaclara.com"], "lunaclara.com") == [
        "inmo@lunaclara.com"]
    assert _generico(["perez@inmobiliariaperez.net"], "inmobiliariaperez.net") == ["perez@inmobiliariaperez.net"]
    # Con dos, el que es la marca tal cual antes que el de la errata.
    assert _generico(["inmobliariaeugeniya@gmail.com", "inmobiliariaeugeniya@gmail.com"],
                     "inmobiliariaeugeniya.es") == ["inmobiliariaeugeniya@gmail.com"]
    # Un genérico conocido manda sobre el buzón de la marca.
    assert _generico(["barejemplo@gmail.com", "info@bar-ejemplo.es"], "bar-ejemplo.es") == ["info@bar-ejemplo.es"]
    # El email de un tercero no es de la empresa; el Gmail publicado en portada o contacto se da por bueno
    # (decisión del usuario, 2026-12-12), pero no si solo sale en otras páginas.
    assert _generico(["pedrogil@gmail.com", "info@consultora-lopd.com"], "bar-ejemplo.es") == ["pedrogil@gmail.com"]
    r = ResultadoDecisores(publicados=["pedrogil@gmail.com", "info@consultora-lopd.com"], principales=[])
    deducir_emails(r, "bar-ejemplo.es")
    assert not [e for e in r.emails if e["tipo"] == "generico"]


def test_email_de_la_marca_de_sus_redes():
    # Caso real (inventado aquí): la web de una promoción solo publica el email de su promotora, y sus botones
    # de redes son los de la promotora. Ese es su contacto (decisión del usuario, 2026-12-12).
    def generico(publicados, cuentas, principales=None):
        r = ResultadoDecisores(publicados=publicados, cuentas=cuentas,
                               principales=publicados if principales is None else principales)
        deducir_emails(r, "villas-ejemplo.es")
        return [e["email"] for e in r.emails if e["tipo"] == "generico"]

    assert generico(["info@promoejem.es"], ["promoejemdevelopments"]) == ["info@promoejem.es"]
    assert generico(["ventas@promoejem.es", "info@promoejem.es"], ["promoejem"]) == ["info@promoejem.es"]
    # Sin sus redes, o con las de otra marca, sigue siendo de un tercero (la agencia que hizo la web).
    assert generico(["info@promoejem.es"], []) == []
    assert generico(["info@agenciaweb.es"], ["promoejemdevelopments"]) == []
    # Si la web enlaza también sus propias redes, la otra marca es un socio o un portal: no es su email.
    assert generico(["sales@socioextranjero.nl"], ["villasejemplo", "socioextranjero"]) == []
    # Solo si sale en portada, equipo o contacto, y nunca antes que un email de su propio dominio.
    assert generico(["info@promoejem.es"], ["promoejem"], principales=[]) == []
    assert generico(["ana@villas-ejemplo.es", "info@promoejem.es"], ["promoejem"]) == ["ana@villas-ejemplo.es"]


def test_buzon_de_una_oficina_y_de_la_marca_hermana():
    assert _generico(["albacete@abc-inmobiliaria.es"], "abc-inmobiliaria.es") == ["albacete@abc-inmobiliaria.es"]
    assert _generico(["inmobiliaria@norvia.es"], "norviainmobiliaria.com") == ["inmobiliaria@norvia.es"]
    assert _generico(["info@inmocasamayor.com"], "inmobiliariacasamayor.com") == ["info@inmocasamayor.com"]
    assert _generico(["gestion@torresmurcia.com"], "torresmurcia.com") == ["gestion@torresmurcia.com"]


@respx.mock
def test_emails_de_la_columna_email_del_csv(con, tmp_path, carpeta_datos):
    # El CSV de Google Maps trae una columna Email (varios en una celda, con ejemplos de formulario).
    simular_web(respx.mock)
    csv = tmp_path / "e.csv"
    csv.write_text("web,Email\n" + D + ",hola@bar-ejemplo.es | xxxxxx@xxxxxxx.es | info@agencia-web.com | jdelacruz@agencia-web.com\n",
                   encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    ejecutar_perfil(con, lote_id, empresas_pendientes(con, lote_id).empresas, nuevo_cliente(),
                    Cache(con_carpeta(con)), con_gtm=False)
    from radar.decisores import emails_del_csv

    empresa_id = con.execute("SELECT id FROM empresas").fetchone()[0]
    assert emails_del_csv(con, empresa_id) == ["hola@bar-ejemplo.es", "info@agencia-web.com",
                                               "jdelacruz@agencia-web.com"]
    decisores(con, lote_id)
    genericos = [tuple(f) for f in con.execute("SELECT email, fuente FROM emails WHERE tipo = 'generico'")]
    # hola@ (del CSV) va antes que info@ (de la web); el de la agencia no se usa.
    assert genericos == [("hola@bar-ejemplo.es", "csv")]
    # Un email del CSV de otro dominio con el formato de una persona no es el suyo: se deduce el de la empresa.
    assert "jdelacruz@bar-ejemplo.es" in emails(con)
    assert "jdelacruz@agencia-web.com" not in emails(con)


def test_generico_del_csv_si_la_web_no_se_puede_leer(con, tmp_path):
    from radar.decisores import genericos_sin_web

    csv = tmp_path / "e.csv"
    csv.write_text("web,Email\n"
                   "casaclaramurcia.es,casaclaramurcia@gmail.com\n"
                   "otra-ejemplo.es,info@consultora-lopd.com\n"
                   "tercera-ejemplo.es,\n", encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    con.execute("UPDATE empresas SET estado_perfil = 'bloqueada_antibots'")
    assert genericos_sin_web(con, lote_id) == 1
    assert [tuple(f) for f in con.execute("SELECT email, tipo, origen, fuente FROM emails")] == [
        ("casaclaramurcia@gmail.com", "generico", "publicado", "csv")]
    assert genericos_sin_web(con, lote_id) == 0  # no se repite


def test_marca_hermana():
    from radar.decisores import _misma_marca

    assert _misma_marca("norvia.es", "norviainmobiliaria.com")
    assert _misma_marca("inmoteral.com", "grupoteral.es")
    assert _misma_marca("jaimecoves-pedrajas.com", "jaimecoves.com")
    assert not _misma_marca("costablancaabogados.es", "inmobiliariacosta.es")
    assert not _misma_marca("consultoriacdc.es", "zaferinmobiliaria.com")
    assert not _misma_marca("inmosol.com", "solinmobiliarias.com")  # núcleo de 3 letras
    assert not _misma_marca("inmobiliaria.es", "inmobiliaria10.es")  # solo una palabra del sector


def test_misma_marca_con_otra_terminacion():
    r = ResultadoDecisores(personas=[Persona(analizar_nombre("Ana Gil Ruiz"), "gerente", "tarjeta", "alta", "u")],
                           publicados=["info@bar-ejemplo.com"], principales=["info@bar-ejemplo.com"])
    deducir_emails(r, "bar-ejemplo.es")
    assert [e["email"] for e in r.emails] == ["ana@bar-ejemplo.com", "info@bar-ejemplo.com"]


def test_marca_con_sufijo_doble():
    from radar.decisores import _misma_marca

    assert _misma_marca("mail.bar.com.es", "bar.es")
    assert not _misma_marca("otra.com.es", "bar.com.es")


def test_buzon_de_gmail_con_el_nombre_de_la_empresa_aunque_la_web_se_llame_distinto():
    # Caso real (inventado aquí): web pisos-ejemplo.com, nombre «LÓPEZ de inmuebles - centro», y el único email
    # de su página de contacto es lopezdeinmuebles@gmail.com.
    # Si solo sale fuera de portada, equipo y contacto, hace falta el nombre para saber que es suyo.
    r = ResultadoDecisores(publicados=["lopezdeinmuebles@gmail.com"], principales=[])
    deducir_emails(r, "pisos-ejemplo.com")
    assert r.emails == []
    deducir_emails(r, "pisos-ejemplo.com", nombre="LÓPEZ de inmuebles - centro")
    assert [(e["email"], e["tipo"]) for e in r.emails] == [("lopezdeinmuebles@gmail.com", "generico")]
    # Un Gmail que no se parece ni a la web ni al nombre solo vale si sale en portada, equipo o contacto.
    r = ResultadoDecisores(publicados=["otracosa@gmail.com"], principales=[])
    deducir_emails(r, "pisos-ejemplo.com", nombre="LÓPEZ de inmuebles - centro")
    assert r.emails == []
    r = ResultadoDecisores(publicados=["otracosa@gmail.com"], principales=["otracosa@gmail.com"])
    deducir_emails(r, "pisos-ejemplo.com", nombre="LÓPEZ de inmuebles - centro")
    assert [e["email"] for e in r.emails] == ["otracosa@gmail.com"]


def test_nombre_de_tabla_generico_no_hace_suyo_un_gmail():
    from radar.decisores import nombres_juntos

    assert nombres_juntos("Inmobiliaria") == set()
    assert {"lopezdeinmuebles", "lopezdeinmueblescentro"} <= nombres_juntos("LÓPEZ de inmuebles - centro")
    assert "lunaclara" in nombres_juntos("Remax Lunaclara")  # sin la franquicia


# --- Auditoría manual del 2026-12-12 (casos reales, con datos inventados) ---------------------

def test_calle_con_don_no_es_el_titular():
    texto = "Inicio\nC/ Don Pedro de Alba, 15\nVillanueva\nDenominación social:\n PEDRO SÁNCHEZ GÓMEZ\nNIF:\n X1234567Z"
    personas, razon, cif = datos_legales(texto, "u")
    assert {p.nombre.completo for p in personas} == {"Pedro Sánchez Gómez"}  # sin «Pedro de Alba»
    assert datos_legales("Calle Don Ramón de la Cruz 4, Murcia", "u")[0] == []
    assert datos_legales("Avda. Doña Berenguela, 3", "u")[0] == []
    # Con el NIF detrás del nombre no es una calle.
    assert {p.nombre.completo for p in datos_legales("Titular: D. Luis Pardo Ruiz, 12345678Z", "u")[0]} == {
        "Luis Pardo Ruiz"}
    # El tratamiento de una persona sigue valiendo.
    assert {p.nombre.completo for p in datos_legales("Titular de la web: D. Juan García López", "u")[0]} == {
        "Juan García López"}


def test_nombres_de_pila_extranjeros_y_en_euskera():
    assert analizar_nombre("VIKTOR PETRENKO").completo == "Viktor Petrenko"
    assert analizar_nombre("Iratxe Etxeberria").completo == "Iratxe Etxeberria"
    assert analizar_nombre("Perrine Saint Martin") is not None


def test_razon_social_junto_al_cif_sin_etiqueta():
    texto = "EJEMPLO Y ASOCIADOS ESTUDIO,CB.\u00a0está domiciliada en la AVENIDA MAYOR, 9, con CIF E98000000.\nInscrita…"
    assert datos_legales(texto, "u")[1:] == ("EJEMPLO Y ASOCIADOS ESTUDIO,CB.", "E98000000")
    texto = "Titular del sitio web\n\n\nEJEMPLO INSTALACIONES, S.L.\nCIF: B98000001\nDomicilio social: Valencia"
    assert datos_legales(texto, "u")[1:] == ("EJEMPLO INSTALACIONES, S.L.", "B98000001")
    texto = "1. Responsable\n\nEjemplo Inmo Consulting S.L., CIF B53000002, Plaza Mayor 1, Murcia"
    assert datos_legales(texto, "u")[1] == "Ejemplo Inmo Consulting S.L."
    texto = "Que sus datos identificativos son:\nEJEMPLOFLAT SL\nCIF: B40000003"
    assert datos_legales(texto, "u")[1] == "EJEMPLOFLAT SL"
    # Sin forma societaria al empezar la línea, no hay razón social (solo el CIF).
    assert datos_legales("Contacte con nosotros, CIF B40000003", "u")[1:] == (None, "B40000003")
    # Una línea larga cortada por la ventana no se toma por su principio.
    larga = "texto " * 60 + "Murcia. Inmo Ejemplo S.L. presta sus servicios con CIF B40000004"
    assert datos_legales(larga, "u")[1] is None


def test_tarjetas_con_el_cargo_encima_y_el_nombre_en_mayusculas():
    from bs4 import BeautifulSoup

    from radar.decisores import personas_de_tarjetas

    def tarjetas(html):
        vistas = [(p.nombre.completo, p.cargo) for p in personas_de_tarjetas(BeautifulSoup(html, "lxml"), "u")]
        return list(dict.fromkeys(vistas))  # el nombre en <h4> y en <strong>: la misma tarjeta

    assert tarjetas("<h4><strong><span>IRATXE ETXEBERRIA</span></strong></h4><p><strong>Dirección general:</strong>"
                    " <span>Iratxe es nuestra fundadora.</span></p>") == [("Iratxe Etxeberria", "Dirección general")]
    assert tarjetas("<div><p>Co-fondatrice · Direction juridique</p><h3>Perrine Dubois</h3><p>Texte.</p></div>"
                    "<div><p>Fondateur · Direction commerciale</p><h3>Tristan Martin</h3><p>Texte.</p></div>") == [
        ("Perrine Dubois", "Co-fondatrice · Direction juridique"), ("Tristan Martin", "Fondateur · Direction commerciale")]
    # El cargo de la tarjeta anterior no pasa a la siguiente.
    assert tarjetas("<h3>Laura Gómez Ruiz</h3><p>Gerente</p><h3>Pedro Sanz Gil</h3><p>Le encanta el mar.</p>") == [
        ("Laura Gómez Ruiz", "Gerente")]


def test_pagina_de_equipo_en_frances():
    from radar.decisores import elegir_paginas
    from radar.descarga.robots import Robots
    from radar.senales.contexto import Contexto, PaginaGuardada

    portada = ('<html><body><a href="/agence-immobiliere-valence/">À propos</a>'
               '<a href="/contact/">Contact</a></body></html>')
    ctx = Contexto(D, "ok", paginas={"portada": PaginaGuardada("portada", f"{BASE}/", 200, portada.encode(), {})})
    elegidas, _notas = elegir_paginas(ctx, Robots(url=None))
    assert ("equipo", f"{BASE}/agence-immobiliere-valence/") in elegidas


def test_email_de_la_franquicia_con_la_marca_y_unico_email_del_dominio():
    # El agente de una franquicia publica su buzón de la franquicia con su marca (la de su web).
    assert _generico(["laura.perez@franquicia-ejemplo.es", "perezlaura@gmail.com"], "lauraperez.com") == [
        "laura.perez@franquicia-ejemplo.es"]
    # El de otra persona en la franquicia, no.
    assert _generico(["ana.gil@franquicia-ejemplo.es"], "lauraperez.com") == []
    # El único email de su dominio, aunque sea de una persona sin apellido.
    assert _generico(["carmen@ejemplo-instalaciones.es"], "ejemplo-instalaciones.es") == [
        "carmen@ejemplo-instalaciones.es"]
    # Con dos de personas en su dominio, el primero de portada, equipo o contacto; si no salen ahí, ninguno.
    assert _generico(["carmen@ejemplo-instalaciones.es", "luis@ejemplo-instalaciones.es"],
                     "ejemplo-instalaciones.es") == ["carmen@ejemplo-instalaciones.es"]
    r = ResultadoDecisores(publicados=["carmen@ejemplo-instalaciones.es", "luis@ejemplo-instalaciones.es"],
                           principales=[])
    deducir_emails(r, "ejemplo-instalaciones.es")
    assert not [e for e in r.emails if e["tipo"] == "generico"]


def test_auditoria_de_emails_no_encontrados():
    # Un genérico con la oficina detrás.
    assert _generico(["infovalencia@casaluna.es", "pedro@casaluna.es"], "casaluna.es") == ["infovalencia@casaluna.es"]
    # El buzón de la marca en el dominio de su franquicia.
    assert _generico(["living@ejemplofranquicia.es"], "ejemplofranquicialiving.com") == ["living@ejemplofranquicia.es"]
    # Dominio parecido sin la ciudad del final.
    assert _generico(["info@casaluna.eu"], "casalunavalencia.com") == ["info@casaluna.eu"]
    assert _generico(["info@fincasmurcia.es"], "fincasvalencia.com") == []  # «fincas» no es una marca
    # Nunca un buzón que nadie lee ni el de la central de la franquicia.
    assert _generico(["lopd@casaluna.es", "ana@casaluna.es", "luis@casaluna.es"], "casaluna.es") == ["ana@casaluna.es"]
    assert _generico(["protecciondatos@casaluna.es"], "casaluna.es") == []
    assert _generico(["numeroverde@franquiciaejemplo.es", "sede.madrid@franquiciaejemplo.es"],
                     "franquiciaejemplo.es") == []
    assert _generico(["numeroverde@franquiciaejemplo.es", "am000@franquiciaejemplo.es"],
                     "oficina1.franquiciaejemplo.es") == ["am000@franquiciaejemplo.es"]


def test_contacto_enlazado_como_trabaja_con_nosotros():
    from radar.decisores import elegir_paginas
    from radar.descarga.robots import Robots
    from radar.senales.contexto import Contexto, PaginaGuardada

    portada = '<html><body><a href="/contacto.html">Trabaja con nosotros</a></body></html>'
    ctx = Contexto(D, "ok", paginas={"portada": PaginaGuardada("portada", f"{BASE}/", 200, portada.encode(), {})})
    elegidas, _notas = elegir_paginas(ctx, Robots(url=None))
    assert ("contacto", f"{BASE}/contacto.html") in elegidas


@respx.mock
def test_razon_social_desconocida_si_el_aviso_legal_no_trae_texto_legal(con, tmp_path, carpeta_datos):
    # La página se pinta con JavaScript, o la web devuelve la portada (con otro HTML) para esa ruta.
    simular_web(respx.mock)
    vacia = b'<html><head><title>Inicio</title></head><body><nav>Aviso legal</nav><div id="app"></div></body></html>'
    respx.get(f"{BASE}/aviso-legal/").respond(200, content=vacia, headers={"content-type": "text/html"})
    lote_id = preparar(con, tmp_path)
    decisores(con, lote_id)
    valor, fila = senal(con, "RAZON_SOCIAL")
    assert valor is None and "texto legal" in fila["evidencia"]
