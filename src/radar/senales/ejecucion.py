"""`radar senales`: calcula el catálogo sobre las empresas de un lote y guarda las observaciones.

Se conserva el historial: solo se añade una observación cuando cambia algo (valor, evidencia,
URL o confianza) respecto a la última de esa señal. Con `forzar` se añade igualmente.
"""

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date

from radar.config import cargar_ficha
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.exclusion import empresas_excluidas
from radar.senales.catalogo import Observacion, catalogo, desconocido
from radar.senales.contexto import cargar_contexto


@dataclass
class ResumenSenales:
    procesadas: int = 0
    sin_perfil: int = 0
    excluidas: int = 0
    nuevas: int = 0  # observaciones guardadas
    sin_cambios: int = 0
    errores: int = 0  # señales que fallaron por un error de Radar
    positivas: dict[str, int] = field(default_factory=dict)  # señal → empresas con valor "sí"
    ficha: bool = True


def empresas_para_senales(con: sqlite3.Connection, lote_id: int, limite: int | None = None) -> tuple[list[int], int, int]:
    """(empresas con perfil y no excluidas, cuántas faltan por perfilar, cuántas excluidas)."""
    excluidas = set(empresas_excluidas(con, lote_id))
    filas = con.execute(
        "SELECT e.id, e.estado_perfil FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? ORDER BY e.id", (lote_id,)
    ).fetchall()
    validas = [f for f in filas if f["id"] not in excluidas]
    empresas = [f["id"] for f in validas if f["estado_perfil"] is not None]
    sin_perfil = len(validas) - len(empresas)
    if limite is not None:
        empresas = empresas[:limite]
    return empresas, sin_perfil, len(excluidas)


def ejecutar_senales(con: sqlite3.Connection, lote_id: int, cache_paginas: Cache, *, limite: int | None = None,
                     forzar: bool = False, hoy: date | None = None) -> ResumenSenales:
    inicio = ahora()
    cliente = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = cargar_ficha(cliente)
    empresas, sin_perfil, excluidas = empresas_para_senales(con, lote_id, limite)
    resumen = ResumenSenales(sin_perfil=sin_perfil, excluidas=excluidas, ficha=ficha is not None)
    # Las de contacto las calcula `radar decisores` (necesitan sus páginas y personas).
    definiciones = {k: d for k, d in catalogo().items() if d.fase == "perfil"}

    for empresa_id in empresas:
        ctx = cargar_contexto(con, cache_paginas, empresa_id, ficha=ficha, cliente=cliente, hoy=hoy)
        with con:
            for id_senal, definicion in definiciones.items():
                try:
                    obs = definicion.funcion(ctx)
                except Exception as error:  # una web rara no debe parar el lote
                    resumen.errores += 1
                    obs = desconocido(f"error interno: {type(error).__name__}: {error}")
                if guardar_observacion(con, empresa_id, id_senal, obs, forzar):
                    resumen.nuevas += 1
                else:
                    resumen.sin_cambios += 1
                if obs.valor is True:
                    resumen.positivas[id_senal] = resumen.positivas.get(id_senal, 0) + 1
        resumen.procesadas += 1

    with con:
        con.execute(
            "INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
            " VALUES ('senales', ?, ?, ?, ?, ?, ?)",
            (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
             json.dumps(asdict(resumen), ensure_ascii=False)),
        )
    return resumen


def guardar_observacion(con: sqlite3.Connection, empresa_id: int, id_senal: str, obs: Observacion, forzar: bool) -> bool:
    valor_json = None if obs.valor is None else json.dumps(obs.valor, ensure_ascii=False)
    nueva = (valor_json, obs.evidencia, obs.url_origen, obs.confianza)
    actual = con.execute(
        "SELECT valor_json, evidencia, url_origen, confianza FROM senales_actuales WHERE empresa_id = ? AND senal = ?",
        (empresa_id, id_senal),
    ).fetchone()
    if actual is not None and tuple(actual) == nueva and not forzar:
        return False
    con.execute(
        "INSERT INTO observaciones (empresa_id, senal, valor_json, evidencia, url_origen, confianza, observada_en)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (empresa_id, id_senal, *nueva, ahora()),
    )
    return True
