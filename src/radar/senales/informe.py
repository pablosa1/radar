"""`radar informe <dominio>`: cada señal de una empresa con su valor, evidencia y origen."""

import json
import sqlite3

from radar.decisores import ETIQUETAS_FUENTE
from radar.dominios import normalizar_dominio
from radar.errores import ErrorRadar
from radar.estado import hora_local
from radar.senales.catalogo import catalogo


def formatear_valor(valor) -> str:
    if valor is None:
        return "desconocido"
    if valor is True:
        return "sí"
    if valor is False:
        return "no"
    if isinstance(valor, list):
        if not valor:
            return "ninguna"
        return ", ".join(f"{v['red']} {v['usuario']}" if isinstance(v, dict) else str(v) for v in valor)
    return str(valor)


def informe_empresa(con: sqlite3.Connection, web: str) -> list[str]:
    dominio = normalizar_dominio(web)
    empresa = con.execute("SELECT * FROM empresas WHERE dominio = ?", (dominio,)).fetchone() if dominio else None
    if empresa is None:
        raise ErrorRadar(f"No hay ninguna empresa con la web '{web}'")
    lotes = con.execute(
        "SELECT l.nombre, l.cliente FROM lote_empresas le JOIN lotes l ON l.id = le.lote_id"
        " WHERE le.empresa_id = ? ORDER BY l.id", (empresa["id"],)
    ).fetchall()
    perfil = empresa["estado_perfil"] or "sin perfil"
    if empresa["perfil_detalle"]:
        perfil += f" ({empresa['perfil_detalle']})"
    lineas = [
        f"{empresa['nombre'] or dominio} · {dominio}",
        f"Perfil: {perfil}" + (f" · {hora_local(empresa['perfil_en'])}" if empresa["perfil_en"] else ""),
        "Lotes: " + (", ".join(f"{l['nombre']} ({l['cliente']})" for l in lotes) or "-"),
        "",
    ]
    personas = con.execute(
        "SELECT * FROM personas WHERE empresa_id = ? ORDER BY prioridad_cargo, id", (empresa["id"],)).fetchall()
    emails = con.execute(
        "SELECT m.*, p.nombre_completo FROM emails m LEFT JOIN personas p ON p.id = m.persona_id"
        " WHERE m.empresa_id = ? ORDER BY m.tipo DESC, m.id", (empresa["id"],)).fetchall()
    if personas or emails:
        lineas.append("Personas:" if personas else "Personas: ninguna")
        for p in personas:
            dueno = " · probable dueño" if p["es_probable_dueno"] else ""
            como = ", ".join(x for x in (ETIQUETAS_FUENTE.get(p["fuente"] or "web", p["fuente"]),
                                         p["metodo_extraccion"], f"confianza {p['confianza']}") if x)
            lineas.append(f"  {p['nombre_completo']} · {p['cargo'] or 'sin cargo'}{dueno} ({como})")
            for extra in (p["detalle"], p["url_origen"]):
                if extra:
                    lineas.append(f"      {extra}")
        lineas.append("Emails:")
        for m in emails:
            de = f" de {m['nombre_completo']}" if m["nombre_completo"] else ""
            patron = f", formato {m['patron']}" if m["patron"] else ""
            estado = m["estado_verificacion"] or "sin verificar"
            lineas.append(f"  {m['email']} · {m['tipo']}{de} · {m['origen']}{patron} · {estado}")
        lineas.append("")
    actuales = {
        f["senal"]: f for f in con.execute("SELECT * FROM senales_actuales WHERE empresa_id = ?", (empresa["id"],))
    }
    if not actuales:
        lineas.append("Sin señales todavía: radar senales --lote <lote>")
        return lineas
    for id_senal, definicion in catalogo().items():
        if definicion.fase in ("instagram", "meta"):  # no se guardan: salen al puntuar, en la ficha del panel
            continue
        f = actuales.get(id_senal)
        if f is None:
            lineas.append(f"{definicion.nombre}: sin calcular")
            continue
        valor = formatear_valor(json.loads(f["valor_json"]) if f["valor_json"] is not None else None)
        confianza = f" (confianza {f['confianza']})" if f["confianza"] else ""
        lineas.append(f"{definicion.nombre} [{id_senal}]: {valor}{confianza}")
        detalle = " · ".join(x for x in (f["evidencia"], f["url_origen"]) if x)
        if detalle:
            lineas.append(f"    {detalle}")
    return lineas
