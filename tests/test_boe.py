"""Índice propio del BORME con los datos abiertos del BOE (docs/03, apartado 1b). Sin internet: el BOE se
simula con respx, con sumarios y documentos inventados que siguen el formato real."""

import asyncio
from datetime import date

import pytest
import respx
from typer.testing import CliRunner

from radar.cli import app
from radar.config import cargar_ficha
from radar.descarga.cache import Cache
from radar.descarga.cliente import ClienteDescarga
from radar.fuentes.boe import (Anuncio, Documento, actos, buscar_sociedad, cargos_vigentes, candidatos_de_cargos,
                               documentos_del_sumario, hoja_de, indexar, leer_documento, nuevo_nombre,
                               planear_indice)
from radar.fuentes.ejecucion import ejecutar_boe
from radar.fuentes.ejecucion import preparar as plan_de
from radar.nombres import nombre_borme, nombre_borme_en_orden, orden_de_nombres

from test_fuentes import AVISO_SIN_CIF, D, emails, montar, personas, simular_web

runner = CliRunner()
FICHA = cargar_ficha("mafix")
BOE = "https://www.boe.es"
TXT = f"{BOE}/diario_borme/txt.php"
LUNES, MARTES, MIERCOLES, JUEVES, VIERNES = (date(2025, 12, d) for d in range(1, 6))
ROBOTS = f"""User-agent: *
Disallow: /diario_borme/xml.php?
Disallow: /borme/dias/2025/12/02/pdfs/BORME-A-2025-2-30.pdf
"""

CONSTITUCION = ("Constitución. Comienzo de operaciones: 1.10.25. Objeto social: Clínica dental. Domicilio: C/ Mayor 1"
                " (MURCIA). Capital: 3.000,00 Euros. Declaración de unipersonalidad. Socio único: JUAN PEREZ GARCIA."
                " Nombramientos. Adm. Unico: JUAN PEREZ GARCIA. Datos registrales. S 8 , H MU 5001, I/A 1 (24.11.25).")
CAMBIO = ("Ceses/Dimisiones. Adm. Unico: JUAN PEREZ GARCIA. Nombramientos. Adm. Solid.: JUAN PEREZ GARCIA;CARLOS MARIA"
          " LOPEZ CASAS. Apoderado: GESTORIA LOPEZ S.L.. Otros conceptos: Cambio del Organo de Administración:"
          " Administrador unico a Administradores solidarios. Cambio de denominación social. SONRISA DENTAL MURCIA SL."
          " Datos registrales. S 8 , H MU5001, I/A 2 (28.11.25).")
APODERADO = "Nombramientos. Apoderado: ANA RUIZ SOLER. Datos registrales. S 8 , H MU 5002, I/A 3 (24.11.25)."
NOMBRES = ("PEREZ", "LOPEZ", "RUIZ", "Juan", "Carlos")


def documento_html(*anuncios):
    cuerpo = "".join(f'<h5 class="articulo">{n} - {s}.</h5><p class="parrafo">{t}</p>' for n, s, t in anuncios)
    return (f'<!DOCTYPE html><html lang="es"><body><div id="textoxslt"><h4>SECCIÓN PRIMERA</h4>{cuerpo}</div>'
            "</body></html>")


def ident(dia, provincia):
    return f"BORME-A-{dia.year}-{dia.day}-{provincia}"


def item(dia, provincia, titulo):
    i = ident(dia, provincia)
    return {"identificador": i, "titulo": titulo, "url_html": f"{TXT}?id={i}",
            "url_pdf": {"szBytes": "1000", "texto": f"{BOE}/borme/dias/{dia:%Y/%m/%d}/pdfs/{i}.pdf"}}


def sumario(dia, *items):
    seccion_a = {"codigo": "A", "nombre": "SECCIÓN PRIMERA. Empresarios. Actos inscritos",
                 "item": items[0] if len(items) == 1 else list(items)}  # un solo item llega como objeto
    seccion_c = {"codigo": "C", "item": {"identificador": f"BORME-C-{dia.year}-1", "url_html": f"{TXT}?id=c"}}
    return {"status": {"code": "200"}, "data": {"sumario": {"metadatos": {"fecha_publicacion": f"{dia:%Y%m%d}"},
                                                           "diario": [{"numero": "1", "seccion": [seccion_a,
                                                                                                    seccion_c]}]}}}


def simular_boe(m, hoy_404=True):
    """Lunes: Murcia (constitución de la clínica y otra sociedad) y Alicante. Martes: Murcia, pero robots.txt
    prohíbe su PDF. Miércoles: festivo (404). Jueves: Murcia (cambio de cargos y de nombre). Viernes: hoy, aún
    sin boletín."""
    m.get(f"{BOE}/robots.txt").respond(200, text=ROBOTS)
    api = f"{BOE}/datosabiertos/api/borme/sumario"
    m.get(f"{api}/{LUNES:%Y%m%d}").respond(200, json=sumario(LUNES, item(LUNES, "30", "MURCIA"),
                                                              item(LUNES, "03", "ALICANTE")))
    m.get(f"{api}/{MARTES:%Y%m%d}").respond(200, json=sumario(MARTES, item(MARTES, "30", "MURCIA")))
    m.get(f"{api}/{MIERCOLES:%Y%m%d}").respond(404, text="<error/>")
    m.get(f"{api}/{JUEVES:%Y%m%d}").respond(200, json=sumario(JUEVES, item(JUEVES, "30", "MURCIA")))
    if hoy_404:
        m.get(f"{api}/{VIERNES:%Y%m%d}").respond(404, text="<error/>")
    lunes = m.get(TXT, params={"id": ident(LUNES, "30")}).respond(200, text=documento_html(
        (100, "CLINICA SONRISA SL", CONSTITUCION), (101, "OTRA EMPRESA SL", APODERADO)))
    martes = m.get(TXT, params={"id": ident(MARTES, "30")}).respond(200, text=documento_html())
    jueves = m.get(TXT, params={"id": ident(JUEVES, "30")}).respond(200, text=documento_html(
        (200, "CLINICA SONRISA SL", CAMBIO)))
    alicante = m.get(TXT, params={"id": ident(LUNES, "03")}).respond(200, text=documento_html())
    return lunes, martes, jueves, alicante


def cliente_boe():
    return ClienteDescarga("pruebas@ejemplo.es", intervalo_minimo=0, espera_reintento=0)


async def _indexar(con, plan, **opciones):
    async with cliente_boe() as cliente:
        return await indexar(con, plan, cliente, **opciones)


def indexar_semana(con, provincias=("Murcia",)):
    plan = planear_indice(con, list(provincias), LUNES, VIERNES)
    return plan, asyncio.run(_indexar(con, plan, hoy=VIERNES))


# --- Lectura -------------------------------------------------------------------------------------

def test_semana_de_prueba():
    assert [d.weekday() for d in (LUNES, VIERNES)] == [0, 4]


def test_sumario_seccion_a_por_provincia():
    datos = sumario(LUNES, item(LUNES, "30", "MURCIA"), item(LUNES, "03", "ALICANTE"), item(LUNES, "99", "ÍNDICE"))
    docs = documentos_del_sumario(datos, LUNES)
    assert [(d.id, d.provincia, d.fecha) for d in docs] == [("BORME-A-2025-1-30", "Murcia", "2025-12-01"),
                                                             ("BORME-A-2025-1-03", "Alicante", "2025-12-01")]
    assert docs[0].url_pdf.endswith("/pdfs/BORME-A-2025-1-30.pdf")
    # Un solo item llega como objeto, no como lista; una URL fuera del BOE no se sigue.
    solo = sumario(LUNES, {**item(LUNES, "30", "MURCIA"), "url_html": "https://otro.es/x"})
    assert documentos_del_sumario(solo, LUNES) == []
    assert len(documentos_del_sumario(sumario(LUNES, item(LUNES, "30", "MURCIA")), LUNES)) == 1


def test_anuncios_hoja_y_cambio_de_nombre():
    anuncios = leer_documento(documento_html((100, "CLINICA SONRISA SL", CONSTITUCION), (200, "OTRA S.L.", CAMBIO)))
    assert [(a.numero, a.sociedad) for a in anuncios] == [(100, "CLINICA SONRISA SL"), (200, "OTRA S.L.")]
    assert [hoja_de(a, "Murcia") for a in anuncios] == ["MU-5001", "MU-5001"]  # "H MU 5001" y "H MU5001"
    assert nuevo_nombre(CAMBIO) == "SONRISA DENTAL MURCIA SL" and nuevo_nombre(CONSTITUCION) is None
    assert hoja_de(Anuncio(1, "SIN DATOS SL", "Nombramientos. Adm. Unico: X Y."), "Murcia") == "Murcia:sin datos"


def test_actos_con_cargos():
    assert actos(CONSTITUCION) == [("socio", [("Socio único", ["JUAN PEREZ GARCIA"])]),
                                   ("alta", [("Adm. Unico", ["JUAN PEREZ GARCIA"])])]
    assert actos(CAMBIO) == [("baja", [("Adm. Unico", ["JUAN PEREZ GARCIA"])]),
                             ("alta", [("Adm. Solid.", ["JUAN PEREZ GARCIA", "CARLOS MARIA LOPEZ CASAS"]),
                                       ("Apoderado", ["GESTORIA LOPEZ S.L"])])]
    texto = ("Disolución. Voluntaria. Nombramientos. Liquidador: ANA RUIZ SOLER. Extinción. Datos registrales. T 1 ,"
             " F 2, S 8, H A 12345, I/A 9.")
    assert [e for e, _ in actos(texto)] == ["disuelta", "alta", "extinguida"]
    assert actos("Depósito de cuentas. Datos registrales. H MU 1.") == []


def test_orden_de_los_nombres_por_documento():
    assert orden_de_nombres(["JUAN PEREZ GARCIA", "CARLOS MARIA LOPEZ CASAS", "MARTIN GARCIA JOSE"]) == "natural"
    assert orden_de_nombres(["IZQUIERDO SANCHEZ JOSE JUAN", "GARCIA LOPEZ MARIA", "JOSE MARTIN"]) == "registro"
    assert orden_de_nombres(["JOSE MARTIN", "INVERSIONES SL"]) is None
    # El propio nombre manda si no deja duda; si no, el orden del documento.
    assert nombre_borme_en_orden("IZQUIERDO SANCHEZ JOSE JUAN", "natural").nombre == "Jose Juan"
    assert nombre_borme_en_orden("MARTIN GARCIA JOSE", "registro").completo == "Jose Martin Garcia"
    assert nombre_borme_en_orden("MARTIN GARCIA JOSE", "natural").nombre == "Martin"
    n = nombre_borme_en_orden("ENCARNACION CRUZ GRIMA AZORIN", None)  # cuatro partes: dos nombres, dos apellidos
    assert (n.nombre, n.apellido1, n.apellido2) == ("Encarnacion Cruz", "Grima", "Azorin")
    assert nombre_borme_en_orden("XABIERT ETXEBERRIA GOÑI", "natural").nombre == "Xabiert"


def test_nombre_borme_sin_slug_ya_no_da_la_vuelta_a_un_nombre_claro():
    n = nombre_borme("CARLOS MARIA LOPEZ CASAS", None)
    assert (n.nombre, n.apellido1, n.apellido2) == ("Carlos Maria", "Lopez", "Casas")
    assert nombre_borme("IZQUIERDO SANCHEZ JOSE JUAN", None).completo == "Jose Juan Izquierdo Sanchez"


def _anuncio(fecha, texto, orden="natural"):
    doc = Documento(f"BORME-A-{fecha}", fecha, "Murcia", f"{TXT}?id={fecha}")
    return doc, Anuncio(1, "CLINICA SONRISA SL", texto), orden


def test_cargos_vigentes_aplicando_los_actos_por_orden():
    estado, cargos = cargos_vigentes([_anuncio("2025-12-01", CONSTITUCION), _anuncio("2025-12-04", CAMBIO)])
    assert estado is None
    assert sorted((c.texto, c.cargo) for c in cargos) == [("CARLOS MARIA LOPEZ CASAS", "administrador solidario"),
                                                          ("JUAN PEREZ GARCIA", "administrador solidario"),
                                                          ("JUAN PEREZ GARCIA", "socio único")]
    candidatos = candidatos_de_cargos(cargos, "SONRISA DENTAL MURCIA SL")
    assert [(c["nombre"].completo, c["cargo"]) for c in candidatos] == [
        ("Juan Perez Garcia", "socio único"), ("Carlos Maria Lopez Casas", "administrador solidario")]
    assert candidatos[0]["detalle"] == ("«Socio único» en el BORME del 2025-12-01 (BORME-A-2025-12-01),"
                                        " SONRISA DENTAL MURCIA SL")
    # Pérdida de la unipersonalidad: el socio único deja de contar; un cese quita solo ese cargo.
    _e, cargos = cargos_vigentes([_anuncio("2025-12-01", CONSTITUCION), _anuncio(
        "2025-12-02", "Pérdida del carácter de unipersonalidad. Ceses/Dimisiones. Adm. Unico: JUAN PEREZ GARCIA."
                      " Nombramientos. Adm. Unico: ANA RUIZ SOLER. Datos registrales. H MU 5001.")])
    assert [(c.texto, c.cargo) for c in cargos] == [("ANA RUIZ SOLER", "administrador único")]
    # Disolución y extinción: nadie; los liquidadores no dirigen la empresa.
    for final in ("Disolución. Voluntaria. Nombramientos. Liquidador: ANA RUIZ SOLER.", "Extinción."):
        estado, cargos = cargos_vigentes([_anuncio("2025-12-01", CONSTITUCION), _anuncio("2025-12-03", final)])
        assert estado in ("disuelta", "extinguida") and cargos == []


# --- Índice --------------------------------------------------------------------------------------

@respx.mock
def test_indexar_guarda_solo_sociedades_y_se_puede_reanudar(con):
    lunes, martes, jueves, alicante = simular_boe(respx.mock)
    plan, r = indexar_semana(con)
    assert [d for d, _p in plan.pendientes] == [VIERNES, JUEVES, MIERCOLES, MARTES, LUNES]
    assert (r.dias, r.sin_boletin, r.documentos, r.anuncios, r.bloqueados, r.errores) == (5, 1, 2, 3, 1, 0)
    assert lunes.called and jueves.called and not martes.called and not alicante.called  # robots y otra provincia
    revisados = {f[0] for f in con.execute("SELECT fecha FROM borme_revisados")}
    assert revisados == {"2025-12-01", "2025-12-02", "2025-12-03", "2025-12-04"}  # hoy no: aún no ha salido
    soc = con.execute("SELECT * FROM borme_sociedades WHERE hoja = 'MU-5001'").fetchone()
    assert (soc["nombre"], soc["provincia"], soc["extinguida"], soc["ultima_fecha"]) == (
        "SONRISA DENTAL MURCIA SL", "Murcia", 0, "2025-12-04")
    assert {f[0] for f in con.execute("SELECT clave FROM borme_nombres WHERE hoja = 'MU-5001'")} == {
        "clinica sonrisa", "sonrisa dental murcia"}
    assert con.execute("SELECT estado FROM borme_documentos WHERE id = ?", (ident(MARTES, "30"),)).fetchone()[0] == \
        "robots"
    # Ningún nombre de persona en el índice.
    for tabla in ("borme_documentos", "borme_revisados", "borme_sociedades", "borme_nombres", "borme_apariciones"):
        for fila in con.execute(f"SELECT * FROM {tabla}"):
            assert not any(n.lower() in str(v).lower() for v in tuple(fila) for n in NOMBRES), (tabla, tuple(fila))
    # Repetir: solo queda hoy, que no se marcó.
    otra = planear_indice(con, ["Murcia"], LUNES, VIERNES)
    assert [d for d, _p in otra.pendientes] == [VIERNES] and otra.ya_revisados == 4
    # Otra provincia: los mismos días, solo para ella.
    assert [p for _d, p in planear_indice(con, ["Murcia", "Alicante"], LUNES, JUEVES).pendientes] == [
        ["Alicante"]] * 4


@respx.mock
def test_indexar_se_para_si_el_boe_pide_esperar(con):
    simular_boe(respx.mock, hoy_404=False)
    respx.get(f"{BOE}/datosabiertos/api/borme/sumario/{VIERNES:%Y%m%d}").respond(429)
    plan, r = indexar_semana(con)
    assert r.parada.startswith("el BOE pidió esperar") and r.sin_hacer == 5 and r.dias == 0
    assert con.execute("SELECT count(*) FROM borme_revisados").fetchone()[0] == 0


@respx.mock
def test_indexar_un_documento_que_falla_se_reintenta(con):
    lunes, *_ = simular_boe(respx.mock)
    lunes.respond(500)
    _plan, r = indexar_semana(con)
    assert r.errores == 1 and r.parada is None
    assert "2025-12-01" not in {f[0] for f in con.execute("SELECT fecha FROM borme_revisados")}
    assert [d for d, _p in planear_indice(con, ["Murcia"], LUNES, JUEVES).pendientes] == [LUNES]


def test_buscar_sociedad_por_razon_social(con):
    with con:
        for hoja, provincia, nombre, extinguida in (("MU-1", "Murcia", "BAR PEPE SL", 0), ("A-1", "Alicante",
                                                    "BAR PEPE SL", 0), ("MU-2", "Murcia", "ACME SL", 1),
                                                    ("MU-3", "Murcia", "ACME SL", 0), ("MU-4", "Murcia", "NUEVO SL", 0)):
            con.execute("INSERT INTO borme_sociedades VALUES (?, ?, ?, ?, '2025-01-01')",
                        (hoja, provincia, nombre, extinguida))
        con.executemany("INSERT INTO borme_nombres VALUES (?, ?)", [
            ("bar pepe", "MU-1"), ("bar pepe", "A-1"), ("acme", "MU-2"), ("acme", "MU-3"), ("viejo", "MU-4"),
            ("nuevo", "MU-4"), ("nuevo", "MU-1")])
    assert buscar_sociedad(con, "Bar Pepe, S.L.", "Murcia")[0] == "MU-1"
    assert buscar_sociedad(con, "Bar Pepe, S.L.", None) == (None, "2 sociedades con esa razón social: no se elige"
                                                                 " ninguna")
    assert buscar_sociedad(con, "ACME SL", "Murcia")[0] == "MU-3"  # la extinguida no cuenta
    assert buscar_sociedad(con, "Viejo SL", "Murcia")[0] == "MU-4"  # por su nombre anterior
    assert buscar_sociedad(con, "Nuevo SL", "Murcia")[0] == "MU-4"  # el que lo tiene como nombre actual
    assert buscar_sociedad(con, "Otra SL", "Murcia")[0] is None


# --- radar borme con el índice propio ------------------------------------------------------------

FILAS = f"web,provincia\n{D},Murcia\n"


@respx.mock
def test_borme_propio_de_principio_a_fin(con, tmp_path, carpeta_datos):
    simular_web(respx.mock, aviso=AVISO_SIN_CIF)
    lunes, _martes, jueves, _alicante = simular_boe(respx.mock)
    lote_id = montar(con, tmp_path, FILAS)
    sin_indice = plan_de(con, lote_id, FICHA, "boe")
    assert sin_indice.objetivos == [] and sin_indice.sin_indice == 1 and sin_indice.provincias_sin_indice == {"Murcia"}
    indexar_semana(con)
    plan = plan_de(con, lote_id, FICHA, "boe")
    assert [(o.tipo, o.consulta, o.provincia) for o in plan.objetivos] == [
        ("razon_social", "CLINICA SONRISA, S.L.", "Murcia")]
    llamadas = lunes.call_count, jueves.call_count
    r = ejecutar_boe(con, lote_id, plan, cliente_boe(), Cache(carpeta_datos))
    assert (r.consultadas, r.con_personas, r.personas, r.creditos, r.elegidas) == (1, 1, 2, 0, 2)
    assert (lunes.call_count, jueves.call_count) == (llamadas[0] + 1, llamadas[1] + 1)  # solo los de esa sociedad

    p = personas(con)
    assert [(f["nombre_completo"], f["cargo"], f["fuente"]) for f in p] == [
        ("Juan Perez Garcia", "socio único", "borme"), ("Carlos Maria Lopez Casas", "administrador solidario", "borme")]
    assert ident(LUNES, "30") in p[0]["detalle"] and p[0]["url_origen"] == f"{TXT}?id={ident(LUNES, '30')}"
    personales = {m for m, f in emails(con).items() if f["tipo"] == "personal"}
    assert {m.split("@")[0].split(".")[0] for m in personales} == {"juan", "carlos"}
    consulta = con.execute("SELECT servicio, resultado, detalle FROM consultas").fetchone()
    assert tuple(consulta) == ("boe", "con_personas", "encontrada por la razón social (hoja MU-5001)")
    assert con.execute("SELECT count(*) FROM creditos").fetchone()[0] == 0  # gratis
    # Repetir: ya tiene persona.
    assert plan_de(con, lote_id, FICHA, "boe").con_persona == 1


@respx.mock
def test_borme_propio_no_encontrada_se_vuelve_a_mirar(con, tmp_path, carpeta_datos):
    simular_web(respx.mock, aviso=AVISO_SIN_CIF.replace("CLINICA SONRISA", "CLINICA DESCONOCIDA"))
    simular_boe(respx.mock)
    lote_id = montar(con, tmp_path, FILAS)
    indexar_semana(con)
    plan = plan_de(con, lote_id, FICHA, "boe")
    r = ejecutar_boe(con, lote_id, plan, cliente_boe(), Cache(carpeta_datos))
    assert (r.consultadas, r.sin_resultado, r.personas) == (1, 1, 0)
    assert con.execute("SELECT resultado FROM consultas").fetchone()[0] == "no_encontrada"
    # No cuesta nada y el índice crece: no cuenta como ya consultada (las de pago, sí).
    assert len(plan_de(con, lote_id, FICHA, "boe").objetivos) == 1


@respx.mock
def test_borme_propio_usa_el_nombre_del_csv_si_es_de_una_sociedad(con, tmp_path, carpeta_datos):
    aviso = AVISO_SIN_CIF.replace("CLINICA SONRISA, S.L.", "la empresa")
    simular_web(respx.mock, aviso=aviso)
    simular_boe(respx.mock)
    lote_id = montar(con, tmp_path, f"web,nombre,provincia\n{D},Sonrisa Dental Murcia SL,Murcia\n")
    indexar_semana(con)
    plan = plan_de(con, lote_id, FICHA, "boe")
    assert [o.consulta for o in plan.objetivos] == ["Sonrisa Dental Murcia SL"]


# --- CLI -----------------------------------------------------------------------------------------

async def _sin_espera(self, clave, intervalo):
    return None


def _entorno_cli(monkeypatch):
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    monkeypatch.setenv("RADAR_CONTACTO", "pruebas@ejemplo.es")
    monkeypatch.setattr("radar.descarga.cliente.Ritmo.esperar", _sin_espera)


@respx.mock
def test_cli_indexar_y_borme_gratis(con, tmp_path, carpeta_datos, monkeypatch):
    _entorno_cli(monkeypatch)
    simular_web(respx.mock, aviso=AVISO_SIN_CIF)
    simular_boe(respx.mock)
    montar(con, tmp_path, FILAS)
    sin = runner.invoke(app, ["borme", "--lote", "l1"])
    assert ("provincias sin indexar (Murcia): no hay nada indexado. Para buscarlas bien: radar indexar-borme"
            " --lote l1") in sin.output
    r = runner.invoke(app, ["indexar-borme", "--lote", "l1", "--desde", "2025-12-01", "--hasta", "2025-12-04",
                            "--si"])
    assert r.exit_code == 0, r.output
    assert "Murcia: sin indexar" in r.output and "Días laborables por revisar: 4" in r.output
    assert "Hecho: 4 días (1 sin boletín) · 2 documentos · 3 anuncios" in r.output
    assert "1 documentos no se leen porque robots.txt" in r.output
    otra = runner.invoke(app, ["indexar-borme", "--provincias", "Murcia", "--desde", "2025-12-01", "--hasta",
                               "2025-12-04"])
    assert "Nada que indexar" in otra.output and "4 días revisados, del 2025-12-01 al 2025-12-04" in otra.output
    b = runner.invoke(app, ["borme", "--lote", "l1", "--sin-actualizar"])  # sin poner al día hasta hoy
    assert b.exit_code == 0, b.output
    assert "Poniendo al día" not in b.output
    assert "BORME (índice propio, gratis)" in b.output
    assert "clinica-sonrisa.es: Juan Perez Garcia (socio único), Carlos Maria Lopez Casas" in b.output


def test_cli_borme_max_creditos_sin_librebor_y_provincia_mala(entorno_basico):
    r = runner.invoke(app, ["borme", "--lote", "l1", "--max-creditos", "5"])
    assert r.exit_code == 2 and "añade --librebor" in r.output
    r = runner.invoke(app, ["borme", "--lote", "l1", "--librebor"])
    assert "Con --librebor hace falta --max-creditos" in r.output
    r = runner.invoke(app, ["indexar-borme", "--provincias", "Murcia,Narnia"])
    assert r.exit_code == 2 and "provincia desconocida: Narnia" in r.output
    r = runner.invoke(app, ["indexar-borme"])
    assert "--provincias Murcia,Alicante" in r.output
    r = runner.invoke(app, ["todo", "--lote", "l1", "--max-creditos", "1", "--borme", "--max-creditos-borme", "2"])
    assert "Elige una forma de buscar en el BORME" in r.output


@pytest.fixture
def entorno_basico(monkeypatch, carpeta_datos):
    _entorno_cli(monkeypatch)


# --- Regresiones de la revisión ------------------------------------------------------------------

@respx.mock
def test_robots_que_pide_esperar_para_sin_romper(con, tmp_path, carpeta_datos):
    respx.get(f"{BOE}/robots.txt").respond(503)
    _plan, r = indexar_semana(con)
    assert r.parada.startswith("no se puede leer robots.txt") and r.dias == 0
    simular_web(respx.mock, aviso=AVISO_SIN_CIF)
    lote_id = montar(con, tmp_path, FILAS)
    with con:
        con.execute("INSERT INTO borme_revisados VALUES ('2025-12-01', 'Murcia', '2025-12-02')")
    plan = plan_de(con, lote_id, FICHA, "boe")
    r = ejecutar_boe(con, lote_id, plan, cliente_boe(), Cache(carpeta_datos))
    assert "robots.txt" in r.parada and r.consultadas == 0 and r.sin_hacer == 1


@respx.mock
def test_un_sumario_sin_seccion_a_no_marca_el_dia(con):
    simular_boe(respx.mock)
    sin_a = sumario(LUNES, item(LUNES, "30", "MURCIA"))
    sin_a["data"]["sumario"]["diario"][0]["seccion"] = [{"codigo": "C", "item": []}]
    respx.get(f"{BOE}/datosabiertos/api/borme/sumario/{LUNES:%Y%m%d}").respond(200, json=sin_a)
    _plan, r = indexar_semana(con)
    assert r.errores == 1
    assert "2025-12-01" not in {f[0] for f in con.execute("SELECT fecha FROM borme_revisados")}


def test_razon_social_unica_aunque_el_domicilio_este_en_otra_provincia(con):
    with con:
        con.execute("INSERT INTO borme_sociedades VALUES ('AL-9', 'Almería', 'SOLO SL', 0, '2025-01-01')")
        con.execute("INSERT INTO borme_nombres VALUES ('solo', 'AL-9')")
    assert buscar_sociedad(con, "Solo, S.L.", "Murcia") == (
        "AL-9", "encontrada por la razón social (hoja AL-9, domicilio social en Almería)")


@respx.mock
def test_empresa_de_provincia_sin_indexar_se_busca_igual(con, tmp_path):
    simular_web(respx.mock, aviso=AVISO_SIN_CIF)
    simular_boe(respx.mock)
    lote_id = montar(con, tmp_path, f"web,provincia\n{D},Alicante\n")
    indexar_semana(con)  # solo Murcia
    plan = plan_de(con, lote_id, FICHA, "boe")
    assert len(plan.objetivos) == 1 and plan.sin_indice == 1 and plan.provincias_sin_indice == {"Alicante"}


def test_al_dia_solo_los_dias_nuevos_de_las_provincias_indexadas(con):
    from datetime import date

    from radar.fuentes.boe import plan_al_dia

    assert plan_al_dia(con, ["Murcia"], date(2025, 12, 10)) is None  # sin indexar: no empieza un índice
    with con:
        con.execute("INSERT INTO borme_revisados VALUES ('2025-12-04', 'Murcia', '2025-12-05')")
        con.execute("INSERT INTO borme_revisados VALUES ('2025-12-05', 'Alicante', '2025-12-06')")
    plan = plan_al_dia(con, ["Alicante", "Murcia", "Valencia"], date(2025, 12, 9))
    assert plan.provincias == ["Alicante", "Murcia"]  # Valencia no está indexada
    # Del 5 al 9 (sin el fin de semana); el 5 solo le falta a Murcia.
    assert plan.pendientes == [(date(2025, 12, 9), ["Alicante", "Murcia"]), (date(2025, 12, 8), ["Alicante", "Murcia"]),
                               (date(2025, 12, 5), ["Murcia"])]
