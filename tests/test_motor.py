"""Puntuación guardada del lote (motor.py). Sin internet."""


def test_la_tabla_no_falla_si_la_base_esta_ocupada_al_guardar_la_puntuacion(monkeypatch):
    """Con la base ocupada por otra escritura, la tabla del panel se enseña igual: se guarda en la siguiente lectura."""
    import sqlite3

    from radar import motor

    def ocupada(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(motor, "vieja", lambda *_a: True)
    monkeypatch.setattr(motor, "guardar", ocupada)
    motor.guardar_si_vieja(None, 1, {}, "mafix", [], 0)  # no lanza

    def otro(*_a, **_k):
        raise sqlite3.OperationalError("no such table: x")

    monkeypatch.setattr(motor, "guardar", otro)
    try:
        motor.guardar_si_vieja(None, 1, {}, "mafix", [], 0)
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("otros errores de la base no se esconden")
