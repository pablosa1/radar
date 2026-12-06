"""Fase 5: verificadores con respuestas simuladas (respx) y la fase completa. Sin internet ni créditos."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from typer.testing import CliRunner

from radar.cli import app
from radar.db import ahora
from radar.exclusion import anadir
from radar.importar import importar_csv
from radar.verificacion import ejecutar_verificacion, preparar
from radar.verificadores import crear_verificador
from radar.verificadores.base import (
    ErrorVerificador,
    ResultadoVerificacion,
    SinCreditos,
    Verificador,
)
from radar.verificadores.hunter import Hunter
from radar.verificadores.reacher import Reacher
from radar.verificadores.reoon import Reoon
from radar.verificadores.zerobounce import ZeroBounce

CLAVE = "clave-de-prueba-123"
REOON = "https://emailverifier.reoon.com/api/v1/verify"
ZB = "https://api-eu.zerobounce.net/v2/validate"
HUNTER = "https://api.hunter.io/v2/email-verifier"
runner = CliRunner()


def sin_esperas():
    esperas = []
    return esperas, esperas.append


# --- Reoon ------------------------------------------------------------------------------------

@pytest.mark.parametrize("estado_reoon, estado", [
    ("safe", "verificado"), ("catch_all", "arriesgado"), ("inbox_full", "arriesgado"), ("invalid", "invalido"),
    ("disabled", "invalido"), ("disposable", "invalido"), ("spamtrap", "invalido"), ("unknown", "desconocido"),
    ("algo_nuevo", "desconocido"),
])
@respx.mock
def test_reoon_estados(estado_reoon, estado):
    ruta = respx.get(REOON).respond(200, json={"email": "ana@bar.es", "status": estado_reoon, "overall_score": 90})
    r = Reoon(CLAVE).verificar("ana@bar.es")
    assert (r.estado, r.creditos_gastados) == (estado, 1.0)
    params = ruta.calls[0].request.url.params
    assert params["mode"] == "power" and params["key"] == CLAVE and params["email"] == "ana@bar.es"


@respx.mock
def test_reoon_buzon_de_rol():
    respx.get(REOON).mock(side_effect=[
        httpx.Response(200, json={"status": "role_account", "is_deliverable": True, "is_catch_all": False}),
        httpx.Response(200, json={"status": "role_account", "is_deliverable": True, "is_catch_all": True}),
    ])
    assert Reoon(CLAVE).verificar("info@bar.es").estado == "verificado"
    assert Reoon(CLAVE).verificar("info@bar.es").estado == "arriesgado"


@respx.mock
def test_reoon_sin_creditos_y_clave_mala():
    respx.get(REOON).mock(side_effect=[
        httpx.Response(200, json={"status": "error", "reason": "Not enough credits"}),
        httpx.Response(401, json={"status": "error", "reason": "Invalid API key"}),
    ])
    with pytest.raises(SinCreditos):
        Reoon(CLAVE).verificar("ana@bar.es")
    with pytest.raises(ErrorVerificador) as error:
        Reoon(CLAVE).verificar("ana@bar.es")
    assert CLAVE not in str(error.value)


@respx.mock
def test_reintentos_con_espera_creciente():
    esperas, esperar = sin_esperas()
    respx.get(REOON).mock(side_effect=[httpx.Response(503), httpx.ConnectTimeout("lento"), httpx.Response(429),
                                       httpx.Response(200, json={"status": "safe"})])
    assert Reoon(CLAVE, esperar=esperar).verificar("ana@bar.es").estado == "verificado"
    assert esperas == [2, 4, 8]


@respx.mock
def test_proveedor_caido_para_la_fase_sin_ensenar_la_clave():
    esperas, esperar = sin_esperas()
    respx.get(REOON).mock(side_effect=httpx.ConnectError(f"fallo en {REOON}?key={CLAVE}"))
    with pytest.raises(ErrorVerificador) as error:
        Reoon(CLAVE, esperar=esperar).verificar("ana@bar.es")
    assert esperas == [2, 4, 8] and CLAVE not in str(error.value)


@respx.mock
def test_reoon_saldo():
    respx.get("https://emailverifier.reoon.com/api/v1/check-account-balance/").respond(
        200, json={"api_status": "active", "remaining_daily_credits": 150, "remaining_instant_credits": 50,
                   "status": "success"})
    assert Reoon(CLAVE).saldo() == 200


# --- ZeroBounce -------------------------------------------------------------------------------

@pytest.mark.parametrize("estado_zb, sub, estado, creditos", [
    ("valid", "", "verificado", 1), ("catch-all", "", "arriesgado", 1), ("invalid", "mailbox_not_found", "invalido", 1),
    ("unknown", "greylisted", "desconocido", 0), ("spamtrap", "", "invalido", 1), ("abuse", "", "invalido", 1),
    ("do_not_mail", "role_based", "arriesgado", 1), ("do_not_mail", "toxic", "invalido", 1),
])
@respx.mock
def test_zerobounce_estados(estado_zb, sub, estado, creditos):
    ruta = respx.get(ZB).respond(200, json={"address": "ana@bar.es", "status": estado_zb, "sub_status": sub})
    r = ZeroBounce(CLAVE).verificar("ana@bar.es")
    assert (r.estado, r.creditos_gastados) == (estado, creditos)
    assert ruta.calls[0].request.url.host == "api-eu.zerobounce.net"  # servidor de la UE


@respx.mock
def test_zerobounce_error_y_saldo():
    respx.get(ZB).respond(200, json={"error": "Invalid API Key or your account ran out of credits"})
    with pytest.raises(SinCreditos):
        ZeroBounce(CLAVE).verificar("ana@bar.es")
    respx.get("https://api-eu.zerobounce.net/v2/getcredits").mock(side_effect=[
        httpx.Response(200, json={"Credits": 95}), httpx.Response(200, json={"Credits": -1})])
    assert ZeroBounce(CLAVE).saldo() == 95
    with pytest.raises(ErrorVerificador):
        ZeroBounce(CLAVE).saldo()


# --- Hunter -----------------------------------------------------------------------------------

def hunter_ok(status, **extra):
    return httpx.Response(200, json={"data": {"status": status, "score": 90, **extra}},
                          headers={"X-Credits-Used": "0.5"})


@respx.mock
def test_hunter_clave_en_cabecera_y_estados():
    ruta = respx.get(HUNTER).mock(side_effect=[
        hunter_ok("valid"), hunter_ok("accept_all"), hunter_ok("webmail", smtp_check=True),
        hunter_ok("webmail", smtp_check=False), hunter_ok("disposable")])
    h = Hunter(CLAVE)
    estados = [h.verificar("ana@bar.es").estado for _ in range(5)]
    assert estados == ["verificado", "arriesgado", "verificado", "desconocido", "invalido"]
    peticion = ruta.calls[0].request
    assert peticion.headers["X-API-KEY"] == CLAVE and CLAVE not in str(peticion.url)


@respx.mock
def test_hunter_creditos_de_la_cabecera_y_202():
    esperas, esperar = sin_esperas()
    respx.get(HUNTER).mock(side_effect=[httpx.Response(202), hunter_ok("valid")])
    r = Hunter(CLAVE, esperar=esperar).verificar("ana@bar.es")
    assert (r.estado, r.creditos_gastados, esperas) == ("verificado", 0.5, [5])


@respx.mock
def test_hunter_451_pide_exclusion_y_429_sin_cupo():
    respx.get(HUNTER).mock(side_effect=[httpx.Response(451, json={"errors": [{"id": "claimed_email"}]}),
                                        httpx.Response(429)])
    r = Hunter(CLAVE).verificar("ana@bar.es")
    assert r.excluir and r.estado == "desconocido"
    with pytest.raises(SinCreditos):
        Hunter(CLAVE).verificar("ana@bar.es")


# --- Reacher ----------------------------------------------------------------------------------

def reacher(alcance, smtp=None, misc=None):
    return httpx.Response(200, json={"input": "ana@bar.es", "is_reachable": alcance, "smtp": smtp or {},
                                     "misc": misc or {}, "mx": {}, "syntax": {}})


@respx.mock
def test_reacher_peticion_y_estados():
    ruta = respx.post("http://127.0.0.1:8080/v1/check_email").mock(side_effect=[
        reacher("safe"), reacher("risky", smtp={"is_catch_all": True, "is_deliverable": True}),
        reacher("risky", misc={"is_disposable": True}), reacher("invalid"), reacher("unknown"),
        reacher("risky", smtp={"is_deliverable": True}, misc={"is_role_account": True})])
    v = Reacher("http://127.0.0.1:8080/", "secreto")
    estados = [v.verificar("ana@bar.es").estado for _ in range(6)]
    assert estados == ["verificado", "arriesgado", "invalido", "invalido", "desconocido", "verificado"]
    peticion = ruta.calls[0].request
    assert json.loads(peticion.content) == {"to_email": "ana@bar.es"}
    assert peticion.headers["x-reacher-secret"] == "secreto"
    assert v.creditos_por_email == 0


def test_crear_verificador_lee_la_clave_del_entorno(monkeypatch):
    monkeypatch.delenv("REOON_API_KEY", raising=False)
    with pytest.raises(Exception, match="Falta REOON_API_KEY"):
        crear_verificador("reoon")
    monkeypatch.setenv("REOON_API_KEY", CLAVE)
    assert isinstance(crear_verificador("REOON"), Reoon)
    with pytest.raises(Exception, match="desconocido"):
        crear_verificador("otro")


# --- La fase ----------------------------------------------------------------------------------

class Simulado(Verificador):
    """Verificador sin red: responde según un diccionario email → estado."""
    nombre = "simulado"

    def __init__(self, respuestas, creditos=1.0, al_verificar=None):
        super().__init__(http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
        self.respuestas, self.creditos, self.llamadas, self.al_verificar = respuestas, creditos, [], al_verificar

    def _consultar(self, email):
        self.llamadas.append(email)
        if self.al_verificar:
            self.al_verificar(email)
        respuesta = self.respuestas.get(email, "verificado")
        if isinstance(respuesta, Exception):
            raise respuesta
        if isinstance(respuesta, ResultadoVerificacion):
            return respuesta
        return ResultadoVerificacion(respuesta, f"simulado: {respuesta}", self.creditos)


def montar(con, tmp_path):
    """Lote con dos empresas: bar.es (Ana con 2 candidatos y Luis con 1, más info@) y otro.es (info@)."""
    csv = tmp_path / "e.csv"
    csv.write_text("web\nbar.es\notro.es\n", encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l1'").fetchone()[0]
    bar, otro = (con.execute("SELECT id FROM empresas WHERE dominio = ?", (d,)).fetchone()[0]
                 for d in ("bar.es", "otro.es"))
    with con:
        ids = {}
        for nombre in ("Ana Gil Ruiz", "Luis Pérez Sanz"):
            ids[nombre] = con.execute(
                "INSERT INTO personas (empresa_id, nombre_completo, extraida_en) VALUES (?, ?, ?)",
                (bar, nombre, ahora())).lastrowid
        for empresa, persona, email, tipo in [
            (bar, ids["Ana Gil Ruiz"], "ana@bar.es", "personal"),
            (bar, ids["Ana Gil Ruiz"], "ana.gil@bar.es", "personal"),
            (bar, ids["Luis Pérez Sanz"], "luis@bar.es", "personal"),
            (bar, None, "info@bar.es", "generico"),
            (otro, None, "info@otro.es", "generico"),
        ]:
            con.execute("INSERT INTO emails (empresa_id, persona_id, email, tipo, origen) VALUES (?, ?, ?, ?, ?)",
                        (empresa, persona, email, tipo, "deducido" if tipo == "personal" else "publicado"))
    return lote_id


def estados(con):
    return {f["email"]: f["estado_verificacion"] for f in con.execute("SELECT * FROM emails")}


def test_solo_emails_de_persona_y_candidatos_en_orden(con, tmp_path):
    lote_id = montar(con, tmp_path)
    v = Simulado({"ana@bar.es": "invalido"})
    plan = preparar(con, lote_id)
    assert [p.email for p in plan.pendientes] == ["ana@bar.es", "ana.gil@bar.es", "luis@bar.es"]
    assert plan.genericos_omitidos == 2
    r = ejecutar_verificacion(con, lote_id, v, plan, max_creditos=10)
    assert v.llamadas == ["ana@bar.es", "ana.gil@bar.es", "luis@bar.es"]
    assert r.estados == {"invalido": 1, "verificado": 2} and r.creditos == 3
    assert estados(con)["info@bar.es"] is None
    creditos = con.execute("SELECT verificador, cantidad, lote_id FROM creditos").fetchall()
    assert [tuple(c) for c in creditos] == [("simulado", 1.0, lote_id)] * 3


def test_persona_verificada_no_gasta_en_sus_otros_candidatos(con, tmp_path):
    lote_id = montar(con, tmp_path)
    v = Simulado({})
    r = ejecutar_verificacion(con, lote_id, v, preparar(con, lote_id), max_creditos=10)
    assert v.llamadas == ["ana@bar.es", "luis@bar.es"] and r.saltados == 1
    # Siguiente ejecución: Ana ya tiene un email verificado; su otro candidato tampoco se comprueba.
    plan = preparar(con, lote_id)
    assert plan.pendientes == [] and plan.persona_ya_verificada == 1 and plan.en_cache == 2


def test_genericos_con_la_opcion(con, tmp_path):
    lote_id = montar(con, tmp_path)
    plan = preparar(con, lote_id, genericos=True)
    assert [p.email for p in plan.pendientes if p.tipo == "generico"] == ["info@bar.es", "info@otro.es"]


def test_cache_de_90_dias_y_7_para_desconocido(con, tmp_path):
    lote_id = montar(con, tmp_path)
    hace = lambda dias: (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds")  # noqa
    with con:
        con.execute("UPDATE emails SET estado_verificacion = 'invalido', verificado_en = ? WHERE email = 'ana@bar.es'",
                    (hace(89),))
        con.execute("UPDATE emails SET estado_verificacion = 'desconocido', verificado_en = ?"
                    " WHERE email = 'ana.gil@bar.es'", (hace(8),))
        con.execute("UPDATE emails SET estado_verificacion = 'invalido', verificado_en = ? WHERE email = 'luis@bar.es'",
                    (hace(91),))
    plan = preparar(con, lote_id)
    assert [p.email for p in plan.pendientes] == ["ana.gil@bar.es", "luis@bar.es"] and plan.en_cache == 1
    assert len(preparar(con, lote_id, forzar=True).pendientes) == 3


def test_nunca_se_verifica_lo_excluido(con, tmp_path):
    lote_id = montar(con, tmp_path)
    anadir(con, "email", "luis@bar.es", "pidió baja", "manual")
    anadir(con, "dominio", "otro.es", "pidió baja", "manual")
    plan = preparar(con, lote_id, genericos=True)
    assert "luis@bar.es" not in [p.email for p in plan.pendientes] and plan.excluidos == 2
    # Una baja que llega mientras se verifica también se respeta.
    v = Simulado({"ana@bar.es": "invalido"},
                 al_verificar=lambda e: anadir(con, "email", "ana.gil@bar.es", "baja", "manual"))
    r = ejecutar_verificacion(con, lote_id, v, plan, max_creditos=10)
    assert "ana.gil@bar.es" not in v.llamadas and r.excluidos_al_momento == 1


def test_limite_de_creditos(con, tmp_path):
    lote_id = montar(con, tmp_path)
    v = Simulado({"ana@bar.es": "invalido"})
    r = ejecutar_verificacion(con, lote_id, v, preparar(con, lote_id), max_creditos=2)
    assert v.llamadas == ["ana@bar.es", "ana.gil@bar.es"] and r.creditos == 2
    assert "límite de 2 créditos" in r.parada and r.sin_hacer == 1


def test_sin_creditos_para_y_guarda_lo_pagado(con, tmp_path):
    lote_id = montar(con, tmp_path)
    v = Simulado({"ana@bar.es": "invalido", "ana.gil@bar.es": SinCreditos("simulado: sin créditos")})
    r = ejecutar_verificacion(con, lote_id, v, preparar(con, lote_id), max_creditos=10)
    assert "sin créditos" in r.parada and r.sin_hacer == 2
    assert estados(con)["ana@bar.es"] == "invalido" and estados(con)["luis@bar.es"] is None
    fila = con.execute("SELECT resumen_json FROM ejecuciones WHERE fase = 'verificar'").fetchone()
    assert json.loads(fila[0])["parada"].startswith("sin créditos")


def test_email_status_sin_datos_personales(con, tmp_path):
    lote_id = montar(con, tmp_path)
    ejecutar_verificacion(con, lote_id, Simulado({"ana@bar.es": "arriesgado"}), preparar(con, lote_id),
                          max_creditos=10)
    fila = con.execute("SELECT * FROM senales_actuales WHERE senal = 'EMAIL_STATUS'").fetchone()
    assert json.loads(fila["valor_json"]) == "verificado"
    assert "@" not in fila["evidencia"] and "email de persona" in fila["evidencia"]


def test_el_proveedor_pide_exclusion(con, tmp_path):
    lote_id = montar(con, tmp_path)
    claim = ResultadoVerificacion("desconocido", "hunter: 451 claimed_email", 0, excluir=True)
    r = ejecutar_verificacion(con, lote_id, Simulado({"ana@bar.es": claim}), preparar(con, lote_id),
                              max_creditos=10)
    assert r.exclusiones_nuevas == 1
    assert con.execute("SELECT origen FROM exclusiones WHERE valor = 'ana@bar.es'").fetchone()[0] == "simulado"
    assert con.execute("SELECT COUNT(*) FROM creditos").fetchone()[0] == 2  # el de 0 créditos no se anota


# --- Comando ----------------------------------------------------------------------------------

@pytest.fixture
def entorno(carpeta_datos, monkeypatch, tmp_path):
    """Sin el .env real: el comando se ejecuta en una carpeta vacía."""
    monkeypatch.chdir(tmp_path)
    for variable in ("REOON_API_KEY", "ZEROBOUNCE_API_KEY", "HUNTER_API_KEY", "REACHER_URL", "REACHER_SECRET"):
        monkeypatch.delenv(variable, raising=False)
    from radar.db import conectar

    con = conectar(carpeta_datos / "radar.db")
    montar(con, tmp_path)
    con.close()
    return monkeypatch


def test_cli_exige_max_creditos_y_clave(entorno):
    resultado = runner.invoke(app, ["verificar", "--lote", "l1"])
    assert resultado.exit_code != 0 and "--max-creditos" in resultado.output
    resultado = runner.invoke(app, ["verificar", "--lote", "l1", "--max-creditos", "5"])
    assert resultado.exit_code == 2 and "REOON_API_KEY" in resultado.output


@respx.mock
def test_cli_estima_pide_confirmacion_y_cancela(entorno):
    entorno.setenv("REOON_API_KEY", CLAVE)
    respx.get("https://emailverifier.reoon.com/api/v1/check-account-balance/").respond(
        200, json={"status": "success", "remaining_daily_credits": 0, "remaining_instant_credits": 600})
    verificar = respx.get(REOON).respond(200, json={"status": "safe"})
    resultado = runner.invoke(app, ["verificar", "--lote", "l1", "--max-creditos", "5"], input="n\n")
    assert resultado.exit_code == 0, resultado.output
    assert "Por comprobar: 3 emails" in resultado.output and "como mucho 3" in resultado.output
    assert "Saldo en reoon: 600" in resultado.output and "Cancelado" in resultado.output
    assert not verificar.called


@respx.mock
def test_cli_verifica_con_si(entorno):
    entorno.setenv("REOON_API_KEY", CLAVE)
    respx.get("https://emailverifier.reoon.com/api/v1/check-account-balance/").respond(
        200, json={"status": "success", "remaining_daily_credits": 10, "remaining_instant_credits": 0})
    respx.get(REOON).respond(200, json={"status": "safe"})
    resultado = runner.invoke(app, ["verificar", "--lote", "l1", "--max-creditos", "5", "--si"])
    assert resultado.exit_code == 0, resultado.output
    assert "Comprobados: 2 (verificado 2) · créditos gastados: 2." in resultado.output
    assert CLAVE not in resultado.output
    # Otra vez: todo en caché, no se llama al proveedor (ni para el saldo).
    respx.reset()
    resultado = runner.invoke(app, ["verificar", "--lote", "l1", "--max-creditos", "5", "--si"])
    assert "Nada que verificar" in resultado.output and not respx.calls


# --- Correcciones del code-review ---------------------------------------------------------------

@respx.mock
def test_hunter_sintaxis_invalida_no_para_la_fase():
    respx.get(HUNTER).respond(400, json={"errors": [{"id": "invalid_email", "code": 400}]})
    assert Hunter(CLAVE).verificar("ana@@bar.es").estado == "invalido"


@respx.mock
def test_sin_respuesta_a_tiempo_no_se_repite_y_se_anota_el_credito():
    esperas, esperar = sin_esperas()
    ruta = respx.get(REOON).mock(side_effect=httpx.ReadTimeout("lento"))
    r = Reoon(CLAVE, esperar=esperar).verificar("ana@bar.es")
    assert (r.estado, r.creditos_gastados, esperas, ruta.call_count) == ("desconocido", 1.0, [], 1)


def test_dominio_que_acepta_todo_no_gasta_en_mas_candidatos(con, tmp_path):
    lote_id = montar(con, tmp_path)
    v = Simulado({"ana@bar.es": "arriesgado", "luis@bar.es": "invalido"})
    r = ejecutar_verificacion(con, lote_id, v, preparar(con, lote_id), max_creditos=10)
    assert v.llamadas == ["ana@bar.es", "luis@bar.es"] and r.saltados == 1
    assert preparar(con, lote_id).persona_ya_verificada == 1


def test_empresa_excluida_a_mitad_con_email_de_otro_dominio(con, tmp_path):
    lote_id = montar(con, tmp_path)
    with con:
        con.execute("UPDATE emails SET email = 'luis@bar.com' WHERE email = 'luis@bar.es'")
    plan = preparar(con, lote_id)
    v = Simulado({"ana@bar.es": "invalido", "ana.gil@bar.es": "invalido"},
                 al_verificar=lambda e: anadir(con, "dominio", "bar.es", "baja", "manual"))
    r = ejecutar_verificacion(con, lote_id, v, plan, max_creditos=10)
    assert v.llamadas == ["ana@bar.es"] and r.excluidos_al_momento == 2


def test_email_status_prefiere_el_mejor_estado():
    from radar.senales.contacto import email_status
    from radar.senales.contexto import Contexto

    filas = [{"tipo": "personal", "estado_verificacion": "invalido", "verificador": "reoon"},
             {"tipo": "generico", "estado_verificacion": "verificado", "verificador": "reoon"}]
    obs = email_status(Contexto(None, None, memo={"verificacion": filas}))
    assert obs.valor == "verificado" and "genérico" in obs.evidencia


def test_quedan_sin_contar_candidatos_resueltos(con, tmp_path):
    lote_id = montar(con, tmp_path)
    r = ejecutar_verificacion(con, lote_id, Simulado({}), preparar(con, lote_id), max_creditos=1)
    assert r.parada and r.sin_hacer == 1  # ana.gil (Ana ya resuelta) no cuenta; queda luis


def test_estado_cuenta_solo_los_verificados(con, tmp_path):
    from radar.estado import resumen_lote

    lote_id = montar(con, tmp_path)
    ejecutar_verificacion(con, lote_id, Simulado({"ana@bar.es": "invalido", "ana.gil@bar.es": "invalido"}),
                          preparar(con, lote_id), max_creditos=10)
    lineas = resumen_lote(con, "l1")
    assert any("(1 verificados)" in linea for linea in lineas)
    assert any(linea.startswith("Créditos:    3") and "(simulado 3)" in linea for linea in lineas)
