"""Formatos de email aprendidos de las verificaciones (docs/06, ampliación 1).

Cada email deducido que el verificador da por bueno («verificado») dice qué formato funcionó (`nombre@`,
`nombre.apellido1@`…). Cuando una empresa no publica ningún email de persona, se prueba primero el formato que
más acierta entre las empresas con su mismo proveedor de correo (MX: correo.py) y, si de ese proveedor aún no hay
bastantes, entre todas; si tampoco, el orden fijo de emails.yaml. Con pocos datos engaña: un grupo solo cuenta
con MINIMO_ACIERTOS o más. Los «arriesgados» (servidores que aceptan cualquier dirección) no dicen nada del formato.

Se cuenta con la tabla de emails, sin guardar nada aparte.
"""

import sqlite3
from collections import Counter

from radar import emails as em

MINIMO_ACIERTOS = 30


def aciertos(con: sqlite3.Connection, proveedor: str | None = None) -> Counter:
    """Emails deducidos verificados por formato; con `proveedor`, solo los de dominios con ese proveedor."""
    consulta = ("SELECT m.patron, COUNT(*) FROM emails m"
                " LEFT JOIN correo_dominios c ON c.dominio = LOWER(SUBSTR(m.email, INSTR(m.email, '@') + 1))"
                " WHERE m.origen = 'deducido' AND m.estado_verificacion = 'verificado' AND m.patron IS NOT NULL")
    parametros: tuple = ()
    if proveedor is not None:
        consulta += " AND c.proveedor = ?"
        parametros = (proveedor,)
    return Counter({f[0]: f[1] for f in con.execute(consulta + " GROUP BY m.patron", parametros)})


def orden_de_formatos(con: sqlite3.Connection, proveedor: str | None, *,
                      minimo: int = MINIMO_ACIERTOS) -> tuple[list[str], str]:
    """Formatos en el orden en que se prueban y de dónde sale ese orden (para la nota de la persona)."""
    por_defecto = em.formatos_por_defecto()
    grupos = ([(proveedor, f"lo que más acierta con {proveedor}")] if proveedor else []) \
        + [(None, "lo que más acierta en todos los lotes")]
    for grupo, motivo in grupos:
        cuenta = aciertos(con, grupo)
        if sum(cuenta.values()) >= minimo:
            aprendidos = [f for f, _n in cuenta.most_common() if f in em.FORMATOS]
            return aprendidos + [f for f in por_defecto if f not in aprendidos], motivo
    return por_defecto, "orden fijo"
