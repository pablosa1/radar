"""Plan B (`alternativa_generico` en la ficha): escribir al genérico verificado de la empresa a la atención
de quien decide, cuando su email no se puede usar. Sin internet: verificador simulado."""

import pytest

from radar.config import cargar_ficha
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.exclusion import anadir, email_excluido
from radar.exportar import exportar
from radar.importar import importar_csv
from radar.olvidar import olvidar
from radar.puntuacion import puntuar
from radar.senales.catalogo import Observacion
from radar.senales.ejecucion import guardar_observacion
from radar.verificacion import ejecutar_verificacion, preparar

from test_fase6 import leer_csv
from test_verificacion import Simulado

FICHA = """
cliente: prueba
senales_clave: [RUNNING_META_ADS]
pesos: {SIN_INSTAGRAM: 3}
umbral_b: 2
exportar_grupos: [A, B]
alternativa_generico: true
"""

# dominio: (señales, persona?, emails [(email, tipo, estado)])
CASOS = {
    "p.es": ({"RUNNING_META_ADS": True}, True, [("pedro@p.es", "personal", "invalido"),
                                                 ("info@p.es", "generico", "verificado")]),
    "q.es": ({"SIN_INSTAGRAM": True}, True, [("info@q.es", "generico", "verificado")]),  # sin email deducido
    "r.es": ({"RUNNING_META_ADS": True}, True, [("rosa@r.es", "personal", "invalido"),
                                                 ("info@r.es", "generico", None)]),  # genérico sin verificar
    "s.es": ({"RUNNING_META_ADS": True}, True, [("sara@s.es", "personal", "verificado"),
                                                 ("info@s.es", "generico", "verificado")]),
    "t.es": ({"RUNNING_META_ADS": True}, False, [("info@t.es", "generico", "verificado")]),  # sin persona
    "u.es": ({"RUNNING_META_ADS": True}, True, [("ursula@u.es", "personal", "invalido"),
                                                 ("info@u.es", "generico", "verificado")]),  # pidió la baja
    "v.es": ({}, True, [("vera@v.es", "personal", "invalido"), ("info@v.es", "generico", "verificado")]),
}


def _ficha(tmp_path, monkeypatch, texto):
    clientes = tmp_path / "clientes"
    clientes.mkdir(exist_ok=True)
    (clientes / "prueba.yaml").write_text(texto, encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(clientes))


@pytest.fixture
def lote(con, tmp_path, monkeypatch):
    _ficha(tmp_path, monkeypatch, FICHA)
    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    entrada = tmp_path / "e.csv"
    entrada.write_text("web;nombre\n" + "".join(f"{d};Empresa {d}\n" for d in CASOS), encoding="utf-8")
    importar_csv(con, entrada, "prueba", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok', perfil_en = ? WHERE dominio IS NOT NULL", (ahora(),))
        for dominio, (senales, con_persona, emails) in CASOS.items():
            empresa_id = con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]
            for id_senal, valor in senales.items():
                guardar_observacion(con, empresa_id, id_senal, Observacion(valor, f"evidencia de {id_senal}", None,
                                                                           "alta"), False)
            persona_id = None
            if con_persona:
                nombre = dominio[0].upper() + "ablo"
                persona_id = con.execute(
                    "INSERT INTO personas (empresa_id, nombre_completo, nombre, apellido1, apellido2, cargo,"
                    " prioridad_cargo, es_probable_dueno, fuente, extraida_en) VALUES (?, ?, ?, 'Gil', 'Ruiz',"
                    " 'administrador único', 1, 1, 'borme', ?)",
                    (empresa_id, f"{nombre} Gil Ruiz", nombre, ahora())).lastrowid
            for email, tipo, estado in emails:
                con.execute(
                    "INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, estado_verificacion,"
                    " verificador, verificado_en) VALUES (?, ?, ?, ?, ?, ?, 'simulado', ?)",
                    (empresa_id, persona_id if tipo == "personal" else None, email, tipo,
                     "deducido" if tipo == "personal" else "publicado", estado, ahora() if estado else None))
    anadir(con, "email", "ursula@u.es", "pidió baja", "manual")
    return lote_id


def test_grupo_alternativo_solo_con_persona_y_generico_verificado(con, lote):
    resultados = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}
    assert {d: (r.grupo, r.alternativa, r.contacto) for d, r in resultados.items()} == {
        "p.es": ("A", "A", "plan_b"), "q.es": ("B", "B", "plan_b"), "r.es": ("A", None, "generico"),
        "s.es": ("A", None, "listo"), "t.es": ("A", None, "generico"), "u.es": ("A", None, "generico"),
        "v.es": ("C", None, "plan_b")}
    assert "contacto: genérico verificado, a la atención de quien decide" in resultados["p.es"].motivo
    assert "Pablo" not in resultados["p.es"].motivo  # el motivo no lleva nombres
    assert resultados["p.es"].alternativa_email.email == "info@p.es"


def test_sin_la_opcion_no_hay_plan_b(con, lote, tmp_path, monkeypatch):
    _ficha(tmp_path, monkeypatch, FICHA.replace("alternativa_generico: true", ""))
    ficha = cargar_ficha("prueba")
    assert all(r.alternativa is None for r in puntuar(con, lote, ficha, "prueba"))
    r = exportar(con, lote, "l1", ficha, "prueba")
    assert r.filas_alternativa is None and not (tmp_path / "exportaciones" / "l1" / "smartlead_generico.csv").exists()


def test_exportar_el_generico_a_la_atencion_de_quien_decide(con, lote, tmp_path):
    ficha = cargar_ficha("prueba")
    r = exportar(con, lote, "l1", ficha, "prueba")
    carpeta = tmp_path / "exportaciones" / "l1"
    filas = leer_csv(carpeta / "smartlead_generico.csv")
    assert [(f["email"], f["first_name"], f["last_name"], f["grupo"]) for f in filas] == [
        ("info@p.es", "Pablo", "Gil Ruiz", "A"), ("info@q.es", "Qablo", "Gil Ruiz", "B")]
    assert filas[0]["origen_contacto"] == "BORME (Registro Mercantil); email: genérico de la empresa"
    assert filas[0]["cargo"] == "administrador único"
    assert [f["email"] for f in leer_csv(carpeta / "smartlead.csv")] == ["sara@s.es"]
    completo = {f["dominio"]: f for f in leer_csv(carpeta / "completo.csv", ";")}
    assert (completo["p.es"]["grupo"], completo["p.es"]["alternativa"], completo["p.es"]["contacto"]) == (
        "A", "A", "plan_b")
    assert r.filas_alternativa == 2 and r.filas_smartlead == 1
    registradas = con.execute("SELECT m.email, x.persona_id IS NOT NULL FROM exportaciones x JOIN emails m"
                              " ON m.id = x.email_id ORDER BY m.email").fetchall()
    assert [tuple(f) for f in registradas] == [("info@p.es", 1), ("info@q.es", 1), ("sara@s.es", 1)]

    # Otra vez: nada se repite y el archivo anterior se guarda con su fecha.
    otra = exportar(con, lote, "l1", ficha, "prueba")
    assert (otra.filas_alternativa, otra.filas_smartlead, otra.ya_exportados) == (0, 0, 3)
    assert len(list(carpeta.glob("smartlead_generico-*.csv"))) == 1

    # Más tarde aparece el email de Pablo, verificado: no se le escribe otra vez por el otro camino.
    with con:
        con.execute("UPDATE emails SET estado_verificacion = 'verificado' WHERE email = 'pedro@p.es'")
    tercera = exportar(con, lote, "l1", ficha, "prueba")
    assert tercera.filas_smartlead == 0 and tercera.ya_exportados >= 1
    assert exportar(con, lote, "l1", ficha, "prueba", repetir=True).filas_smartlead == 2


def test_verificar_el_generico_solo_si_la_persona_no_sale(con, lote):
    with con:  # todo sin verificar, como recién salido de `radar decisores`
        con.execute("UPDATE emails SET estado_verificacion = NULL, verificado_en = NULL")
    sin = preparar(con, lote)
    assert sin.alternativas == 0 and all(p.tipo == "personal" for p in sin.pendientes)
    plan = preparar(con, lote, alternativa=True)
    genericos = [p for p in plan.pendientes if p.alternativa]
    # Al final, uno por empresa con persona (también q.es, sin email deducido); nunca u.es (pidió la baja).
    assert [p.email for p in genericos] == ["info@p.es", "info@q.es", "info@r.es", "info@s.es", "info@v.es"]
    assert plan.pendientes[-len(genericos):] == genericos and plan.alternativas == 5
    respuestas = {"pedro@p.es": "invalido", "rosa@r.es": "desconocido", "sara@s.es": "verificado",
                  "vera@v.es": "invalido"}
    v = Simulado(respuestas)
    r = ejecutar_verificacion(con, lote, v, plan, max_creditos=50)
    # s.es tiene ya a Sara verificada: su genérico no se paga.
    assert "info@s.es" not in v.llamadas and {"info@p.es", "info@q.es", "info@r.es", "info@v.es"} <= set(v.llamadas)
    assert r.saltados == 1
    # Otra vez: ya están en la caché.
    assert preparar(con, lote, alternativa=True).alternativas == 0


def test_olvidar_por_el_generico_borra_a_quien_se_nombro(con, lote, tmp_path, carpeta_datos):
    ficha = cargar_ficha("prueba")
    exportar(con, lote, "l1", ficha, "prueba")
    r = olvidar(con, Cache(carpeta_datos), "info@p.es")
    assert r.encontrado and r.personas == 1
    assert con.execute("SELECT count(*) FROM personas WHERE nombre_completo = 'Pablo Gil Ruiz'").fetchone()[0] == 0
    assert email_excluido(con, "info@p.es") and email_excluido(con, "pedro@p.es")
    carpeta = tmp_path / "exportaciones" / "l1"
    assert [f["email"] for f in leer_csv(carpeta / "smartlead_generico.csv")] == ["info@q.es"]
    completo = (carpeta / "completo.csv").read_text(encoding="utf-8-sig")
    assert "Pablo Gil Ruiz" not in completo and "info@p.es" not in completo


def test_olvidar_a_la_persona_quita_su_fila_del_plan_b(con, lote, tmp_path, carpeta_datos):
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    olvidar(con, Cache(carpeta_datos), "pedro@p.es")
    carpeta = tmp_path / "exportaciones" / "l1"
    assert [f["email"] for f in leer_csv(carpeta / "smartlead_generico.csv")] == ["info@q.es"]


def test_no_se_paga_otro_generico_si_ya_hay_uno_verificado(con, lote):
    empresa_id = con.execute("SELECT id FROM empresas WHERE dominio = 'p.es'").fetchone()[0]
    with con:
        con.execute("INSERT INTO emails (empresa_id, email, tipo, origen) VALUES (?, 'contacto@p.es', 'generico',"
                    " 'publicado')", (empresa_id,))
    plan = preparar(con, lote, alternativa=True)
    assert "contacto@p.es" not in [p.email for p in plan.pendientes]


def test_verificar_con_una_ficha_mala_sigue_sin_plan_b(con, lote, tmp_path, monkeypatch):
    import respx
    from typer.testing import CliRunner

    from radar.cli import app

    (tmp_path / "clientes" / "prueba.yaml").write_text(FICHA + "campo_que_no_existe: 1\n", encoding="utf-8")
    monkeypatch.setattr("radar.cli.cargar_env", lambda: None)
    monkeypatch.setenv("REOON_API_KEY", "clave-de-prueba")
    with con:
        con.execute("UPDATE emails SET estado_verificacion = NULL, verificado_en = NULL WHERE email = 'pedro@p.es'")
    with respx.mock:
        respx.get("https://emailverifier.reoon.com/api/v1/check-account-balance/").respond(
            200, json={"status": "success", "remaining_daily_credits": 0, "remaining_instant_credits": 9})
        r = CliRunner().invoke(app, ["verificar", "--lote", "l1", "--max-creditos", "5"], input="n\n")
    assert r.exit_code == 0, r.output
    assert "Aviso: no se puede leer la ficha del cliente" in r.output and "Cancelado" in r.output
