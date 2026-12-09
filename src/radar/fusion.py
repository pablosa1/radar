"""Fusionar lotes (docs/06, ampliación 21): las empresas de un lote pasan a otro del mismo cliente, sin repetir.

Las empresas son las mismas filas de la base: fusionar solo cambia a qué lote pertenecen. Lo ya descargado y
analizado (perfil, señales, decisores, emails, Instagram, Meta) va con la empresa. Las puntuaciones del lote de
destino se rehacen solas (el motor ve el cambio en lote_empresas).
"""

import sqlite3

from radar.errores import ErrorRadar


def fusionar(con: sqlite3.Connection, origen: int, destino: int) -> tuple[int, int]:
    """Pasa las empresas de `origen` a `destino` y deja `origen` vacío. Devuelve (nuevas en el destino, ya estaban)."""
    if origen == destino:
        raise ErrorRadar("Elige dos lotes distintos")
    lotes = {f["id"]: f for f in con.execute("SELECT id, nombre, cliente FROM lotes WHERE id IN (?, ?)",
                                             (origen, destino))}
    if origen not in lotes or destino not in lotes:
        raise ErrorRadar("No existe uno de los dos lotes")
    if lotes[origen]["cliente"] != lotes[destino]["cliente"]:
        raise ErrorRadar(f"Los lotes son de clientes distintos ({lotes[origen]['cliente']} y"
                         f" {lotes[destino]['cliente']}): no se fusionan")
    with con:
        total = con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?", (origen,)).fetchone()[0]
        nuevas = con.execute(
            "INSERT OR IGNORE INTO lote_empresas (lote_id, empresa_id, fila_original_json)"
            " SELECT ?, empresa_id, fila_original_json FROM lote_empresas WHERE lote_id = ?", (destino, origen)).rowcount
        con.execute("DELETE FROM lote_empresas WHERE lote_id = ?", (origen,))
        con.execute("DELETE FROM puntuaciones WHERE lote_id = ?", (origen,))
        con.execute("DELETE FROM puntuaciones_lote WHERE lote_id = ?", (origen,))
    return nuevas, total - nuevas
