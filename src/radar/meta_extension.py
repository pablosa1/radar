"""Biblioteca de anuncios de Meta leída desde el navegador de quien usa Radar (extensión `extension-meta/`).

Decidido por el usuario el 2026-12-10, con la confirmación del abogado (docs/05): la extensión abre la Biblioteca en
una pestaña de su navegador, con su sesión, y manda al panel el texto de la página. Todo lo demás se hace aquí con
lo mismo que usa el navegador invisible (`anuncios_meta`): leer las tarjetas, quedarse con los anuncios de la
empresa, guardarlos, anotar la búsqueda y comprobar con la empresa testigo que Facebook enseña resultados.

El orden de una empresa:
1. `siguiente`: la empresa que toca (o el testigo, tras TESTIGO_CADA «sin anuncios» seguidos) y sus búsquedas.
2. `busqueda`: el texto de cada búsqueda, una a una, hasta que salen anuncios suyos. Con anuncios suyos se guardan
   y se piden las cifras de los que tienen «Transparencia de la UE» (los MAX_CIFRAS más recientes).
3. `cifras`: el texto de «Detalles del anuncio» de esos anuncios (alcance, impresiones y su desglose).
"""

import sqlite3
import threading
import time
from datetime import date, datetime, timezone

from radar.anuncios_meta import (MAX_CIFRAS, RE_ID, TESTIGO_CADA, anotar, detalle, devolver_a_la_cola, es_de_empresa,
                                 guardar, palabras_de_busqueda, pendientes, tarjetas, testigo, url_busqueda)
from radar.errores import ErrorRadar

ACTIVA_MINUTOS = 10  # la extensión pidió trabajo hace menos de esto: el navegador invisible no busca a la vez
MAX_TEXTO = 400_000  # caracteres de una página como mucho

_candado = threading.Lock()
_racha: list[int] = []  # «sin anuncios» seguidos desde la última comprobación con el testigo
_visto: float = 0.0     # última vez que la extensión pidió trabajo


def activa() -> bool:
    """Si la extensión está trabajando (pidió trabajo hace poco). Mientras, el modo automático no usa el navegador
    invisible para Meta: irían dos a la vez."""
    return time.time() - _visto < ACTIVA_MINUTOS * 60


def _empresa(con: sqlite3.Connection, empresa_id: int) -> sqlite3.Row:
    fila = con.execute("SELECT id, nombre, dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if fila is None or not fila["nombre"]:
        raise ErrorRadar("No existe esa empresa")
    return fila


def _tarea(tipo: str, empresa_id: int, nombre: str, dominio: str | None) -> dict:
    return {"tipo": tipo, "empresa_id": empresa_id, "nombre": nombre,
            "urls": [url_busqueda(clave) for clave in palabras_de_busqueda(nombre, dominio)]}


def siguiente(con: sqlite3.Connection, lote_id: int) -> dict | None:
    """La próxima búsqueda de la extensión: el testigo si toca comprobar, si no la primera empresa pendiente del lote
    (las mismas que buscaría el navegador invisible). None si no queda ninguna."""
    global _visto
    _visto = time.time()
    with _candado:
        toca_testigo = len(_racha) >= TESTIGO_CADA
    if toca_testigo and (t := testigo(con)) is not None:
        return _tarea("testigo", *t)
    lista = pendientes(con, lote_id)
    return _tarea("empresa", *lista[0]) if lista else None


def busqueda(con: sqlite3.Connection, empresa_id: int, cuerpo: dict) -> dict:
    """El texto de una de las búsquedas de la empresa (`intento`: cuál de sus `urls`). Devuelve lo que sigue:
    {"siguiente": "otra"} (probar la búsqueda siguiente), {"siguiente": "cifras", "ids": [...]},
    {"siguiente": None} (terminada) o {"bloqueo": motivo} si ni el testigo enseña anuncios."""
    e = _empresa(con, empresa_id)
    tipo = cuerpo.get("tipo") if cuerpo.get("tipo") in ("empresa", "testigo") else "empresa"
    if cuerpo.get("estado") == "error":
        if tipo == "empresa":
            anotar(con, empresa_id, "error", detalle=str(cuerpo.get("motivo") or "error en la extensión")[:200])
        return {"siguiente": None, "resumen": "error: se reintentará más tarde"}
    texto = cuerpo.get("texto")
    intento = cuerpo.get("intento")
    if not isinstance(texto, str) or not isinstance(intento, int) or isinstance(intento, bool) or intento < 0:
        raise ErrorRadar("Dato no válido: texto o intento")
    todos = tarjetas(texto[:MAX_TEXTO])
    propios = [a for a in todos if es_de_empresa(a.anunciante, e["nombre"])]
    ultima = intento >= len(palabras_de_busqueda(e["nombre"], e["dominio"])) - 1
    if tipo == "testigo":
        if propios:
            with _candado:
                _racha.clear()
            return {"siguiente": None, "resumen": f"comprobación: {e['nombre']} sigue saliendo con anuncios"}
        if not ultima:
            return {"siguiente": "otra", "resumen": f"comprobación: ninguno de {len(todos)} es de {e['nombre']}"}
        with _candado:
            racha = list(_racha)
            _racha.clear()
        devolver_a_la_cola(con, racha)
        return {"bloqueo": f"la Biblioteca no enseña ni los anuncios de {e['nombre']}; {len(racha)} empresas"
                           " vuelven a la cola"}
    if not propios:
        if not ultima:
            return {"siguiente": "otra", "resumen": f"ninguno de los {len(todos)} resultados es suyo; pruebo otra palabra"}
        anotar(con, empresa_id, "sin_anuncios")
        with _candado:
            _racha.append(empresa_id)
        return {"siguiente": None, "resumen": "ningún anuncio suyo con las palabras probadas"}
    with _candado:
        _racha.clear()
    ids_propios = {a.biblioteca_id for a in propios}
    with con:  # lo que no es de la empresa no se guarda; si ya estaba de antes, se borra
        for ajeno in {a.biblioteca_id for a in todos} - ids_propios:
            con.execute("DELETE FROM anuncios_meta WHERE empresa_id = ? AND biblioteca_id = ?", (empresa_id, ajeno))
    nuevos, _ya = guardar(con, empresa_id, propios, {}, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    anotar(con, empresa_id, "con_anuncios", len(propios))
    con_ue = sorted((a for a in propios if a.transparencia_ue), key=lambda a: a.inicio or date.min, reverse=True)
    ids = [a.biblioteca_id for a in con_ue[:MAX_CIFRAS]]
    return {"siguiente": "cifras" if ids else None, "ids": ids,
            "resumen": f"{len(propios)} anuncios suyos ({nuevos} nuevos)"
                       + (f"; leo las cifras de {len(ids)}" if ids else "")}


def cifras(con: sqlite3.Connection, empresa_id: int, cuerpo: dict) -> str:
    """Los textos de «Detalles del anuncio» ({"id", "texto"}): cada uno vale si su texto lleva ese identificador y el
    anuncio es de la empresa. Guarda alcance, impresiones y desglose. Devuelve el resumen."""
    _empresa(con, empresa_id)
    detalles = cuerpo.get("detalles")
    if not isinstance(detalles, list) or len(detalles) > MAX_CIFRAS * 3:
        raise ErrorRadar("Dato no válido: detalles")
    guardadas = 0
    with con:
        for d in detalles:
            if not isinstance(d, dict) or not isinstance(d.get("texto"), str) or not isinstance(d.get("id"), str):
                continue
            texto = d["texto"]
            if not (m := RE_ID.search(texto)) or m.group(1) != d["id"]:  # el diálogo abierto era otro anuncio
                continue
            fila = con.execute("SELECT id FROM anuncios_meta WHERE biblioteca_id = ? AND empresa_id = ?",
                               (d["id"], empresa_id)).fetchone()
            if fila is None:
                continue
            d = detalle(texto[:MAX_TEXTO])
            con.execute("UPDATE anuncios_meta SET alcance_ue = COALESCE(?, alcance_ue),"
                        " impresiones_ue = COALESCE(?, impresiones_ue) WHERE id = ?",
                        (d.alcance_ue, d.impresiones_ue, fila["id"]))
            if d.segmentos:
                con.execute("DELETE FROM anuncios_meta_segmentos WHERE anuncio_id = ?", (fila["id"],))
                con.executemany(
                    "INSERT INTO anuncios_meta_segmentos (anuncio_id, ubicacion, rango_edad, sexo, alcance,"
                    " alcance_texto) VALUES (?, ?, ?, ?, ?, ?)",
                    [(fila["id"], s.ubicacion, s.rango_edad, s.sexo, s.alcance, s.alcance_texto) for s in d.segmentos])
            guardadas += 1
    return f"cifras de {guardadas} anuncios"


def reiniciar() -> None:
    """Para las pruebas: olvida la racha y cuándo trabajó la extensión."""
    global _visto
    with _candado:
        _racha.clear()
    _visto = 0.0

