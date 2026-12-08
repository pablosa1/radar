"""Fase 5: verificar los emails (docs/01_especificacion.md, apartado 7, y docs/03, apartado 3).

- Por defecto solo los emails de persona: un genérico deja el contacto en «solo email genérico» y no necesita
  verificación (`--genericos` para incluirlos; el plan B añade los suyos al final).
- De una persona con varios candidatos se verifican en orden y se para en cuanto uno sale verificado
  o arriesgado (dominio que acepta todo: los demás candidatos darían lo mismo y gastarían créditos).
- Caché de 90 días por email (7 días si salió `desconocido`, que suele ser algo pasajero). `--forzar` la ignora.
- Nunca se verifica un email de una empresa excluida ni un email excluido: se cruza la lista justo
  antes de cada llamada.
- Límite de créditos por ejecución (`--max-creditos`, obligatorio) y registro de cada crédito gastado.
- Cada resultado se guarda en cuanto llega: si la fase se para, lo ya pagado no se pierde.
- Plan B (`alternativa_generico` en la ficha): de las empresas con persona se añade al final un
  genérico, que solo se comprueba si al llegar su turno ningún email de persona de esa empresa ha
  salido verificado o arriesgado, ni queda ninguno por comprobar.
"""

import json
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from radar import correo
from radar.db import ahora
from radar.exclusion import anadir, dominio_excluido, email_excluido, empresas_excluidas
from radar.verificadores.base import ErrorVerificador, ResultadoVerificacion, SinCreditos, Verificador

DIAS_CACHE = 90
DIAS_CACHE_DESCONOCIDO = 7
ORDEN_ESTADOS = ("verificado", "arriesgado", "desconocido", "invalido")
RESUELVEN_PERSONA = ("verificado", "arriesgado")  # tras uno de estos no se prueban más candidatos


@dataclass
class Pendiente:
    email_id: int
    email: str
    empresa_id: int
    persona_id: int | None
    tipo: str
    dominio_empresa: str | None = None
    alternativa: bool = False  # genérico del plan B: solo si la empresa se queda sin email de persona


@dataclass
class Plan:
    pendientes: list[Pendiente] = field(default_factory=list)
    excluidos: int = 0  # emails de empresas excluidas o en la lista de exclusión
    en_cache: int = 0  # comprobados hace poco
    genericos_omitidos: int = 0
    persona_ya_verificada: int = 0  # otros candidatos de una persona con email verificado o arriesgado
    alternativas: int = 0  # genéricos del plan B (al final; solo si la persona no sale)
    sin_correo: int = 0  # su dominio no recibe correo (sin MX, ya consultado): no se gasta en ellos

    def estimacion(self, verificador: Verificador) -> float:
        """Créditos como mucho (si una persona sale verificada a la primera, sus otros candidatos no se gastan)."""
        return len(self.pendientes) * verificador.creditos_por_email


@dataclass
class ResumenVerificacion:
    comprobados: int = 0
    estados: dict = field(default_factory=dict)
    creditos: float = 0.0
    saltados: int = 0  # candidatos que ya no hizo falta comprobar
    excluidos_al_momento: int = 0  # entraron en la lista de exclusión mientras se verificaba
    exclusiones_nuevas: int = 0  # el proveedor dijo que la persona pidió no ser tratada
    sin_hacer: int = 0  # pendientes que no se llegaron a comprobar
    parada: str | None = None  # por qué se paró antes de terminar
    errores: int = 0


def _vigente(estado: str | None, verificado_en: str | None, ahora_dt: datetime) -> bool:
    if not estado or not verificado_en:
        return False
    dias = DIAS_CACHE_DESCONOCIDO if estado == "desconocido" else DIAS_CACHE
    try:
        fecha = datetime.fromisoformat(verificado_en)
    except ValueError:
        return False
    return fecha >= ahora_dt - timedelta(days=dias)


def preparar(con: sqlite3.Connection, lote_id: int, *, genericos: bool = False, forzar: bool = False,
             limite: int | None = None, ahora_dt: datetime | None = None, alternativa: bool = False) -> Plan:
    ahora_dt = ahora_dt or datetime.now(timezone.utc)
    excluidas = set(empresas_excluidas(con, lote_id))
    filas = con.execute(
        "SELECT m.id, m.email, m.empresa_id, m.persona_id, m.tipo, m.estado_verificacion, m.verificado_en,"
        " e.dominio FROM emails m JOIN lote_empresas le ON le.empresa_id = m.empresa_id"
        " JOIN empresas e ON e.id = m.empresa_id WHERE le.lote_id = ?"
        " ORDER BY m.empresa_id, m.tipo DESC, m.persona_id, m.id", (lote_id,)).fetchall()
    plan = Plan()
    verificadas: set[int] = set()
    for f in filas:  # personas que ya tienen un email verificado (o arriesgado) y vigente
        if f["persona_id"] and f["estado_verificacion"] in RESUELVEN_PERSONA and not forzar \
                and _vigente(f["estado_verificacion"], f["verificado_en"], ahora_dt):
            verificadas.add(f["persona_id"])
    # Plan B: empresas con persona (aunque no tenga ningún email deducido; nunca una que pidió no ser
    # tratada) y ninguna resuelta todavía con un email utilizable.
    con_baja = {f["persona_id"] for f in filas if f["persona_id"] and email_excluido(con, f["email"])}
    con_persona = {f["empresa_id"] for f in con.execute(
        "SELECT p.id, p.empresa_id FROM personas p JOIN lote_empresas le ON le.empresa_id = p.empresa_id"
        " WHERE le.lote_id = ?", (lote_id,)) if f["id"] not in con_baja} if alternativa else set()
    resueltas = {f["empresa_id"] for f in filas if f["persona_id"] in verificadas}
    # ...ni las que ya tienen un genérico comprobado y utilizable: no se paga otro.
    resueltas |= {f["empresa_id"] for f in filas if f["tipo"] == "generico" and not forzar
                  and f["estado_verificacion"] in RESUELVEN_PERSONA
                  and _vigente(f["estado_verificacion"], f["verificado_en"], ahora_dt)}
    sin_correo = correo.dominios_sin_correo(con)
    empresas: list[int] = []
    al_final: list = []
    con_alternativa: set[int] = set()
    for f in filas:
        if f["empresa_id"] in excluidas or email_excluido(con, f["email"]):
            plan.excluidos += 1
            continue
        if f["email"].rpartition("@")[2].lower() in sin_correo:
            plan.sin_correo += 1
            continue
        if f["tipo"] == "generico" and not genericos:
            if (alternativa and f["empresa_id"] in con_persona and f["empresa_id"] not in resueltas
                    and f["empresa_id"] not in con_alternativa):
                if not forzar and _vigente(f["estado_verificacion"], f["verificado_en"], ahora_dt):
                    plan.en_cache += 1  # comprobado hace poco y no utilizable: se prueba el siguiente genérico
                else:
                    al_final.append(f)
                    con_alternativa.add(f["empresa_id"])
                continue
            plan.genericos_omitidos += 1
            continue
        if not forzar and _vigente(f["estado_verificacion"], f["verificado_en"], ahora_dt):
            plan.en_cache += 1
            continue
        if f["persona_id"] in verificadas:
            plan.persona_ya_verificada += 1
            continue
        if f["empresa_id"] not in empresas:
            if limite is not None and len(empresas) >= limite:
                continue
            empresas.append(f["empresa_id"])
        plan.pendientes.append(Pendiente(f["id"], f["email"], f["empresa_id"], f["persona_id"], f["tipo"],
                                         f["dominio"]))
    for f in al_final:  # uno por empresa, después de todos los de persona
        if f["empresa_id"] not in empresas:
            if limite is not None and len(empresas) >= limite:
                continue
            empresas.append(f["empresa_id"])
        plan.pendientes.append(Pendiente(f["id"], f["email"], f["empresa_id"], None, f["tipo"], f["dominio"],
                                         alternativa=True))
        plan.alternativas += 1
    return plan


def _sigue_con_persona(con: sqlite3.Connection, empresa_id: int) -> bool:
    """La empresa tiene un email de persona verificado o arriesgado, o alguno aún sin comprobar."""
    for f in con.execute("SELECT email, estado_verificacion FROM emails WHERE empresa_id = ? AND tipo = 'personal'",
                         (empresa_id,)):
        pendiente_o_buena = f["estado_verificacion"] is None or f["estado_verificacion"] in RESUELVEN_PERSONA
        if pendiente_o_buena and not email_excluido(con, f["email"]):
            return True
    return False


def _quedan(plan: Plan, desde: int, hechas: set[int]) -> int:
    """Pendientes que quedaron sin comprobar (sin contar candidatos de personas ya resueltas)."""
    return sum(1 for q in plan.pendientes[desde:] if q.persona_id is None or q.persona_id not in hechas)


def _guardar(con: sqlite3.Connection, p: Pendiente, r: ResultadoVerificacion, verificador: str,
             lote_id: int) -> None:
    with con:
        con.execute(
            "UPDATE emails SET estado_verificacion = ?, verificador = ?, verificado_en = ?, detalle = ? WHERE id = ?",
            (r.estado, verificador, r.fecha, r.detalle_proveedor[:300], p.email_id))
        if r.creditos_gastados:
            con.execute(
                "INSERT INTO creditos (verificador, email_id, cantidad, lote_id, gastado_en) VALUES (?, ?, ?, ?, ?)",
                (verificador, p.email_id, r.creditos_gastados, lote_id, r.fecha))


def ejecutar_verificacion(con: sqlite3.Connection, lote_id: int, verificador: Verificador, plan: Plan, *,
                          max_creditos: float, avisar: Callable[[str], None] = lambda _m: None
                          ) -> ResumenVerificacion:
    inicio = ahora()
    resumen = ResumenVerificacion()
    estados: Counter = Counter()
    hechas: set[int] = set()  # personas que ya salieron verificadas o arriesgadas en esta ejecución
    tocadas: set[int] = set()
    for i, p in enumerate(plan.pendientes):
        if (p.persona_id is not None and p.persona_id in hechas) or (
                p.alternativa and _sigue_con_persona(con, p.empresa_id)):
            resumen.saltados += 1
            continue
        if resumen.creditos + verificador.creditos_por_email > max_creditos:
            resumen.parada = f"se alcanzó el límite de {max_creditos:g} créditos"
            resumen.sin_hacer = _quedan(plan, i, hechas)
            break
        # La lista puede cambiar mientras se verifica: se mira el email y la empresa.
        if email_excluido(con, p.email) or (p.dominio_empresa and dominio_excluido(con, p.dominio_empresa)):
            resumen.excluidos_al_momento += 1
            continue
        try:
            r = verificador.verificar(p.email)
        except SinCreditos as error:
            resumen.parada = f"sin créditos: {error}"
            resumen.sin_hacer = _quedan(plan, i, hechas)
            break
        except ErrorVerificador as error:
            resumen.parada = str(error)
            resumen.sin_hacer = _quedan(plan, i, hechas)
            resumen.errores += 1
            break
        _guardar(con, p, r, verificador.nombre, lote_id)
        tocadas.add(p.empresa_id)
        resumen.comprobados += 1
        resumen.creditos += r.creditos_gastados
        estados[r.estado] += 1
        if r.excluir and anadir(con, "email", p.email, r.detalle_proveedor[:200], verificador.nombre):
            resumen.exclusiones_nuevas += 1
        if r.estado in RESUELVEN_PERSONA and p.persona_id is not None:
            hechas.add(p.persona_id)
        avisar(f"{p.email}: {r.estado} ({r.detalle_proveedor})")
    resumen.estados = dict(estados)
    actualizar_email_status(con, sorted(tocadas))
    with con:
        con.execute(
            "INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
            " VALUES ('verificar', ?, ?, ?, ?, ?, ?)",
            (lote_id, inicio, ahora(), resumen.comprobados, resumen.errores,
             json.dumps({**asdict(resumen), "verificador": verificador.nombre}, ensure_ascii=False)))
    return resumen


def actualizar_email_status(con: sqlite3.Connection, empresas: list[int]) -> None:
    """Señal EMAIL_STATUS de cada empresa, a partir de sus emails (sin la dirección en la evidencia)."""
    from radar.senales.catalogo import catalogo
    from radar.senales.contexto import Contexto
    from radar.senales.ejecucion import guardar_observacion

    definicion = catalogo()["EMAIL_STATUS"]
    for empresa_id in empresas:
        filas = [dict(f) for f in con.execute(
            "SELECT tipo, estado_verificacion, verificador FROM emails WHERE empresa_id = ?", (empresa_id,))]
        ctx = Contexto(None, None, memo={"verificacion": filas})
        with con:
            guardar_observacion(con, empresa_id, "EMAIL_STATUS", definicion.funcion(ctx), False)
