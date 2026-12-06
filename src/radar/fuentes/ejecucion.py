"""Plan y ejecución de `radar borme` (índice propio o LibreBOR) y `radar hunter` (docs/03, apartado 1b).

Plan: empresas del lote con perfil ok, ya pasadas por `radar decisores`, sin persona (o, con
`--todas`, sin ningún email de persona verificado), que la ficha no descarta por otra razón
(sector, zona, tamaño, competidor...) y que no se consultaron antes en ese servicio (`--forzar`
para repetir). Para el BORME hace falta además el CIF o la razón social de una sociedad mercantil
(señal RAZON_SOCIAL, del aviso legal, o el nombre del CSV si es el de una sociedad); con el índice
propio, la razón social (el BORME no publica el CIF) y que la provincia de la empresa esté indexada.

Ejecución: como mucho 1 crédito por empresa; se para antes de pasar de `max_creditos`. Cada
resultado se guarda en cuanto llega (consultas, créditos y candidatos), y al final se rehacen las
personas y los emails de las empresas consultadas con `decisores.reprocesar`, sin descargar nada.
"""

import asyncio
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from radar.config import DIAS_CACHE
from radar.db import ahora
from radar.decisores import prioridad_de, reprocesar
from radar.descarga.cache import Cache
from radar.descarga.cliente import Aplazado, ClienteDescarga, ErrorDescarga
from radar.exclusion import dominio_excluido, email_excluido
from radar.fuentes.boe import MAX_ERRORES_SEGUIDOS, ErrorBoe, LectorBorme, provincias_indexadas
from radar.fuentes.borme import candidatos_borme, elegir_empresa, es_mercantil
from radar.fuentes.cliente import ErrorFuente, SinCreditos, TiempoAgotado
from radar.fuentes.hunter import HunterDominio, ResultadoDominio
from radar.fuentes.librebor import LibreBOR
from radar.nombres import nombre_de_partes
from radar.puntuacion import cargar_empresas, provincia_empresa, puntuar_empresa, utilizables
from radar.zonas import codigo_provincia

SERVICIOS = {"librebor": "borme", "boe": "borme", "hunter": "hunter"}  # servicio → fuente de sus personas
NOMBRE_CREDITOS = {"librebor": "librebor", "hunter": "hunter-dominio"}  # en la tabla creditos (y el panel)
MAX_PERSONAS_HUNTER = 2
_CIF = re.compile(r"\bCIF ([A-Z]\d{7}[0-9A-J])\b")
LETRAS_MERCANTILES = "ABCD"  # SA, SL, colectiva y comanditaria: las que inscribe el Registro Mercantil
# Fuentes de Hunter que no se guardan como origen: redes y sitios que Radar no usa (docs/05).
_SITIOS_PROHIBIDOS = {"linkedin", "facebook", "instagram", "tiktok", "twitter", "google"}  # en cualquier dominio
_SITIOS_PROHIBIDOS_EXACTOS = ("x.com",)


@dataclass
class Objetivo:
    empresa_id: int
    dominio: str
    tipo: str  # nif, razon_social o dominio
    consulta: str
    provincia: str | None = None


@dataclass
class PlanFuente:
    servicio: str
    objetivos: list[Objetivo] = field(default_factory=list)
    con_persona: int = 0  # ya tienen persona (sin --todas) o un email de persona verificado
    descartadas: int = 0  # la ficha las descarta por otra razón: no merece la pena pagar
    ya_consultadas: int = 0
    sin_decisores: int = 0  # falta radar decisores
    sin_datos: int = 0  # BORME: sin CIF ni razón social de una sociedad mercantil
    excluidas: int = 0
    sin_perfil_ok: int = 0
    sin_contenido: int = 0  # la portada ya no está en la caché: lo que se pagara no se podría usar
    sin_indice: int = 0  # índice propio: la provincia de la empresa no está indexada (se busca igual si hay índice)
    provincias_sin_indice: set = field(default_factory=set)

    def estimacion(self) -> float:
        """Créditos como mucho: uno por empresa (una consulta sin resultado no cobra)."""
        return float(len(self.objetivos))

    def por_tipo(self) -> dict[str, int]:
        cuenta: dict[str, int] = {}
        for o in self.objetivos:
            cuenta[o.tipo] = cuenta.get(o.tipo, 0) + 1
        return cuenta


@dataclass
class ResumenFuente:
    consultadas: int = 0
    con_personas: int = 0  # empresas en las que se encontró a alguien
    personas: int = 0  # candidatas guardadas
    creditos: float = 0.0
    sin_resultado: int = 0
    excluidas_al_momento: int = 0
    errores: int = 0
    sin_hacer: int = 0
    parada: str | None = None
    elegidas: int = 0  # personas de otras fuentes que quedaron como decisoras tras rehacer
    emails_nuevos: int = 0  # emails de persona tras rehacer (publicados por Hunter o deducidos)


def _razon_y_cif(valor) -> tuple[str | None, str | None]:
    """De la señal RAZON_SOCIAL ("Bar Ejemplo, S.L. · CIF B12345678")."""
    if not isinstance(valor, str) or not valor.strip():
        return None, None
    m = _CIF.search(valor)
    razon = valor.split(" · CIF ")[0].strip() if not valor.startswith("CIF ") else None
    return razon or None, m.group(1) if m else None


def _portada_en_cache(con: sqlite3.Connection, empresa_id: int) -> bool:
    """La última portada sigue en la caché. Sin ella, `decisores.reprocesar` no puede rehacer a quién
    escribir con lo que traiga la consulta (la caché se vacía a los DIAS_CACHE días)."""
    fila = con.execute("SELECT ruta_cache, descargada_en FROM paginas WHERE empresa_id = ? AND tipo = 'portada'"
                       " ORDER BY id DESC LIMIT 1", (empresa_id,)).fetchone()
    limite = (datetime.now(timezone.utc) - timedelta(days=DIAS_CACHE)).isoformat(timespec="seconds")
    return fila is not None and fila["ruta_cache"] is not None and (fila["descargada_en"] or "") >= limite


def _ya_consultada(con: sqlite3.Connection, empresa_id: int, servicio: str) -> bool:
    # En el índice propio, "no encontrada" no cuenta: no cuesta nada y el índice va creciendo.
    hechas = "'con_personas', 'sin_personas'" + ("" if servicio == "boe" else ", 'no_encontrada'")
    return con.execute(f"SELECT 1 FROM consultas WHERE empresa_id = ? AND servicio = ? AND resultado IN ({hechas})",
                       (empresa_id, servicio)).fetchone() is not None


def preparar(con: sqlite3.Connection, lote_id: int, ficha: dict, servicio: str, *, todas: bool = False,
             forzar: bool = False, limite: int | None = None) -> PlanFuente:
    plan = PlanFuente(servicio)
    indexadas = provincias_indexadas(con) if servicio == "boe" else set()
    for e in cargar_empresas(con, lote_id):
        f = e.fila
        if not f["dominio"]:
            continue
        if e.excluida:
            plan.excluidas += 1
            continue
        if f["estado_perfil"] != "ok":
            plan.sin_perfil_ok += 1
            continue
        if "CONTACT_FOUND" not in e.senales:
            plan.sin_decisores += 1
            continue
        if e.personas and (not todas or utilizables(e, ficha)[0]):
            plan.con_persona += 1
            continue
        r = puntuar_empresa(e, ficha)
        if r.grupo == "descartada" and not r.motivo.startswith("sin email utilizable"):
            plan.descartadas += 1
            continue
        if not forzar and _ya_consultada(con, e.id, servicio):
            plan.ya_consultadas += 1
            continue
        if not _portada_en_cache(con, e.id):
            plan.sin_contenido += 1
            continue
        if servicio == "hunter":
            objetivo = Objetivo(e.id, f["dominio"], "dominio", f["dominio"])
        else:
            senal = e.senales.get("RAZON_SOCIAL")
            razon, cif = _razon_y_cif(senal.valor if senal else None)
            if not (razon and es_mercantil(razon)):  # la del aviso legal; si no, el nombre del CSV
                razon = f.get("nombre") if f.get("nombre") and es_mercantil(f["nombre"]) else None
            provincia = provincia_empresa(e)
            if servicio == "librebor" and cif and cif[0] in LETRAS_MERCANTILES:
                objetivo = Objetivo(e.id, f["dominio"], "nif", cif)
            elif razon:
                objetivo = Objetivo(e.id, f["dominio"], "razon_social", razon, provincia)
            else:
                plan.sin_datos += 1
                continue
            if servicio == "boe" and (not indexadas or (provincia and provincia not in indexadas)):
                plan.sin_indice += 1
                plan.provincias_sin_indice.add(provincia or "provincia desconocida")
                if not indexadas:
                    continue  # sin índice no hay dónde buscar; con él, se busca igual (domicilio social en otra)
        plan.objetivos.append(objetivo)
        if limite is not None and len(plan.objetivos) >= limite:
            break
    return plan


# --- Consultas ----------------------------------------------------------------------------------

def _consultar_borme(cliente: LibreBOR, obj: Objetivo) -> tuple[str, str | None, list[dict], float]:
    """(resultado, detalle, candidatos, créditos)."""
    if obj.tipo == "nif":
        empresa, creditos = cliente.empresa_por_nif(obj.consulta)
        motivo = None
    else:
        resultados, creditos = cliente.buscar(obj.consulta, codigo_provincia(obj.provincia))
        if creditos:  # 100 resultados o más: nombre poco concreto; no se gasta otra consulta en la ficha
            return "no_encontrada", "la razón social da demasiados resultados", [], creditos
        slug, motivo = elegir_empresa(resultados, obj.consulta, obj.provincia)
        if slug is None:
            return "no_encontrada", motivo, [], creditos
        empresa, mas = cliente.empresa_por_slug(slug)
        creditos += mas
    if empresa is None:
        return "no_encontrada", motivo or "el BORME no tiene esa sociedad", [], creditos
    if empresa.estado not in (None, "active"):
        return "sin_personas", f"sociedad en estado «{empresa.estado}» en el BORME", [], creditos
    candidatos = candidatos_borme(empresa)
    detalle = motivo if obj.tipo == "razon_social" else None
    return ("con_personas" if candidatos else "sin_personas"), detalle, candidatos, creditos


def _de_dominio(host: str, dominio: str) -> bool:
    return host == dominio or host.endswith("." + dominio)


def _prohibido(host: str) -> bool:
    return (bool(_SITIOS_PROHIBIDOS & set(host.split(".")[:-1]))
            or any(_de_dominio(host, d) for d in _SITIOS_PROHIBIDOS_EXACTOS))


def _url_fuente(email: dict, dominio: str) -> str | None:
    """Una página donde Hunter vio el email: mejor la de la propia empresa; nunca una red social."""
    uris = [str(s.get("uri") or "") for s in email.get("sources") or [] if isinstance(s, dict)]
    uris = [u for u in uris if u.startswith(("http://", "https://")) and urlsplit(u).hostname
            and not _prohibido(urlsplit(u).hostname)]
    propias = [u for u in uris if _de_dominio(urlsplit(u).hostname, dominio)]
    return (propias or uris or [None])[0]


def candidatos_hunter(resultado: ResultadoDominio, dominio: str, ficha: dict | None,
                      excluido: Callable[[str], bool]) -> list[dict]:
    """Personas que deciden (por su cargo, o porque Hunter las marca como directivas), con su email
    si Hunter lo vio publicado (no si lo dedujo él). Las demás no se guardan (minimización)."""
    salida = []
    for e in resultado.emails:
        email = str(e["value"]).strip().lower()
        if excluido(email) or not (email.endswith("@" + dominio) or email.endswith("." + dominio)):
            continue
        nombre = nombre_de_partes(e.get("first_name"), e.get("last_name"))
        if nombre is None:
            continue
        cargo = " ".join(str(e.get("position") or "").split())[:80] or None
        prioridad = prioridad_de(cargo, ficha)
        directivo = e.get("decision_maker") is True or e.get("seniority") == "executive"
        if prioridad == 99 and not directivo:
            continue
        inferido = e.get("provenance") == "inferred"
        fuentes = len(e.get("sources") or [])
        detalle = (f"Hunter, confianza {e.get('confidence', '?')}%"
                   + (", email deducido por Hunter (no se usa)" if inferido else f", visto en {fuentes} página(s)")
                   + (", directivo según Hunter" if directivo and prioridad == 99 else ""))
        salida.append({"nombre": nombre, "cargo": cargo or ("directivo según Hunter" if directivo else None),
                       "email": None if inferido else email, "detalle": detalle,
                       "url": _url_fuente(e, dominio), "orden": (prioridad, -(e.get("confidence") or 0))})
    salida.sort(key=lambda c: c["orden"])
    return salida[:MAX_PERSONAS_HUNTER]


def _consultar_hunter(cliente: HunterDominio, obj: Objetivo, ficha: dict | None,
                      excluido: Callable[[str], bool]) -> tuple[str, str | None, list[dict], float]:
    resultado = cliente.buscar(obj.consulta)
    candidatos = candidatos_hunter(resultado, obj.dominio, ficha, excluido)
    if candidatos:
        estado = "con_personas"
    else:
        estado = "sin_personas" if resultado.emails else "no_encontrada"
    return estado, resultado.formato, candidatos, resultado.creditos


# --- Ejecución ----------------------------------------------------------------------------------

def _guardar(con: sqlite3.Connection, lote_id: int, servicio: str, obj: Objetivo, estado: str,
             detalle: str | None, candidatos: list[dict], creditos: float) -> None:
    fuente = SERVICIOS[servicio]
    momento = ahora()
    with con:
        con.execute("INSERT INTO consultas (empresa_id, servicio, consulta, resultado, detalle, lote_id, consultada_en)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)", (obj.empresa_id, servicio, obj.consulta, estado, detalle, lote_id,
                                                     momento))
        if creditos:
            con.execute("INSERT INTO creditos (verificador, email_id, cantidad, lote_id, gastado_en)"
                        " VALUES (?, NULL, ?, ?, ?)", (NOMBRE_CREDITOS[servicio], creditos, lote_id, momento))
        if estado == "error":
            return
        # Una consulta que salió bien sustituye lo que esa fuente dijo antes de la empresa.
        con.execute("DELETE FROM candidatos WHERE empresa_id = ? AND fuente = ?", (obj.empresa_id, fuente))
        for c in candidatos:
            n = c["nombre"]
            con.execute("INSERT INTO candidatos (empresa_id, fuente, nombre_completo, nombre, apellido1, apellido2,"
                        " cargo, email, detalle, url_origen, obtenido_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (obj.empresa_id, fuente, n.completo, n.nombre, n.apellido1, n.apellido2, c.get("cargo"),
                         c.get("email"), c.get("detalle"), c.get("url"), momento))


def _anotar(resumen: ResumenFuente, servicio: str, obj: Objetivo, estado: str, detalle: str | None,
            candidatos: list[dict], creditos: float, tocadas: list[int], avisar: Callable[[str], None]) -> None:
    resumen.consultadas += 1
    resumen.creditos += creditos
    resumen.personas += len(candidatos)
    resumen.con_personas += bool(candidatos)
    resumen.sin_resultado += estado in ("no_encontrada", "sin_personas")
    if estado != "error":
        tocadas.append(obj.empresa_id)
    quienes = ", ".join(f"{c['nombre'].completo} ({c['cargo'] or 'sin cargo'})" for c in candidatos)
    nota = (f"formato de email {detalle}" if servicio == "hunter" else detalle) if detalle else None
    avisar(f"{obj.dominio}: {quienes or estado.replace('_', ' ')}" + (f" · {nota}" if nota else ""))


def _cerrar(con: sqlite3.Connection, lote_id: int, servicio: str, resumen: ResumenFuente, tocadas: list[int],
            inicio: str, cache_paginas: Cache) -> None:
    """Rehace personas y emails de las empresas consultadas (sin descargar nada) y anota la ejecución."""
    if tocadas:
        antes = _emails_de_persona(con, tocadas)
        r = reprocesar(con, lote_id, tocadas, cache_paginas)
        resumen.elegidas = r.de_otras_fuentes
        resumen.emails_nuevos = len(_emails_de_persona(con, tocadas) - antes)
    with con:
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (SERVICIOS[servicio], lote_id, inicio, ahora(), resumen.consultadas, resumen.errores,
                     json.dumps({**asdict(resumen), "servicio": servicio}, ensure_ascii=False)))


def ejecutar(con: sqlite3.Connection, lote_id: int, plan: PlanFuente, cliente: LibreBOR | HunterDominio,
             cache_paginas: Cache, *, max_creditos: float, ficha: dict | None = None,
             avisar: Callable[[str], None] = lambda _m: None) -> ResumenFuente:
    servicio = plan.servicio
    inicio = ahora()
    resumen = ResumenFuente()
    tocadas: list[int] = []
    try:
        for i, obj in enumerate(plan.objetivos):
            if resumen.creditos + 1 > max_creditos:
                resumen.parada = f"se alcanzó el límite de {max_creditos:g} créditos"
                resumen.sin_hacer = len(plan.objetivos) - i
                break
            if dominio_excluido(con, obj.dominio):  # la lista puede cambiar mientras se consulta
                resumen.excluidas_al_momento += 1
                continue
            try:
                if servicio == "hunter":
                    estado, detalle, candidatos, creditos = _consultar_hunter(
                        cliente, obj, ficha, lambda e: email_excluido(con, e))
                else:
                    estado, detalle, candidatos, creditos = _consultar_borme(cliente, obj)
            except TiempoAgotado as error:  # pudo cobrarse: se anota el crédito y se reintentará otro día
                estado, detalle, candidatos, creditos = "error", str(error), [], 1.0
                resumen.errores += 1
            except ErrorFuente as error:
                resumen.parada = f"sin créditos: {error}" if isinstance(error, SinCreditos) else str(error)
                resumen.errores += not isinstance(error, SinCreditos)
                resumen.sin_hacer = len(plan.objetivos) - i
                break
            _guardar(con, lote_id, servicio, obj, estado, detalle, candidatos, creditos)
            _anotar(resumen, servicio, obj, estado, detalle, candidatos, creditos, tocadas, avisar)
    except BaseException as error:  # Ctrl+C o un fallo inesperado: lo ya pagado se aplica igualmente
        resumen.parada = f"interrumpida ({type(error).__name__})"
        resumen.errores += 1
        raise
    finally:
        _cerrar(con, lote_id, servicio, resumen, tocadas, inicio, cache_paginas)
    return resumen


async def _ejecutar_boe(con: sqlite3.Connection, lote_id: int, plan: PlanFuente, cliente: ClienteDescarga,
                        cache_paginas: Cache, avisar: Callable[[str], None]) -> ResumenFuente:
    inicio = ahora()
    resumen = ResumenFuente()
    tocadas: list[int] = []
    seguidos = 0
    try:
        async with cliente:
            lector = LectorBorme(cliente)
            await lector.abrir()
            for i, obj in enumerate(plan.objetivos):
                if dominio_excluido(con, obj.dominio):
                    resumen.excluidas_al_momento += 1
                    continue
                try:
                    estado, detalle, candidatos = await lector.personas(con, obj.consulta, obj.provincia)
                    seguidos = 0
                except Aplazado as error:
                    resumen.parada = f"el BOE pidió esperar ({error}); repítelo más tarde"
                    resumen.sin_hacer = len(plan.objetivos) - i
                    break
                except (ErrorDescarga, ErrorBoe) as error:
                    estado, detalle, candidatos = "error", str(error), []
                    resumen.errores += 1
                    seguidos += 1
                _guardar(con, lote_id, "boe", obj, estado, detalle, candidatos, 0)
                _anotar(resumen, "boe", obj, estado, detalle, candidatos, 0, tocadas, avisar)
                if seguidos >= MAX_ERRORES_SEGUIDOS:
                    resumen.parada = f"{seguidos} errores seguidos al leer el BOE (el último: {detalle})"
                    resumen.sin_hacer = len(plan.objetivos) - i - 1
                    break
    except ErrorBoe as error:  # robots.txt del BOE: no se ha consultado nada
        resumen.parada = str(error)
        resumen.sin_hacer = len(plan.objetivos)
    except BaseException as error:
        resumen.parada = f"interrumpida ({type(error).__name__})"
        resumen.errores += 1
        raise
    finally:
        _cerrar(con, lote_id, "boe", resumen, tocadas, inicio, cache_paginas)
    return resumen


def ejecutar_boe(con: sqlite3.Connection, lote_id: int, plan: PlanFuente, cliente: ClienteDescarga,
                 cache_paginas: Cache, *, avisar: Callable[[str], None] = lambda _m: None) -> ResumenFuente:
    """`radar borme` con el índice propio: gratis, sin tope de créditos; lee del BOE solo los anuncios con
    cargos de las sociedades encontradas en el índice."""
    return asyncio.run(_ejecutar_boe(con, lote_id, plan, cliente, cache_paginas, avisar))


def _emails_de_persona(con: sqlite3.Connection, empresas: list[int]) -> set[str]:
    marcas = ",".join("?" * len(empresas))
    return {f[0] for f in con.execute(
        f"SELECT email FROM emails WHERE tipo = 'personal' AND empresa_id IN ({marcas})", empresas)}
