"""Motor de la tabla: la puntuación guardada de cada lote siempre al día.

Cualquier cambio en los datos de una empresa (una fase, una revisión en el panel, una lectura de la extensión,
una verificación, una exclusión...) sube `motor.version` con un disparador de SQLite (migración 017). La puntuación
guardada de un lote recuerda la versión y la huella (ficha + reglas) con que se hizo; `al_dia` la rehace si alguna
ha cambiado. La tabla del lote la calcula siempre al abrirla y la guarda si la guardada era vieja; la lista de
lotes, el enriquecimiento y las exportaciones leen la guardada después de `al_dia`. Así todas dicen lo mismo.

Lo que no se guarda (las señales de las métricas de Instagram, el tipo de negocio por el nombre, el estado del
contacto) se calcula al puntuar con los datos de ese momento: no puede quedarse viejo.
"""

import hashlib
import json
import sqlite3
from typing import TYPE_CHECKING

from radar.db import ahora

if TYPE_CHECKING:
    from radar.puntuacion import Puntuacion

# Cambiarla cuando cambien las reglas de puntuación (src/radar/puntuacion.py): obliga a rehacer las guardadas.
REGLAS = "2026-12-08 grupos por potencial, contacto aparte, tipo de negocio"


def version(con: sqlite3.Connection) -> int:
    return con.execute("SELECT version FROM motor WHERE id = 1").fetchone()[0]


def huella(ficha: dict) -> str:
    """De las reglas, la ficha y los tipos de negocio generales (src/radar/datos/tipos_negocio.yaml)."""
    from radar.tipo_negocio import _generales

    texto = json.dumps([REGLAS, ficha, _generales()], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]


def vieja(con: sqlite3.Connection, lote_id: int, ficha: dict) -> bool:
    """True si la puntuación guardada del lote no es la de los datos y la ficha de ahora (o no hay)."""
    fila = con.execute("SELECT version, huella FROM puntuaciones_lote WHERE lote_id = ?", (lote_id,)).fetchone()
    return fila is None or fila["version"] != version(con) or fila["huella"] != huella(ficha)


def guardar(con: sqlite3.Connection, lote_id: int, ficha: dict, cliente: str, resultados: list["Puntuacion"],
            version_inicio: int) -> None:
    """Sustituye la puntuación guardada del lote. `version_inicio` es la del motor ANTES de cargar los datos: si algo
    cambió mientras se puntuaba, la siguiente lectura la verá vieja y la rehará."""
    momento = ahora()
    with con:
        con.execute("DELETE FROM puntuaciones WHERE lote_id = ?", (lote_id,))
        con.executemany(
            "INSERT INTO puntuaciones (lote_id, empresa_id, cliente, grupo, motivo, puntuada_en, contacto, tipo, puntos)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(lote_id, r.empresa.id, cliente, r.grupo, r.motivo, momento, r.contacto, r.tipo,
              r.puntos if r.grupo != "descartada" else None) for r in resultados])
        con.execute("INSERT INTO puntuaciones_lote (lote_id, version, huella, puntuada_en) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT (lote_id) DO UPDATE SET version = excluded.version, huella = excluded.huella,"
                    " puntuada_en = excluded.puntuada_en", (lote_id, version_inicio, huella(ficha), momento))


def al_dia(con: sqlite3.Connection, lote_id: int) -> bool:
    """Rehace la puntuación guardada del lote si es vieja. False si el cliente del lote no tiene ficha (no se
    puede puntuar: lo guardado, si lo hay, se queda como está)."""
    from radar.config import cargar_ficha
    from radar.puntuacion import puntuar

    lote = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()
    ficha = cargar_ficha(lote["cliente"]) if lote else None
    if ficha is None:
        return False
    if vieja(con, lote_id, ficha):
        try:
            puntuar(con, lote_id, ficha, lote["cliente"])
        except sqlite3.OperationalError as error:  # base ocupada: se rehará en la siguiente lectura
            if "locked" not in str(error):
                raise
    return True


def guardar_si_vieja(con: sqlite3.Connection, lote_id: int, ficha: dict | None, cliente: str,
                     resultados: list["Puntuacion"], version_inicio: int) -> None:
    """Para quien ya ha puntuado el lote entero (la tabla del panel): guarda solo si lo guardado era viejo. Si la base
    está ocupada por otra escritura, no guarda (la tabla se enseña igual y se guarda en la siguiente lectura)."""
    if ficha is not None and vieja(con, lote_id, ficha):
        try:
            guardar(con, lote_id, ficha, cliente, resultados, version_inicio)
        except sqlite3.OperationalError as error:
            if "locked" not in str(error):
                raise
