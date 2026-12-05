"""Fase 6: puntuar (docs/01_especificacion.md, apartado 8), según la ficha del cliente.

Reglas, en este orden:
1. Descartada: excluida; sin web; fuera de `municipios` o `sectores` (si la ficha los pone y la empresa
   trae el dato); una señal de `descartar_si`; o sin email utilizable.
2. A: email de persona verificado (o arriesgado, si la ficha acepta arriesgados) + una señal clave.
3. B: email de persona verificado, sin señal clave, con encaje >= `umbral_b`.
4. C: email arriesgado (el dominio acepta todo), solo email genérico o encaje bajo.

Encaje: suma de `pesos` de las señales presentes (las de apoyo sin peso valen 1). Una señal está
presente si su valor es sí, un texto o una lista no vacía; las revisiones manuales, si su último
valor es sí. Los puntos ordenan dentro de cada grupo (cada señal clave suma 10).

Una señal de confianza baja (p. ej. "sin Instagram" en una web pintada con JavaScript) no cuenta
ni como clave ni para el encaje; el motivo lo dice.
Una web caída, no encontrada o aparcada solo descarta si no hay email utilizable: un contacto ya
verificado sigue valiendo aunque la web falle hoy.
Un email excluido nunca cuenta como utilizable, aunque esté verificado.
"""

import json
import sqlite3
from dataclasses import dataclass, field

from radar.db import ahora
from radar.exclusion import email_excluido, empresas_excluidas
from radar.ficha import PREFIJO_REVISION
from radar.nombres import sin_tildes

PUNTOS_CLAVE = 10
VALORES_SI = {"si", "sí", "true", "1", "x", "yes"}
_WEB_CAIDA = {"caida": "web caída", "no_encontrada": "web no encontrada", "aparcada": "dominio aparcado",
              "sin_web": "sin web"}


@dataclass
class Senal:
    id: str
    nombre: str
    valor: object
    evidencia: str | None
    url: str | None
    confianza: str | None = None


@dataclass
class EmailEmpresa:
    id: int
    email: str
    tipo: str
    origen: str
    estado: str | None
    persona_id: int | None
    excluido: bool


@dataclass
class Empresa:
    id: int
    fila: dict
    excluida: bool
    senales: dict[str, Senal] = field(default_factory=dict)
    revisiones: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)  # campo → (valor, nota)
    personas: dict[int, dict] = field(default_factory=dict)
    emails: list[EmailEmpresa] = field(default_factory=list)


@dataclass
class Puntuacion:
    empresa: Empresa
    grupo: str  # A, B, C o descartada
    motivo: str
    puntos: int = 0
    claves: list[str] = field(default_factory=list)
    encaje: list[tuple[str, int]] = field(default_factory=list)
    senal_principal: Senal | None = None


def presente(valor) -> bool:
    if valor is True:
        return True
    if isinstance(valor, (str, list, dict)):
        return len(valor) > 0
    return False


def _nombres_senales() -> dict[str, str]:
    from radar.senales.catalogo import catalogo

    return {k: d.nombre for k, d in catalogo().items()}


def cargar_empresas(con: sqlite3.Connection, lote_id: int, ids: list[int] | None = None) -> list[Empresa]:
    """Empresas del lote con sus señales, revisiones, personas y emails (solo las de `ids`, si se da)."""
    nombres = _nombres_senales()
    excluidas = set(empresas_excluidas(con, lote_id))
    empresas: dict[int, Empresa] = {}
    filtro, parametros = "", [lote_id]
    if ids is not None:
        filtro = f" AND e.id IN ({','.join('?' * len(ids))})" if ids else " AND 0"
        parametros += list(ids)
    for f in con.execute(
            "SELECT e.* FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id WHERE le.lote_id = ?"
            + filtro + " ORDER BY e.id", parametros):
        empresas[f["id"]] = Empresa(f["id"], dict(f), f["id"] in excluidas)
    if not empresas:
        return []
    marcas = ",".join("?" * len(empresas))
    ids = list(empresas)
    for f in con.execute(f"SELECT * FROM senales_actuales WHERE empresa_id IN ({marcas})", ids):
        valor = json.loads(f["valor_json"]) if f["valor_json"] is not None else None
        empresas[f["empresa_id"]].senales[f["senal"]] = Senal(
            f["senal"], nombres.get(f["senal"], f["senal"]), valor, f["evidencia"], f["url_origen"], f["confianza"])
    for f in con.execute(f"SELECT * FROM revisiones_manuales WHERE empresa_id IN ({marcas}) ORDER BY revisada_en, id",
                         ids):
        empresas[f["empresa_id"]].revisiones[f["campo"]] = (f["valor"], f["nota"])  # la última manda
    for f in con.execute(f"SELECT * FROM personas WHERE empresa_id IN ({marcas})", ids):
        empresas[f["empresa_id"]].personas[f["id"]] = dict(f)
    for f in con.execute(f"SELECT * FROM emails WHERE empresa_id IN ({marcas}) ORDER BY id", ids):
        empresas[f["empresa_id"]].emails.append(EmailEmpresa(
            f["id"], f["email"], f["tipo"], f["origen"], f["estado_verificacion"], f["persona_id"],
            email_excluido(con, f["email"])))
    return list(empresas.values())


def _revision(empresa: Empresa, senal: str) -> Senal | None:
    campo = senal[len(PREFIJO_REVISION):]
    valor, nota = empresa.revisiones.get(campo, (None, None))
    if valor is None or sin_tildes(str(valor).strip()) not in {sin_tildes(v) for v in VALORES_SI}:
        return None
    return Senal(senal, f"revisión manual: {campo.replace('_', ' ')}", True, nota or "revisión manual", None, "alta")


def senal_presente(empresa: Empresa, id_senal: str) -> Senal | None:
    if id_senal.startswith(PREFIJO_REVISION):
        return _revision(empresa, id_senal)
    s = empresa.senales.get(id_senal)
    return s if s is not None and presente(s.valor) else None


def _fuera(valor: str | None, permitidos: list[str]) -> bool:
    if not permitidos or not valor or not valor.strip():
        return False  # sin filtro, o la empresa no trae el dato: cuenta como dentro
    return sin_tildes(valor.strip()) not in {sin_tildes(p.strip()) for p in permitidos}


def utilizables(empresa: Empresa, ficha: dict) -> tuple[list[EmailEmpresa], list[EmailEmpresa], list[EmailEmpresa]]:
    """(personales para A/B, personales arriesgados que no se aceptan, genéricos utilizables)."""
    validos = ("verificado", "arriesgado") if ficha.get("aceptar_arriesgados") else ("verificado",)
    personales = [m for m in empresa.emails if m.tipo == "personal" and not m.excluido]
    buenos = [m for m in personales if m.estado in validos]
    arriesgados = [m for m in personales if m.estado == "arriesgado" and m not in buenos]
    genericos = [m for m in empresa.emails if m.tipo == "generico" and not m.excluido and m.estado != "invalido"]
    return buenos, arriesgados, genericos


def puntuar_empresa(empresa: Empresa, ficha: dict) -> Puntuacion:
    def descartada(motivo: str) -> Puntuacion:
        return Puntuacion(empresa, "descartada", motivo)

    fila = empresa.fila
    if empresa.excluida:
        return descartada("excluida (lista de exclusión)")
    if not fila["dominio"]:
        return descartada("sin web")
    if _fuera(fila.get("municipio"), ficha.get("municipios") or []):
        return descartada(f"fuera de zona: {fila['municipio']}")
    if _fuera(fila.get("sector"), ficha.get("sectores") or []):
        return descartada(f"fuera de sector: {fila['sector']}")
    for id_senal in ficha.get("descartar_si") or []:
        s = senal_presente(empresa, id_senal)
        if s is not None:
            return descartada(f"{s.nombre}" + (f" ({s.evidencia})" if s.evidencia else ""))
    bajas: list[str] = []

    def cuenta(s: Senal | None) -> bool:
        if s is None:
            return False
        if s.confianza == "baja":
            if s.nombre not in bajas:
                bajas.append(s.nombre)
            return False
        return True

    claves = [s for s in (senal_presente(empresa, k) for k in ficha.get("senales_clave") or []) if cuenta(s)]
    pesos = {k: 1 for k in ficha.get("senales_apoyo") or []} | dict(ficha.get("pesos") or {})
    encaje = [(s, p) for s, p in ((senal_presente(empresa, k), p) for k, p in pesos.items() if p) if cuenta(s)]
    puntos_encaje = sum(p for _s, p in encaje)
    detalle_encaje = (f"encaje {puntos_encaje}" + (" (" + ", ".join(
        f"{s.nombre}{'' if p > 0 else f' {p}'}" for s, p in encaje) + ")" if encaje else ""))
    if bajas:
        detalle_encaje += f" · sin contar por confianza baja: {', '.join(bajas)}"
    principal = claves[0] if claves else max(
        (s for s, p in encaje if p > 0), key=lambda s: pesos[s.id], default=None)
    resultado = Puntuacion(empresa, "C", "", PUNTOS_CLAVE * len(claves) + puntos_encaje,
                           [s.id for s in claves], [(s.id, p) for s, p in encaje], principal)

    buenos, arriesgados, genericos = utilizables(empresa, ficha)
    if buenos and claves:
        resultado.grupo, resultado.motivo = "A", f"A: {', '.join(s.nombre for s in claves)} · {detalle_encaje}"
    elif buenos and puntos_encaje >= int(ficha.get("umbral_b", 1)):
        resultado.grupo, resultado.motivo = "B", f"B: sin señal clave · {detalle_encaje}"
    elif buenos:
        resultado.motivo = f"C: encaje bajo (umbral {ficha.get('umbral_b', 1)}) · {detalle_encaje}"
    elif arriesgados:
        resultado.motivo = f"C: email de persona arriesgado (el dominio acepta todo) · {detalle_encaje}"
    elif genericos:
        resultado.motivo = f"C: solo email genérico · {detalle_encaje}"
    else:
        if fila["estado_perfil"] in _WEB_CAIDA:
            return descartada(_WEB_CAIDA[fila["estado_perfil"]])
        if fila["estado_perfil"] is None:
            return descartada("sin email utilizable (falta el perfil)")
        if fila["estado_perfil"] != "ok":
            return descartada(f"sin email utilizable (perfil: {fila['estado_perfil']})")
        pendientes = [m for m in empresa.emails if m.tipo == "personal" and not m.excluido and m.estado is None]
        if pendientes:
            return descartada("sin email utilizable: email de persona sin verificar (radar verificar)")
        if not empresa.emails:
            return descartada("sin email utilizable: no se encontró ninguno (radar decisores)")
        return descartada("sin email utilizable: inválidos, desconocidos o excluidos")
    return resultado


ORDEN_GRUPOS = {"A": 0, "B": 1, "C": 2, "descartada": 3}


def puntuar(con: sqlite3.Connection, lote_id: int, ficha: dict, cliente: str) -> list[Puntuacion]:
    """Puntúa todas las empresas del lote y guarda el resultado (sustituye la puntuación anterior)."""
    resultados = [puntuar_empresa(e, ficha) for e in cargar_empresas(con, lote_id)]
    resultados.sort(key=lambda r: (ORDEN_GRUPOS[r.grupo], -r.puntos, r.empresa.fila["dominio"] or ""))
    momento = ahora()
    with con:
        con.execute("DELETE FROM puntuaciones WHERE lote_id = ?", (lote_id,))
        con.executemany(
            "INSERT INTO puntuaciones (lote_id, empresa_id, cliente, grupo, motivo, puntuada_en) VALUES (?, ?, ?, ?, ?, ?)",
            [(lote_id, r.empresa.id, cliente, r.grupo, r.motivo, momento) for r in resultados])
    return resultados
