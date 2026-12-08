"""Formatos de email aprendidos de las verificaciones (ampliación 1)."""

from radar.db import ahora
from radar.decisores import ResultadoDecisores, Persona, deducir_emails
from radar.formatos import orden_de_formatos
from radar.importar import importar_csv
from radar.nombres import analizar_nombre


def montar(con, tmp_path, verificados):
    """verificados: [(dominio, patron)], un email deducido y verificado por fila."""
    dominios = sorted({d for d, _p in verificados})
    csv = tmp_path / "e.csv"
    csv.write_text("web\n" + "\n".join(dominios) + "\n", encoding="utf-8")
    importar_csv(con, csv, "mafix", "l1")
    with con:
        for i, (dominio, patron) in enumerate(verificados):
            empresa = con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]
            con.execute("INSERT INTO emails (empresa_id, email, tipo, origen, patron, estado_verificacion)"
                        " VALUES (?, ?, 'personal', 'deducido', ?, 'verificado')", (empresa, f"p{i}@{dominio}", patron))
        con.execute("INSERT INTO correo_dominios (dominio, proveedor, consultado_en) VALUES ('g-ejemplo.es', 'google', ?)",
                    (ahora(),))


def test_con_pocos_aciertos_manda_el_orden_fijo(con, tmp_path):
    montar(con, tmp_path, [("g-ejemplo.es", "nombre.apellido1")] * 3)
    assert orden_de_formatos(con, "google", minimo=5) == (["nombre", "nombre.apellido1"], "orden fijo")


def test_aprende_por_proveedor_y_si_no_de_todos(con, tmp_path):
    montar(con, tmp_path, [("g-ejemplo.es", "nombre.apellido1")] * 4 + [("o-ejemplo.es", "inicial.apellido1")] * 6)
    orden, motivo = orden_de_formatos(con, "google", minimo=4)
    assert orden[:2] == ["nombre.apellido1", "nombre"] and "google" in motivo
    orden, motivo = orden_de_formatos(con, "microsoft", minimo=4)  # de microsoft no hay: todos los lotes
    assert orden[:3] == ["inicial.apellido1", "nombre.apellido1", "nombre"] and "todos" in motivo


def test_deducir_usa_el_orden_aprendido():
    r = ResultadoDecisores(personas=[Persona(analizar_nombre("Ana Gil Ruiz"), "gerente", "tarjeta", "alta", "u")])
    deducir_emails(r, "bar-ejemplo.es", orden_formatos=lambda _d: ["inicial.apellido1", "nombre"])
    assert [e["email"] for e in r.emails] == ["a.gil@bar-ejemplo.es"]
