"""Fase 6: ficha, puntuación, exportación, `radar olvidar` y `radar todo`. Sin internet."""

import csv
import json

import pytest
from typer.testing import CliRunner

from radar.cli import app
from radar.config import cargar_ficha
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.exclusion import anadir
from radar.exportar import exportar
from radar.importar import importar_csv
from radar.olvidar import olvidar
from radar.puntuacion import puntuar
from radar.senales.catalogo import Observacion, catalogo
from radar.senales.ejecucion import guardar_observacion

runner = CliRunner()
META = catalogo()["RUNNING_META_ADS"].nombre

FICHA = """
cliente: prueba
senales_clave: [RUNNING_META_ADS, HIRING_ROLE, 'revision_manual:redes_abandonadas']
senales_apoyo: [SIN_VIDEO]
pesos: {SIN_INSTAGRAM: 3, SIN_VIDEO: 2, INCUMBENT_AGENCY: -2}
umbral_b: 2
descartar_si: [NO_WEBSITE]
exportar_grupos: [A, B]
aceptar_arriesgados: false
municipios: [Murcia]
"""

# dominio: (municipio, señales, emails [(email, tipo, estado)])
CASOS = {
    "a.es": ("Murcia", {"RUNNING_META_ADS": True}, [("ana@a.es", "personal", "verificado")]),
    "b.es": ("murcia", {"SIN_VIDEO": True, "SIN_INSTAGRAM": True}, [("bea@b.es", "personal", "verificado")]),
    "c.es": ("Murcia", {"INCUMBENT_AGENCY": "Agencia X"}, [("carlos@c.es", "personal", "verificado")]),
    "d.es": ("Murcia", {"RUNNING_META_ADS": True}, [("info@d.es", "generico", None)]),
    "e.es": ("Murcia", {"RUNNING_META_ADS": True}, [("eva@e.es", "personal", "arriesgado")]),
    "f.es": ("Murcia", {"RUNNING_META_ADS": True}, [("fran@f.es", "personal", "invalido"),
                                                     ("fran.gil@f.es", "personal", "desconocido")]),
    "g.es": ("Murcia", {"RUNNING_META_ADS": True}, [("gema@g.es", "personal", "verificado")]),  # email excluido
    "h.es": ("Murcia", {"RUNNING_META_ADS": True}, [("hugo@h.es", "personal", "verificado")]),  # dominio excluido
    "i.es": ("Murcia", {"NO_WEBSITE": True}, [("ines@i.es", "personal", "verificado")]),  # señal de descartar_si
    "j.es": ("Madrid", {"RUNNING_META_ADS": True}, [("juan@j.es", "personal", "verificado")]),
    "k.es": ("Murcia", {"RUNNING_META_ADS": True}, [("kike@k.es", "personal", None)]),
    "l.es": ("", {}, [("luis@l.es", "personal", "verificado")]),  # sin municipio + revisión manual
}


@pytest.fixture
def lote(con, tmp_path, monkeypatch):
    clientes = tmp_path / "clientes"
    clientes.mkdir()
    (clientes / "prueba.yaml").write_text(FICHA, encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(clientes))
    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    filas = ["web;nombre;municipio;notas"] + [f"{d};Empresa {d};{m};nota {d}" for d, (m, _s, _e) in CASOS.items()]
    filas.append(";Bar sin web;Murcia;sin web")
    csv_entrada = tmp_path / "e.csv"
    csv_entrada.write_text("\n".join(filas) + "\n", encoding="utf-8")
    importar_csv(con, csv_entrada, "prueba", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok', perfil_en = ? WHERE dominio IS NOT NULL", (ahora(),))
        for dominio, (_m, senales, emails) in CASOS.items():
            empresa_id = con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]
            for id_senal, valor in senales.items():
                guardar_observacion(con, empresa_id, id_senal, Observacion(valor, f"evidencia de {id_senal}", None,
                                                                           "alta"), False)
            for email, tipo, estado in emails:
                persona_id = None
                if tipo == "personal":
                    nombre = email.split("@")[0].split(".")[0].capitalize()
                    persona_id = con.execute(
                        "INSERT INTO personas (empresa_id, nombre_completo, nombre, apellido1, apellido2, cargo,"
                        " prioridad_cargo, extraida_en) VALUES (?, ?, ?, 'Gil', 'Ruiz', 'gerente', 1, ?)",
                        (empresa_id, f"{nombre} Gil Ruiz", nombre, ahora())).lastrowid
                con.execute(
                    "INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, estado_verificacion,"
                    " verificador, verificado_en) VALUES (?, ?, ?, ?, 'deducido', ?, 'simulado', ?)",
                    (empresa_id, persona_id, email, tipo, estado, ahora() if estado else None))
        l_id = con.execute("SELECT id FROM empresas WHERE dominio = 'l.es'").fetchone()[0]
        con.execute("INSERT INTO revisiones_manuales (empresa_id, campo, valor, nota, autor, revisada_en)"
                    " VALUES (?, 'redes_abandonadas', 'sí', 'último post de 2023', 'pablo', ?)", (l_id, ahora()))
    anadir(con, "email", "gema@g.es", "pidió baja", "manual")
    anadir(con, "dominio", "h.es", "pidió baja", "manual")
    return lote_id


def grupos(resultados):
    return {(r.empresa.fila["dominio"] or "sin web"): r.grupo for r in resultados}


def leer_csv(ruta, separador=","):
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        return list(csv.DictReader(archivo, delimiter=separador))


def test_grupos_y_motivos(con, lote):
    """El grupo mide el potencial; el contacto va aparte (2026-12-08). Sin web o sin email no descarta."""
    resultados = puntuar(con, lote, cargar_ficha("prueba"), "prueba")
    assert grupos(resultados) == {
        "a.es": "A", "l.es": "A", "b.es": "B", "c.es": "C", "d.es": "A", "e.es": "A", "f.es": "A", "g.es": "A",
        "h.es": "descartada", "i.es": "descartada", "j.es": "descartada", "k.es": "A", "sin web": "C",
    }
    contactos = {(r.empresa.fila["dominio"] or "sin web"): r.contacto for r in resultados}
    assert contactos == {
        "a.es": "listo", "l.es": "listo", "b.es": "listo", "c.es": "listo", "d.es": "generico", "e.es": "arriesgado",
        "f.es": "sin_email", "g.es": "sin_email", "h.es": "sin_email", "i.es": "listo", "j.es": "listo",
        "k.es": "por_verificar", "sin web": "sin_email",
    }
    motivos = {(r.empresa.fila["dominio"] or "sin web"): r.motivo for r in resultados}
    assert motivos["a.es"].startswith("A: ")
    assert "encaje 5" in motivos["b.es"]
    assert motivos["c.es"].startswith("C: encaje bajo") and "-2" in motivos["c.es"]
    assert "contacto: solo email genérico" in motivos["d.es"]
    assert "arriesgado" in motivos["e.es"]
    assert "contacto: sin email: inválidos" in motivos["f.es"]
    assert motivos["h.es"] == "excluida (lista de exclusión)"
    assert motivos["i.es"].startswith(catalogo()["NO_WEBSITE"].nombre)
    assert "fuera de zona: Madrid" in motivos["j.es"]
    assert "sin verificar" in motivos["k.es"]
    assert "revisión manual" in motivos["l.es"]
    assert "contacto: sin email: sin web" in motivos["sin web"]
    guardadas = con.execute("SELECT COUNT(*), COUNT(contacto) FROM puntuaciones WHERE lote_id = ?", (lote,)).fetchone()
    assert tuple(guardadas) == (len(CASOS) + 1, len(CASOS) + 1)


def test_smartlead_solo_lleva_emails_verificados_y_no_excluidos(con, lote, tmp_path):
    """Criterio de la fase 6: ningún email excluido, inválido o sin verificar sale en smartlead.csv."""
    r = exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    filas = leer_csv(tmp_path / "exportaciones" / "l1" / "smartlead.csv")
    assert {f["email"] for f in filas} == {"ana@a.es", "luis@l.es", "bea@b.es"}
    for f in filas:
        fila = con.execute("SELECT estado_verificacion FROM emails WHERE email = ?", (f["email"],)).fetchone()
        assert fila[0] == "verificado"
        assert not con.execute("SELECT 1 FROM exclusiones WHERE valor IN (?, ?)",
                               (f["email"], f["email"].split("@")[1])).fetchone()
    ana = next(f for f in filas if f["email"] == "ana@a.es")
    assert (ana["first_name"], ana["last_name"], ana["grupo"]) == ("Ana", "Gil Ruiz", "A")
    assert ana["senal_principal"] == META
    assert ana["evidencia"] == "evidencia de RUNNING_META_ADS"
    assert list(filas[0]) == ["email", "first_name", "last_name", "company_name", "website", "cargo", "grupo",
                              "senal_principal", "evidencia", "redes", "municipio", "servicio", "plantilla",
                              "dato_1", "dato_2", "oferta_entrada", "sector", "origen_contacto"]
    assert ana["origen_contacto"] == "web de la empresa"
    assert r.filas_smartlead == 3
    registrados = {f[0] for f in con.execute(
        "SELECT m.email FROM exportaciones x JOIN emails m ON m.id = x.email_id WHERE x.lote_id = ?", (lote,))}
    assert registrados == {"ana@a.es", "luis@l.es", "bea@b.es"}


def test_no_se_repiten_contactos_y_se_guarda_el_anterior(con, lote, tmp_path):
    ficha = cargar_ficha("prueba")
    exportar(con, lote, "l1", ficha, "prueba")
    r = exportar(con, lote, "l1", ficha, "prueba")
    carpeta = tmp_path / "exportaciones" / "l1"
    assert r.filas_smartlead == 0 and r.ya_exportados == 3 and r.anterior.startswith("smartlead-")
    assert len(leer_csv(carpeta / r.anterior)) == 3  # el primero sigue ahí
    assert exportar(con, lote, "l1", ficha, "prueba", repetir=True).filas_smartlead == 3


def test_arriesgados_si_la_ficha_lo_acepta(con, lote, tmp_path, monkeypatch):
    clientes = tmp_path / "clientes"
    (clientes / "prueba.yaml").write_text(FICHA.replace("aceptar_arriesgados: false", "aceptar_arriesgados: true"),
                                          encoding="utf-8")
    resultados = puntuar(con, lote, cargar_ficha("prueba"), "prueba")
    e = next(r for r in resultados if r.empresa.fila["dominio"] == "e.es")
    assert (e.grupo, e.contacto) == ("A", "listo")


def test_completo_y_descartes(con, lote, tmp_path):
    with con:
        a = con.execute("SELECT id FROM empresas WHERE dominio = 'a.es'").fetchone()[0]
        guardar_observacion(con, a, "SIN_VIDEO", Observacion(True, "=HYPERLINK(\"x\")", None, "alta"), False)
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    carpeta = tmp_path / "exportaciones" / "l1"
    assert (carpeta / "completo.csv").read_bytes().startswith(b"\xef\xbb\xbf")  # BOM para Excel
    completo = {f["dominio"]: f for f in leer_csv(carpeta / "completo.csv", ";")}
    assert len(completo) == len(CASOS) + 1
    assert completo["a.es"]["persona1"] == "Ana Gil Ruiz" and completo["a.es"]["estado_email1"] == "verificado"
    assert completo["a.es"]["csv_notas"] == "nota a.es"  # las columnas propias del CSV vuelven
    assert completo["h.es"]["persona1"] == "" and completo["h.es"]["email1"] == ""  # nada de una excluida
    assert completo["g.es"]["email1"] == ""  # ni un email excluido
    assert completo["a.es"][META] == "sí" and completo["k.es"]["email1"] == "kike@k.es"
    assert (completo["d.es"]["grupo"], completo["d.es"]["contacto"]) == ("A", "generico")
    descartes = {f["dominio"]: f for f in leer_csv(carpeta / "descartes.csv", ";")}
    assert set(descartes) == {"h.es", "i.es", "j.es"}  # sin web o sin email ya no descarta
    assert descartes["j.es"]["motivo"] == "fuera de zona: Madrid"


def test_celdas_que_parecen_formulas(con, lote, tmp_path):
    from radar.exportar import _celda_excel

    assert _celda_excel("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert _celda_excel("+34 968") == "'+34 968" and _celda_excel("normal") == "normal"


def test_olvidar(con, lote, tmp_path, carpeta_datos):
    cache = Cache(carpeta_datos)
    a = con.execute("SELECT id FROM empresas WHERE dominio = 'a.es'").fetchone()[0]
    with con:
        cache.guardar(con, a, "https://a.es/equipo", "equipo", 200, "<p>Ana Gil Ruiz, gerente</p>".encode())
        cache.guardar(con, a, "https://a.es/", "portada", 200, b"<p>Bienvenidos</p>")
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    r = olvidar(con, cache, "ANA@a.es")
    assert (r.encontrado, r.personas, r.emails, r.paginas, r.portada_borrada) == (True, 1, 1, 1, False)
    assert not con.execute("SELECT 1 FROM personas WHERE nombre_completo = 'Ana Gil Ruiz'").fetchone()
    assert not con.execute("SELECT 1 FROM emails WHERE email = 'ana@a.es'").fetchone()
    assert con.execute("SELECT origen FROM exclusiones WHERE valor = 'ana@a.es'").fetchone()[0] == "olvidar"
    assert con.execute("SELECT ruta_cache FROM paginas WHERE tipo = 'equipo'").fetchone()[0] is None
    assert con.execute("SELECT ruta_cache FROM paginas WHERE tipo = 'portada' AND empresa_id = ?",
                       (a,)).fetchone()[0] is not None
    carpeta = tmp_path / "exportaciones" / "l1"
    assert "ana@a.es" not in (carpeta / "smartlead.csv").read_text(encoding="utf-8")
    texto = (carpeta / "completo.csv").read_text(encoding="utf-8-sig")
    assert "Ana Gil Ruiz" not in texto and "ana@a.es" not in texto and "Bea Gil Ruiz" in texto
    assert len(r.archivos) == 2
    # Tras olvidarla, la empresa ya no tiene email utilizable.
    a = next(x for x in puntuar(con, lote, cargar_ficha("prueba"), "prueba") if x.empresa.fila["dominio"] == "a.es")
    assert (a.grupo, a.contacto) == ("A", "sin_email")  # sigue teniendo potencial, pero ya no hay a quién escribir


def test_olvidar_un_email_desconocido_solo_lo_excluye(con, carpeta_datos):
    r = olvidar(con, Cache(carpeta_datos), "nadie@x.es")
    assert not r.encontrado and not r.ya_excluido
    assert olvidar(con, Cache(carpeta_datos), "nadie@x.es").ya_excluido


# --- Comandos ---------------------------------------------------------------------------------

def test_cli_puntuar_exportar_y_olvidar(con, lote, tmp_path):
    resultado = runner.invoke(app, ["puntuar", "--lote", "l1", "--detalle"])
    assert resultado.exit_code == 0, resultado.output
    assert "A 7 · B 1 · C 2 · descartada 3" in resultado.output and "j.es: descartada · fuera de zona" in resultado.output
    resultado = runner.invoke(app, ["exportar", "--lote", "l1"])
    assert resultado.exit_code == 0, resultado.output
    assert "smartlead.csv  3 contactos" in resultado.output
    resultado = runner.invoke(app, ["olvidar", "--email", "bea@b.es"], input="n\n")
    assert "Cancelado" in resultado.output
    resultado = runner.invoke(app, ["olvidar", "--email", "bea@b.es", "--si"])
    assert resultado.exit_code == 0 and "1 persona(s)" in resultado.output


def test_cli_importar_exige_ficha(carpeta_datos, tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_CLIENTES", str(tmp_path))
    csv_entrada = tmp_path / "e.csv"
    csv_entrada.write_text("web\na.es\n", encoding="utf-8")
    resultado = runner.invoke(app, ["importar", str(csv_entrada), "--cliente", "nadie", "--lote", "x"])
    assert resultado.exit_code == 2 and "No existe la ficha del cliente nadie" in resultado.output


def test_cli_todo_ejecuta_las_fases_en_orden(monkeypatch):
    import radar.cli as cli

    llamadas = []
    for nombre in ("buscar_web", "perfil", "senales", "decisores", "direcciones", "verificar", "exportar"):
        monkeypatch.setattr(cli, nombre, lambda _n=nombre, **opciones: llamadas.append((_n, opciones)))
    resultado = runner.invoke(app, ["todo", "--lote", "l1", "--max-creditos", "50", "--si"])
    assert resultado.exit_code == 0, resultado.output
    assert [n for n, _o in llamadas] == ["buscar_web", "perfil", "senales", "decisores", "senales", "direcciones",
                                         "verificar", "exportar"]
    assert llamadas[6][1]["max_creditos"] == 50 and llamadas[6][1]["si"] is True
    assert json.dumps(llamadas[0][1]["lote"]) == '"l1"'


# --- Hallazgos de la revisión --------------------------------------------------------------------

def _id(con, dominio):
    return con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]


def test_senales_de_confianza_baja_no_cuentan(con, lote):
    with con:
        guardar_observacion(con, _id(con, "a.es"), "RUNNING_META_ADS", Observacion(True, "x", None, "baja"), False)
        guardar_observacion(con, _id(con, "b.es"), "SIN_INSTAGRAM", Observacion(True, "x", None, "baja"), False)
    resultados = puntuar(con, lote, cargar_ficha("prueba"), "prueba")
    motivos = {r.empresa.fila["dominio"]: r.motivo for r in resultados}
    assert grupos(resultados)["a.es"] == "C" and "confianza baja" in motivos["a.es"]
    assert grupos(resultados)["b.es"] == "B" and "encaje 2" in motivos["b.es"]  # solo SIN_VIDEO


def test_web_caida_no_descarta(con, lote):
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'caida' WHERE dominio IN ('a.es', 'c.es')")
        con.execute("DELETE FROM emails WHERE email = 'carlos@c.es'")
    por_dominio = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}
    assert (por_dominio["a.es"].grupo, por_dominio["a.es"].contacto) == ("A", "listo")
    assert (por_dominio["c.es"].grupo, por_dominio["c.es"].contacto) == ("C", "sin_email")
    assert "contacto: sin email: web caída" in por_dominio["c.es"].motivo


def test_completo_no_lleva_el_nombre_de_quien_pidio_la_baja(con, lote, tmp_path):
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    completo = {f["dominio"]: f for f in leer_csv(tmp_path / "exportaciones" / "l1" / "completo.csv", ";")}
    assert completo["g.es"]["persona1"] == "" and completo["g.es"]["cargo1"] == ""


def test_smartlead_sin_formulas_en_textos_de_la_web(con, lote, tmp_path):
    with con:
        con.execute("UPDATE empresas SET nombre = '=cmd()' WHERE dominio = 'a.es'")
        guardar_observacion(con, _id(con, "a.es"), "RUNNING_META_ADS",
                            Observacion(True, "@SUM(1)", None, "alta"), False)
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    ana = next(f for f in leer_csv(tmp_path / "exportaciones" / "l1" / "smartlead.csv") if f["email"] == "ana@a.es")
    assert ana["company_name"] == "cmd()" and ana["evidencia"] == "SUM(1)"


def test_una_persona_no_sale_dos_veces_con_otro_email(con, lote, tmp_path):
    ficha = cargar_ficha("prueba")
    exportar(con, lote, "l1", ficha, "prueba")
    with con:
        persona = con.execute("SELECT persona_id FROM emails WHERE email = 'ana@a.es'").fetchone()[0]
        con.execute("UPDATE emails SET estado_verificacion = 'invalido' WHERE email = 'ana@a.es'")
        con.execute("INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, estado_verificacion)"
                    " VALUES (?, ?, 'ana.gil@a.es', 'personal', 'deducido', 'verificado')", (_id(con, "a.es"), persona))
    r = exportar(con, lote, "l1", ficha, "prueba")
    assert r.filas_smartlead == 0


def test_olvidar_no_toca_a_un_homonimo_de_otra_empresa(con, lote, tmp_path, carpeta_datos):
    with con:
        con.execute("INSERT INTO personas (empresa_id, nombre_completo, nombre, apellido1, apellido2, cargo,"
                    " prioridad_cargo, extraida_en) VALUES (?, 'Ana Gil Ruiz', 'Ana', 'Gil', 'Ruiz', 'socia', 2, ?)",
                    (_id(con, "b.es"), ahora()))
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    olvidar(con, Cache(carpeta_datos), "ana@a.es")
    completo = {f["dominio"]: f for f in leer_csv(tmp_path / "exportaciones" / "l1" / "completo.csv", ";")}
    assert completo["a.es"]["persona1"] == ""
    assert completo["b.es"]["persona2"] == "Ana Gil Ruiz"


def test_un_fallo_al_exportar_no_aparta_el_smartlead_anterior(con, lote, tmp_path, monkeypatch):
    import radar.exportar as exp

    ficha = cargar_ficha("prueba")
    exportar(con, lote, "l1", ficha, "prueba")

    def falla(*_a, **_k):
        raise RuntimeError("fallo")

    monkeypatch.setattr(exp, "_filas_completo", falla)
    with pytest.raises(RuntimeError):
        exportar(con, lote, "l1", ficha, "prueba", repetir=True)
    carpeta = tmp_path / "exportaciones" / "l1"
    assert len(leer_csv(carpeta / "smartlead.csv")) == 3
    assert not list(carpeta.glob("smartlead-*.csv"))
