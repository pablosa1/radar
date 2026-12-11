"""Conexión a SQLite, esquema y migraciones.

Las migraciones son archivos SQL numerados en radar/migraciones (001_inicial.sql, ...).
La versión aplicada se guarda en PRAGMA user_version.
"""

import re
import sqlite3
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

_NOMBRE_MIGRACION = re.compile(r"^(\d+)_.*\.sql$")


def ahora() -> str:
    """Fecha y hora actual en UTC, en ISO 8601 (formato de todas las fechas de la base)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def conectar(ruta: Path) -> sqlite3.Connection:
    """Abre (o crea) la base de datos y aplica las migraciones pendientes."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    # Varias partes escriben a la vez (modo automático, extensiones, panel): se espera hasta 30 s a que la base quede
    # libre antes de dar «database is locked».
    con = sqlite3.connect(ruta, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    # Modo WAL: leer no bloquea escribir ni al revés. Con miles de empresas, el panel, el modo automático y las
    # extensiones leen y escriben a la vez; sin él, una lectura larga dejaba a los demás en «database is locked».
    # Se queda guardado en el archivo (junto a él aparecen radar.db-wal y radar.db-shm).
    try:
        con.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass  # otra conexión la tiene ocupada: se cambiará la próxima vez
    migrar(con)
    return con


def migraciones_disponibles() -> list[tuple[int, str]]:
    """Lista (número, sql) de las migraciones, ordenadas."""
    carpeta = resources.files("radar") / "migraciones"
    lista = []
    for archivo in carpeta.iterdir():
        coincide = _NOMBRE_MIGRACION.match(archivo.name)
        if coincide:  # se ignoran otros archivos (notas, borradores...)
            lista.append((int(coincide.group(1)), archivo.read_text(encoding="utf-8")))
    return sorted(lista)


def version_esquema(con: sqlite3.Connection) -> int:
    return con.execute("PRAGMA user_version").fetchone()[0]


def migrar(con: sqlite3.Connection) -> list[int]:
    """Aplica, cada una en su transacción, las migraciones con número mayor que la versión actual."""
    actual = version_esquema(con)
    aplicadas = []
    for numero, sql in migraciones_disponibles():
        if numero <= actual:
            continue
        try:
            con.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {numero};\nCOMMIT;")
        except sqlite3.Error:
            if con.in_transaction:
                con.rollback()
            raise
        aplicadas.append(numero)
    return aplicadas
