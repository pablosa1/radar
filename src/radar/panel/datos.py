"""Consultas del panel (docs/04_arquitectura.md, "Panel local"). Solo leen, salvo `revisar`.

El grupo de cada empresa se calcula al abrir la página con la ficha del cliente (sin guardarlo), así
una revisión manual o una exclusión nueva se ven al momento. `radar puntuar` y exportar sí lo guardan.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from radar.config import cargar_ficha
from radar.db import ahora
from radar.decisores import ETIQUETAS_FUENTE
from radar.errores import ErrorRadar
from radar.estado import avance_lote, hora_local
from radar.exclusion import email_excluido, empresas_excluidas
from radar.ficha import PREFIJO_REVISION
from radar.puntuacion import (ORDEN_GRUPOS, Empresa, EmailEmpresa, Puntuacion, cargar_empresas, presente,
                              puntuar_empresa, senal_presente)
from radar.senales.catalogo import catalogo
from radar.senales.informe import formatear_valor

# Campos de revisión manual de docs/04; la ficha puede añadir otros con `revision_manual:<campo>`.
CAMPOS_REVISION = ("redes_abandonadas", "anuncios_activos", "apertura_reciente")
VALORES_REVISION = ("sí", "no")
ESTADOS_EMAIL = ("verificado", "arriesgado", "desconocido", "invalido", "sin_verificar", "sin_email")
_RANGO_ESTADO = {"verificado": 0, "arriesgado": 1, "desconocido": 2, None: 3, "invalido": 4}


def fecha(iso: str | None) -> str:
    return hora_local(iso) if iso else ""


def fecha_archivo(ruta: Path) -> str:
    return datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def enlace_seguro(url: str | None) -> str | None:
    """Solo enlaces http(s): una URL sacada de una web no puede ser `javascript:`."""
    if url and url.strip().lower().startswith(("http://", "https://")):
        return url.strip()
    return None


# --- Lotes -----------------------------------------------------------------------------------------

def lotes(con: sqlite3.Connection) -> list[dict]:
    filas = con.execute("SELECT * FROM lotes ORDER BY creado_en DESC, id DESC").fetchall()
    salida = []
    for f in filas:
        ultima = con.execute("SELECT fin FROM ejecuciones WHERE lote_id = ? AND fase = 'exportar'"
                             " ORDER BY id DESC LIMIT 1", (f["id"],)).fetchone()
        salida.append({"id": f["id"], "nombre": f["nombre"], "cliente": f["cliente"], "creado": fecha(f["creado_en"]),
                       "avance": avance_lote(con, f["id"]), "exportado": fecha(ultima["fin"]) if ultima else ""})
    return salida


def lote_por_id(con: sqlite3.Connection, lote_id: int) -> sqlite3.Row:
    fila = con.execute("SELECT * FROM lotes WHERE id = ?", (lote_id,)).fetchone()
    if fila is None:
        raise ErrorRadar("No existe ese lote")
    return fila


# --- Empresas de un lote ---------------------------------------------------------------------------

def mejor_email(empresa: Empresa) -> EmailEmpresa | None:
    """El email que mejor representa a la empresa: el de mejor estado; a igualdad, el de persona."""
    candidatos = [m for m in empresa.emails if not m.excluido]
    if not candidatos:
        return None
    return min(candidatos, key=lambda m: (_RANGO_ESTADO.get(m.estado, 3), m.tipo != "personal", m.id))


def estado_email(m: EmailEmpresa | None) -> str:
    if m is None:
        return "sin_email"
    return m.estado or "sin_verificar"


@dataclass
class FilaEmpresa:
    id: int
    nombre: str
    dominio: str | None
    municipio: str
    provincia: str
    grupo: str
    motivo: str
    claves: list[str] = field(default_factory=list)
    apoyo: list[str] = field(default_factory=list)
    persona: str = ""
    cargo: str = ""
    email: str = ""
    estado: str = "sin_email"
    excluida: bool = False
    servicio: str = ""


@dataclass
class TablaLote:
    lote: dict
    ficha: bool
    filas: list[FilaEmpresa]
    total: int
    grupos: dict[str, int]
    senales: list[tuple[str, str]]  # (id, nombre) que aparecen en el lote, para el filtro
    municipios: list[str]
    servicios: list[str]


def _puntuar(empresas: list[Empresa], ficha: dict | None) -> list[Puntuacion]:
    if ficha is None:
        return [Puntuacion(e, "sin ficha", "el cliente del lote no tiene ficha") for e in empresas]
    return [puntuar_empresa(e, ficha) for e in empresas]


def tabla_lote(con: sqlite3.Connection, lote_id: int, *, grupo: str = "", senal: str = "", email: str = "",
               municipio: str = "", servicio: str = "") -> TablaLote:
    lote = lote_por_id(con, lote_id)
    ficha = cargar_ficha(lote["cliente"])
    nombres = {k: d.nombre for k, d in catalogo().items()}
    resultados = _puntuar(cargar_empresas(con, lote["id"]), ficha)

    presentes: set[str] = set()
    municipios: set[str] = set()
    grupos: dict[str, int] = {}
    for r in resultados:
        grupos[r.grupo] = grupos.get(r.grupo, 0) + 1
        presentes |= {k for k, s in r.empresa.senales.items() if presente(s.valor)}
        if (r.empresa.fila.get("municipio") or "").strip():
            municipios.add(r.empresa.fila["municipio"].strip())
    revisiones = [k for k in (ficha or {}).get("senales_clave", []) + (ficha or {}).get("senales_apoyo", [])
                  if k.startswith(PREFIJO_REVISION)]
    opciones = sorted(((k, nombres.get(k, k)) for k in presentes), key=lambda x: x[1].lower())
    opciones += [(k, "revisión manual: " + k[len(PREFIJO_REVISION):].replace("_", " ")) for k in revisiones]

    filas = []
    for r in sorted(resultados, key=lambda r: (ORDEN_GRUPOS.get(r.grupo, 9), -r.puntos,
                                                r.empresa.fila["dominio"] or "")):
        e = r.empresa
        m = mejor_email(e)
        if grupo and r.grupo != grupo:
            continue
        if senal and senal_presente(e, senal) is None:
            continue
        if email and estado_email(m) != email:
            continue
        if municipio and (e.fila.get("municipio") or "").strip().lower() != municipio.strip().lower():
            continue
        if servicio and r.servicio != servicio:
            continue
        persona = e.personas.get(m.persona_id) if m and m.persona_id else None
        if persona is None and e.personas:
            persona = min(e.personas.values(), key=lambda p: (p["prioridad_cargo"] or 99, p["id"]))
        filas.append(FilaEmpresa(
            id=e.id, nombre=e.fila.get("nombre") or "", dominio=e.fila["dominio"],
            municipio=e.fila.get("municipio") or "", provincia=r.provincia or "", grupo=r.grupo, motivo=r.motivo,
            servicio=r.servicio,
            claves=[s.nombre for s in (senal_presente(e, k) for k in r.claves) if s],
            apoyo=[s.nombre for s in (senal_presente(e, k) for k, p in r.encaje if p > 0) if s],
            persona=persona["nombre_completo"] if persona else "", cargo=(persona["cargo"] or "") if persona else "",
            email=m.email if m else "", estado=estado_email(m), excluida=e.excluida))
    return TablaLote(lote=dict(lote), ficha=ficha is not None, filas=filas, total=len(resultados), grupos=grupos,
                     senales=opciones, municipios=sorted(municipios, key=str.lower),
                     servicios=[sv["nombre"] for sv in (ficha or {}).get("servicios") or []])


# --- Ficha de empresa ------------------------------------------------------------------------------

def campos_revision(ficha: dict | None) -> list[str]:
    campos = list(CAMPOS_REVISION)
    for k in (ficha or {}).get("senales_clave", []) + (ficha or {}).get("senales_apoyo", []):
        if k.startswith(PREFIJO_REVISION) and k[len(PREFIJO_REVISION):] not in campos:
            campos.append(k[len(PREFIJO_REVISION):])
    return campos


def ficha_empresa(con: sqlite3.Connection, empresa_id: int, lote_id: int | None = None) -> dict:
    empresa = con.execute("SELECT * FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if empresa is None:
        raise ErrorRadar("No existe esa empresa")
    lotes_empresa = con.execute(
        "SELECT l.* FROM lote_empresas le JOIN lotes l ON l.id = le.lote_id WHERE le.empresa_id = ?"
        " ORDER BY l.creado_en DESC, l.id DESC", (empresa_id,)).fetchall()
    lote = next((l for l in lotes_empresa if l["id"] == lote_id), lotes_empresa[0] if lotes_empresa else None)
    ficha = cargar_ficha(lote["cliente"]) if lote else None
    grupo = None
    if lote is not None:
        e = next(iter(cargar_empresas(con, lote["id"], [empresa_id])), None)
        if e is not None:
            p = _puntuar([e], ficha)[0]
            grupo = {"grupo": p.grupo, "motivo": p.motivo, "excluida": e.excluida, "servicio": p.servicio,
                     "oferta": p.oferta_entrada, "provincia": p.provincia}
    excluida = lote is not None and empresa_id in set(empresas_excluidas(con, lote["id"]))

    definiciones = catalogo()
    senales = []
    for f in con.execute("SELECT * FROM senales_actuales WHERE empresa_id = ?", (empresa_id,)):
        d = definiciones.get(f["senal"])
        valor = json.loads(f["valor_json"]) if f["valor_json"] is not None else None
        senales.append({"id": f["senal"], "nombre": d.nombre if d else f["senal"],
                        "familia": d.familia if d else "", "valor": formatear_valor(valor),
                        "positiva": presente(valor), "evidencia": f["evidencia"] or "",
                        "url": enlace_seguro(f["url_origen"]), "url_texto": f["url_origen"] or "",
                        "confianza": f["confianza"] or "", "fecha": fecha(f["observada_en"])})
    orden = list(definiciones)
    senales.sort(key=lambda s: (orden.index(s["id"]) if s["id"] in orden else len(orden), s["id"]))

    personas = [dict(f) | {"url": enlace_seguro(f["url_origen"]), "fecha": fecha(f["extraida_en"]),
                           "fuente_texto": ETIQUETAS_FUENTE.get(f["fuente"] or "web", f["fuente"])}
                for f in con.execute("SELECT * FROM personas WHERE empresa_id = ?"
                                     " ORDER BY COALESCE(prioridad_cargo, 99), id", (empresa_id,))]
    nombres_persona = {p["id"]: p["nombre_completo"] for p in personas}
    emails = [dict(f) | {"persona": nombres_persona.get(f["persona_id"], ""), "fecha": fecha(f["verificado_en"]),
                         "excluido": email_excluido(con, f["email"])}
              for f in con.execute("SELECT * FROM emails WHERE empresa_id = ? ORDER BY id", (empresa_id,))]
    historial = [{"nombre": definiciones[f["senal"]].nombre if f["senal"] in definiciones else f["senal"],
                  "valor": formatear_valor(json.loads(f["valor_json"]) if f["valor_json"] is not None else None),
                  "evidencia": f["evidencia"] or "", "fecha": fecha(f["observada_en"])}
                 for f in con.execute("SELECT * FROM observaciones WHERE empresa_id = ?"
                                      " ORDER BY observada_en DESC, id DESC LIMIT 200", (empresa_id,))]
    revisiones = [dict(f) | {"fecha": fecha(f["revisada_en"])}
                  for f in con.execute("SELECT * FROM revisiones_manuales WHERE empresa_id = ?"
                                       " ORDER BY revisada_en DESC, id DESC", (empresa_id,))]
    return {
        "empresa": dict(empresa) | {"web": enlace_seguro(f"https://{empresa['dominio']}") if empresa["dominio"] else None,
                                    "perfil_fecha": fecha(empresa["perfil_en"])},
        "lote": dict(lote) if lote else None, "lotes": [dict(l) for l in lotes_empresa], "grupo": grupo,
        "excluida": excluida, "senales": senales, "personas": personas, "emails": emails,
        "historial": historial, "revisiones": revisiones, "campos": campos_revision(ficha),
        "valores": VALORES_REVISION,
    }


def revisar(con: sqlite3.Connection, empresa_id: int, campo: str, valor: str, nota: str, campos: list[str]) -> None:
    """Guarda una revisión manual. La última de cada campo es la que cuenta."""
    if campo not in campos:
        raise ErrorRadar(f"Campo de revisión no válido: {campo}")
    if valor not in VALORES_REVISION:
        raise ErrorRadar("El valor de la revisión tiene que ser sí o no")
    if con.execute("SELECT 1 FROM empresas WHERE id = ?", (empresa_id,)).fetchone() is None:
        raise ErrorRadar("No existe esa empresa")
    with con:
        con.execute("INSERT INTO revisiones_manuales (empresa_id, campo, valor, nota, autor, revisada_en)"
                    " VALUES (?, ?, ?, ?, 'panel', ?)", (empresa_id, campo, valor, nota.strip()[:500] or None, ahora()))


# --- Exclusiones y créditos ------------------------------------------------------------------------

def exclusiones(con: sqlite3.Connection, buscar: str = "", limite: int = 200) -> tuple[list[dict], int]:
    total = con.execute("SELECT COUNT(*) FROM exclusiones").fetchone()[0]
    patron = f"%{buscar.strip().lower()}%"
    filas = con.execute(
        "SELECT * FROM exclusiones WHERE valor LIKE ? OR LOWER(COALESCE(motivo, '')) LIKE ?"
        " ORDER BY creada_en DESC, id DESC LIMIT ?", (patron, patron, limite)).fetchall()
    return [dict(f) | {"fecha": fecha(f["creada_en"])} for f in filas], total


def creditos(con: sqlite3.Connection) -> dict:
    por_verificador = [dict(f) for f in con.execute(
        "SELECT verificador, COUNT(*) AS llamadas, SUM(cantidad) AS creditos, MIN(gastado_en) AS desde,"
        " MAX(gastado_en) AS hasta FROM creditos GROUP BY verificador ORDER BY creditos DESC")]
    for f in por_verificador:
        f["desde"], f["hasta"] = fecha(f["desde"]), fecha(f["hasta"])
    por_lote = [dict(f) for f in con.execute(
        "SELECT COALESCE(l.nombre, '(lote borrado)') AS lote, c.verificador, COUNT(*) AS llamadas,"
        " SUM(c.cantidad) AS creditos FROM creditos c LEFT JOIN lotes l ON l.id = c.lote_id"
        " GROUP BY c.lote_id, c.verificador ORDER BY lote, c.verificador")]
    por_mes = [dict(f) for f in con.execute(
        "SELECT SUBSTR(gastado_en, 1, 7) AS mes, verificador, SUM(cantidad) AS creditos FROM creditos"
        " GROUP BY mes, verificador ORDER BY mes DESC, verificador")]
    total = con.execute("SELECT COALESCE(SUM(cantidad), 0) FROM creditos").fetchone()[0]
    return {"por_verificador": por_verificador, "por_lote": por_lote, "por_mes": por_mes, "total": total}
