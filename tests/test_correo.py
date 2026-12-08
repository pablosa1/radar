"""Proveedor de correo por el registro MX (ampliación 2). Sin DNS de verdad: el resolvedor es simulado."""

from types import SimpleNamespace

import dns.exception
import dns.resolver

from radar import correo
from radar.decisores import ResultadoDecisores, Persona, deducir_emails
from radar.nombres import analizar_nombre
from radar.verificacion import preparar

from test_verificacion import montar


def test_clasificar_por_los_servidores_mx():
    assert correo.clasificar(["aspmx.l.google.com", "alt1.aspmx.l.google.com"]) == "google"
    assert correo.clasificar(["bar-es.mail.protection.outlook.com"]) == "microsoft"
    assert correo.clasificar(["mx00.ionos.es"]) == "ionos"
    assert correo.clasificar(["mail.bar.es"]) == "otro"
    assert correo.clasificar([]) == "sin_mx"
    assert correo.clasificar(["."]) == "sin_correo"


def _resolver(respuestas):
    """Sustituye dns.resolver.resolve: dominio → lista de (prioridad, servidor) o una excepción."""
    llamadas = []

    def resolve(dominio, tipo, lifetime=None):
        llamadas.append(dominio)
        r = respuestas[dominio]
        if isinstance(r, Exception):
            raise r
        return [SimpleNamespace(preference=p, exchange=s + ".") for p, s in r]
    return resolve, llamadas


def test_consultar_mx_ordena_por_prioridad_y_reconoce_los_fallos(monkeypatch):
    monkeypatch.undo()  # quita el bloqueo de conftest: aquí el DNS es el simulado
    resolve, _ = _resolver({"bar.es": [(20, "alt1.aspmx.l.google.com"), (10, "aspmx.l.google.com")],
                            "nada.es": dns.resolver.NXDOMAIN(), "web.es": dns.resolver.NoAnswer(),
                            "lento.es": dns.exception.Timeout()})
    monkeypatch.setattr(dns.resolver, "resolve", resolve)
    assert correo.consultar_mx("bar.es") == ("google", ["aspmx.l.google.com", "alt1.aspmx.l.google.com"])
    assert correo.consultar_mx("nada.es") == ("no_existe", [])
    assert correo.consultar_mx("web.es") == ("sin_mx", [])
    assert correo.consultar_mx("lento.es") is None


def test_proveedor_se_guarda_y_no_se_vuelve_a_consultar(con, monkeypatch):
    llamadas = []
    monkeypatch.setattr(correo, "consultar_mx", lambda d: llamadas.append(d) or ("microsoft", ["x.outlook.com"]))
    assert correo.proveedor_de(con, "www.Bar.es") == "microsoft"
    assert correo.proveedor_de(con, "bar.es") == "microsoft"
    assert llamadas == ["bar.es"]
    # Pasados los 90 días se vuelve a consultar.
    with con:
        con.execute("UPDATE correo_dominios SET consultado_en = '2000-01-01T00:00:00+00:00'")
    assert correo.proveedor_de(con, "bar.es") == "microsoft" and len(llamadas) == 2


def test_si_el_dns_falla_no_se_salta_nada(con):
    # conftest deja consultar_mx en None (sin red): el dominio cuenta como que recibe correo.
    assert correo.proveedor_de(con, "bar.es") is None
    assert correo.recibe_correo(con, "bar.es")


def _ana():
    return ResultadoDecisores(personas=[Persona(analizar_nombre("Ana Gil Ruiz"), "gerente", "tarjeta", "alta", "u")])


def test_sin_mx_no_se_deduce_ningun_email():
    r = _ana()
    deducir_emails(r, "bar-ejemplo.es", recibe_correo=lambda d: d != "bar-ejemplo.es")
    assert r.emails == [] and "no recibe correo" in r.avisos[0]
    r = _ana()
    deducir_emails(r, "bar-ejemplo.es", recibe_correo=lambda _d: True)
    assert [e["email"] for e in r.emails] == ["ana@bar-ejemplo.es"]


def test_sin_personas_no_se_consulta_el_mx():
    preguntados = []
    deducir_emails(ResultadoDecisores(), "bar-ejemplo.es", recibe_correo=lambda d: preguntados.append(d) or True)
    assert preguntados == []


def test_la_verificacion_salta_los_dominios_sin_correo(con, tmp_path):
    lote_id = montar(con, tmp_path)
    with con:
        con.execute("INSERT INTO correo_dominios (dominio, proveedor, consultado_en) VALUES ('bar.es', 'sin_mx', ?)",
                    ("2026-01-01T00:00:00+00:00",))
    plan = preparar(con, lote_id)
    assert plan.pendientes == [] and plan.sin_correo == 4
