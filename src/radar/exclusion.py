"""Lista de exclusión central: dominios y emails que no se deben tocar.

Una exclusión de dominio cubre también sus subdominios. La exclusión no se guarda
en la empresa: se calcula cruzando con esta tabla cada vez (al importar, antes de
verificar y antes de exportar), así un cambio en la lista se aplica siempre.
"""

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from radar.csv_entrada import clave_columna, leer_csv
from radar.db import ahora
from radar.dominios import normalizar_dominio
from radar.errores import ErrorRadar

TIPOS = ("dominio", "email")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Empresas del lote cuyo dominio (o dominio padre) está excluido.
_SQL_EXCLUIDAS = """
    SELECT DISTINCT e.id
    FROM lote_empresas le
    JOIN empresas e ON e.id = le.empresa_id
    JOIN exclusiones x ON x.tipo = 'dominio'
         AND (e.dominio = x.valor OR e.dominio LIKE '%.' || x.valor)
    WHERE le.lote_id = ?
"""


def normalizar_valor(tipo: str, valor: str) -> str:
    """Devuelve el valor listo para guardar, o lanza ErrorRadar si no es válido."""
    if tipo not in TIPOS:
        raise ErrorRadar(f"Tipo de exclusión '{tipo}' no válido: usa 'dominio' o 'email'")
    if tipo == "dominio":
        dominio = normalizar_dominio(valor)
        if dominio is None:
            raise ErrorRadar(f"'{valor}' no es un dominio válido")
        return dominio
    email = (valor or "").strip().lower()
    if not _EMAIL.match(email):
        raise ErrorRadar(f"'{valor}' no es un email válido")
    return email


def anadir(con: sqlite3.Connection, tipo: str, valor: str, motivo: str | None, origen: str) -> bool:
    """Añade una exclusión. Devuelve False si ya estaba."""
    valor = normalizar_valor(tipo, valor)
    with con:
        cursor = con.execute(
            "INSERT OR IGNORE INTO exclusiones (tipo, valor, motivo, origen, creada_en) VALUES (?, ?, ?, ?, ?)",
            (tipo, valor, motivo, origen, ahora()),
        )
    return cursor.rowcount == 1


@dataclass
class ResumenExclusiones:
    nuevas: int = 0
    repetidas: int = 0
    invalidas: list[str] = field(default_factory=list)


def importar_csv(con: sqlite3.Connection, ruta: Path, origen: str | None = None) -> ResumenExclusiones:
    """Importa un CSV con columnas tipo, valor y (opcional) motivo. Las filas inválidas se informan, no paran.
    `origen` queda anotado en cada exclusión (por defecto, el nombre del archivo)."""
    lectura = leer_csv(ruta)
    claves = {clave_columna(c): c for c in lectura.columnas}
    faltan = [c for c in ("tipo", "valor") if c not in claves]
    if faltan:
        raise ErrorRadar(f"Al archivo le faltan las columnas: {', '.join(faltan)}")

    resumen = ResumenExclusiones()
    filas_validas = []
    for numero, fila in enumerate(lectura.filas, start=2):  # la fila 1 es la cabecera
        tipo = fila[claves["tipo"]].strip().lower()
        try:
            valor = normalizar_valor(tipo, fila[claves["valor"]])
        except ErrorRadar as error:
            resumen.invalidas.append(f"fila {numero}: {error}")
            continue
        motivo = fila[claves["motivo"]] if "motivo" in claves else None
        filas_validas.append((tipo, valor, motivo or None))

    with con:
        for tipo, valor, motivo in filas_validas:
            cursor = con.execute(
                "INSERT OR IGNORE INTO exclusiones (tipo, valor, motivo, origen, creada_en) VALUES (?, ?, ?, ?, ?)",
                (tipo, valor, motivo, origen or ruta.name, ahora()),
            )
            if cursor.rowcount == 1:
                resumen.nuevas += 1
            else:
                resumen.repetidas += 1
    return resumen


def dominio_excluido(con: sqlite3.Connection, dominio: str) -> bool:
    fila = con.execute(
        "SELECT 1 FROM exclusiones WHERE tipo = 'dominio' AND (? = valor OR ? LIKE '%.' || valor) LIMIT 1",
        (dominio, dominio),
    ).fetchone()
    return fila is not None


def email_excluido(con: sqlite3.Connection, email: str) -> bool:
    """Un email está excluido si lo está él mismo o su dominio."""
    email = email.strip().lower()
    fila = con.execute("SELECT 1 FROM exclusiones WHERE tipo = 'email' AND valor = ?", (email,)).fetchone()
    return fila is not None or dominio_excluido(con, email.rsplit("@", 1)[-1])


def empresas_excluidas(con: sqlite3.Connection, lote_id: int) -> list[int]:
    return [fila[0] for fila in con.execute(_SQL_EXCLUIDAS, (lote_id,))]


def contar_excluidas(con: sqlite3.Connection, lote_id: int) -> int:
    return len(empresas_excluidas(con, lote_id))
