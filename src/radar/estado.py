"""Resumen de un lote (`radar estado`): qué se importó y cómo va cada fase."""

import json
import sqlite3
from datetime import datetime

from radar.errores import ErrorRadar
from radar.exclusion import empresas_excluidas


def hora_local(iso_utc: str) -> str:
    """La base guarda UTC; se muestra en la hora del equipo."""
    return datetime.fromisoformat(iso_utc).astimezone().strftime("%Y-%m-%d %H:%M")


def listar_lotes(con: sqlite3.Connection) -> list[str]:
    filas = con.execute(
        "SELECT l.nombre, l.cliente, l.creado_en, COUNT(le.empresa_id) AS empresas"
        " FROM lotes l LEFT JOIN lote_empresas le ON le.lote_id = l.id"
        " GROUP BY l.id ORDER BY l.creado_en, l.id"
    ).fetchall()
    if not filas:
        return ["No hay lotes. Crea uno con: radar importar <archivo.csv> --cliente <cliente> --lote <nombre>"]
    lineas = ["Lotes:"]
    for f in filas:
        lineas.append(f"  {f['nombre']}  (cliente {f['cliente']}, {f['empresas']} empresas, creado {hora_local(f['creado_en'])[:10]})")
    lineas.append("Detalle de uno: radar estado --lote <nombre>")
    return lineas


def avance_lote(con: sqlite3.Connection, lote_id: int) -> dict:
    """Cifras de cada fase de un lote (las usan `radar estado` y el panel)."""

    def contar(sql: str) -> int:
        return con.execute(sql, (lote_id,)).fetchone()[0]

    total = contar("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?")
    sin_web = contar(
        "SELECT COUNT(*) FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NULL"
    )
    con_web = total - sin_web
    excluidas = set(empresas_excluidas(con, lote_id))
    a_procesar = con_web - len(excluidas)

    # Perfil hecho = empresas con web, no excluidas, con estado_perfil ya calculado.
    por_estado: dict[str, int] = {}
    for fila in con.execute(
        "SELECT e.id, e.estado_perfil FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NOT NULL AND e.estado_perfil IS NOT NULL",
        (lote_id,),
    ):
        if fila["id"] not in excluidas:
            por_estado[fila["estado_perfil"]] = por_estado.get(fila["estado_perfil"], 0) + 1
    perfil_hecho = sum(por_estado.values())
    desglose_perfil = " · ".join(f"{e} {n}" for e, n in sorted(por_estado.items()))
    con_senales = contar(
        "SELECT COUNT(DISTINCT o.empresa_id) FROM observaciones o"
        " JOIN lote_empresas le ON le.empresa_id = o.empresa_id WHERE le.lote_id = ?"
    )
    personas = contar(
        "SELECT COUNT(*) FROM personas p JOIN lote_empresas le ON le.empresa_id = p.empresa_id WHERE le.lote_id = ?"
    )
    emails = contar(
        "SELECT COUNT(*) FROM emails m JOIN lote_empresas le ON le.empresa_id = m.empresa_id WHERE le.lote_id = ?"
    )
    verificados = contar(
        "SELECT COUNT(*) FROM emails m JOIN lote_empresas le ON le.empresa_id = m.empresa_id"
        " WHERE le.lote_id = ? AND m.estado_verificacion = 'verificado'"
    )
    creditos = con.execute(
        "SELECT COALESCE(SUM(cantidad), 0) FROM creditos WHERE lote_id = ?", (lote_id,)
    ).fetchone()[0]
    creditos_por_servicio = dict(con.execute(
        "SELECT verificador, SUM(cantidad) FROM creditos WHERE lote_id = ? GROUP BY verificador ORDER BY verificador",
        (lote_id,)).fetchall())
    personas_por_fuente = dict(con.execute(
        "SELECT COALESCE(p.fuente, 'web'), COUNT(*) FROM personas p JOIN lote_empresas le ON le.empresa_id = p.empresa_id"
        " WHERE le.lote_id = ? GROUP BY 1", (lote_id,)).fetchall())
    from radar import motor

    motor.al_dia(con, lote_id)  # la puntuación guardada, rehecha si algún dato cambió desde la última
    grupos = dict(
        con.execute(
            "SELECT grupo, COUNT(*) FROM puntuaciones WHERE lote_id = ? GROUP BY grupo", (lote_id,)
        ).fetchall()
    )
    exportados = contar("SELECT COUNT(*) FROM exportaciones WHERE lote_id = ?")
    direcciones = contar(
        "SELECT COUNT(*) FROM direcciones d JOIN lote_empresas le ON le.empresa_id = d.empresa_id WHERE le.lote_id = ?"
    )
    return {
        "total": total, "sin_web": sin_web, "con_web": con_web, "excluidas": len(excluidas),
        "a_procesar": a_procesar, "perfil_hecho": perfil_hecho, "por_estado": por_estado,
        "desglose_perfil": desglose_perfil, "con_senales": con_senales, "personas": personas, "emails": emails,
        "verificados": verificados, "creditos": creditos, "grupos": grupos, "exportados": exportados,
        "creditos_por_servicio": creditos_por_servicio, "personas_por_fuente": personas_por_fuente,
        "direcciones": direcciones,
    }


_FUENTES = (("web", "web"), ("csv", "CSV"), ("borme", "BORME"), ("hunter", "Hunter"))


def _por_fuente(cuenta: dict) -> str:
    return " · ".join(f"{etiqueta} {cuenta[f]}" for f, etiqueta in _FUENTES if cuenta.get(f))


def resumen_lote(con: sqlite3.Connection, nombre: str) -> list[str]:
    lote = con.execute("SELECT * FROM lotes WHERE nombre = ?", (nombre,)).fetchone()
    if lote is None:
        raise ErrorRadar(f"No existe el lote '{nombre}'")
    lote_id = lote["id"]
    a = avance_lote(con, lote_id)
    total, sin_web, con_web, a_procesar = a["total"], a["sin_web"], a["con_web"], a["a_procesar"]
    perfil_hecho, desglose_perfil, con_senales = a["perfil_hecho"], a["desglose_perfil"], a["con_senales"]
    personas, emails, verificados, creditos = a["personas"], a["emails"], a["verificados"], a["creditos"]
    grupos, exportados = a["grupos"], a["exportados"]

    lineas = [
        f"Lote {lote['nombre']} · cliente {lote['cliente']} · creado {hora_local(lote['creado_en'])}"
        f" · archivo {lote['archivo_origen'] or '-'}",
        "",
    ]

    ultima = con.execute(
        "SELECT resumen_json FROM ejecuciones WHERE fase = 'importar' AND lote_id = ? ORDER BY id DESC LIMIT 1",
        (lote_id,),
    ).fetchone()
    if ultima:
        r = json.loads(ultima["resumen_json"])
        lineas.append(
            f"Última importación: {r['filas']} filas · {r['empresas_nuevas']} empresas nuevas"
            f" · {r['empresas_reutilizadas']} ya conocidas · {r['duplicadas_en_archivo']} duplicadas en el archivo"
            f" · {r['ya_en_lote']} ya estaban en el lote · {r['sin_web']} sin web"
        )

    lineas += [
        f"Empresas en el lote: {total}  (con web {con_web} · sin web {sin_web})",
        f"Excluidas:           {a['excluidas']}",
        f"Para procesar:       {a_procesar}",
        "",
        f"Perfil:      {perfil_hecho} / {a_procesar}" + (f"  ({desglose_perfil})" if desglose_perfil else ""),
        f"Señales:     {con_senales} empresas con señales",
        f"Decisores:   {personas} personas" + (f"  ({_por_fuente(a['personas_por_fuente'])})" if personas else ""),
        f"Direcciones: {a['direcciones']} empresas con dirección de su web",
        f"Emails:      {emails} ({verificados} verificados)",
        f"Créditos:    {creditos:g}" + (f"  ({' · '.join(f'{s} {n:g}' for s, n in a['creditos_por_servicio'].items())})"
                                        if creditos else ""),
        "Puntuación:  " + (" · ".join(f"{g}: {n}" for g, n in sorted(grupos.items())) if grupos else "sin puntuar"),
        f"Exportados:  {exportados} emails",
    ]
    return lineas
