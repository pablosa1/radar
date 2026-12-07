"""Buscar la web de las empresas que llegaron sin ella (docs/01, paso 1b).

El CSV sale de Google Maps: una fila sin web es un negocio sin web en su ficha de Maps. Eso se guarda
como señal (SIN_WEB_MAPS) y, además, se intenta encontrar su web a partir del nombre:

1. Automático (`radar buscar-web`): con el nombre se forman unos pocos dominios probables
   ("Clínica Dental Sonrisa S.L." → clinicadentalsonrisa.es, clinicadentalsonrisa.com...). De cada uno
   se mira si existe (DNS), se lee robots.txt y, si lo permite, la portada, con el cliente de siempre
   (RadarBot, 1 petición por segundo). Solo se da por buena si la web es de ese negocio:
   - confianza alta: su teléfono (el del CSV) aparece en la portada → se asigna sola;
   - confianza media: aparecen su nombre y su municipio → queda "por confirmar" en el panel.
2. Manual (panel → Buscar webs): una persona abre la búsqueda ya preparada en su navegador y pega la
   web. Radar no busca en Google ni en ningún buscador (docs/05).

Al asignar una web, la empresa vuelve a estar pendiente de perfil: después, `radar perfil` y el resto.
"""

import asyncio
import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from typing import Callable
from urllib.parse import quote_plus

from radar.db import ahora
from radar.descarga.cliente import Aplazado, ClienteDescarga, ErrorDescarga, es_desafio_antibots
from radar.descarga.robots import Robots, interpretar
from radar.dominios import normalizar_dominio, plataforma_de
from radar.errores import ErrorRadar
from radar.exclusion import dominio_excluido, empresas_excluidas
from radar.nombres import sin_tildes
from radar.perfil import _parece_html, detectar_aparcada, dominio_de_parking

EXTENSIONES = ("es", "com")
MAX_CANDIDATOS = 6
EMPRESAS_EN_PARALELO = 4
_FORMA_JURIDICA = re.compile(
    r"[,\s]+(s\.?\s?l\.?\s?u?\.?|s\.?\s?a\.?\s?u?\.?|s\.?\s?l\.?\s?l\.?|s\.?\s?coop\.?( and\.?| v\.?)?|c\.?\s?b\.?"
    r"|sociedad limitada( unipersonal)?|sociedad anonima)\s*$")
_VACIAS = {"de", "del", "la", "las", "el", "los", "y", "e", "en", "a"}
_ETIQUETAS = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>|<[^>]+>", re.IGNORECASE | re.DOTALL)


def _palabras(nombre: str) -> list[str]:
    texto = sin_tildes(nombre).lower().replace("&", " y ").replace("'", "")
    texto = _FORMA_JURIDICA.sub("", texto.strip())
    return re.findall(r"[a-z0-9ñ]+", texto.replace("ñ", "n"))


def candidatos(nombre: str | None) -> list[str]:
    """Dominios probables para un nombre, del más al menos probable (como mucho MAX_CANDIDATOS)."""
    palabras = _palabras(nombre or "")
    utiles = [p for p in palabras if p not in _VACIAS]
    if not utiles:
        return []
    bases = []
    for base in ("".join(palabras), "".join(utiles), "-".join(utiles)):
        if 3 <= len(base) <= 63 and base not in bases and not base.startswith("-"):
            bases.append(base)
    return [f"{b}.{ext}" for b in bases for ext in EXTENSIONES][:MAX_CANDIDATOS]


def busqueda_manual(nombre: str, municipio: str | None = None) -> str:
    """Búsqueda ya preparada que abre una persona en su navegador (Radar no busca: docs/05)."""
    consulta = f'"{(nombre or "").replace(chr(34), "").strip()}"'
    if municipio and municipio.strip():
        consulta += f" {municipio.strip()}"
    return "https://www.google.com/search?q=" + quote_plus(consulta + " web")


def _texto(html: str) -> str:
    return " ".join(sin_tildes(_ETIQUETAS.sub(" ", html)).lower().split())


def _digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


def coincide(html: str, nombre: str | None, municipio: str | None, telefono: str | None) -> tuple[str, str] | None:
    """(confianza, por qué) si la portada es de ese negocio; None si no hay pruebas suficientes."""
    tel = _digitos(telefono or "")[-9:]
    # Sus 9 cifras seguidas, separadas solo por espacios, puntos, guiones o paréntesis, y no dentro de otro número.
    patron = r"(?<!\d)" + r"[\s.\-()]{0,3}".join(tel) + r"(?!\d)"
    if len(tel) == 9 and re.search(patron, html.replace("&nbsp;", " ")):
        return "alta", f"su teléfono ({tel}) aparece en la portada"
    texto = _texto(html)
    utiles = [p for p in _palabras(nombre or "") if p not in _VACIAS and len(p) >= 3]
    lugar = sin_tildes(municipio or "").lower().strip()
    if utiles and all(re.search(rf"\b{re.escape(p)}\b", texto) for p in utiles) and lugar and lugar in texto:
        return "media", f"aparecen su nombre y {municipio.strip()} en la portada"
    return None


@dataclass
class Prueba:
    dominio: str
    resultado: str  # encontrada, por_confirmar, no_coincide, no_existe, sin_respuesta, robots, aparcada
    confianza: str | None = None
    detalle: str | None = None


@dataclass
class EmpresaSinWeb:
    id: int
    nombre: str | None
    municipio: str | None
    telefono: str | None


async def _probar(cliente: ClienteDescarga, dominio: str, e: EmpresaSinWeb) -> Prueba:
    if not await cliente.existe_dominio(dominio):
        return Prueba(dominio, "no_existe", detalle="el dominio no existe (DNS)")
    minimo = cliente.intervalo(None)
    esquema = "https"
    try:
        try:
            r_robots = await cliente.obtener(f"https://{dominio}/robots.txt", sitio=dominio, intervalo=minimo)
        except ErrorDescarga as error:
            if error.tipo not in ("conexion", "tiempo"):
                raise
            esquema = "http"
            r_robots = await cliente.obtener(f"http://{dominio}/robots.txt", sitio=dominio, intervalo=minimo)
        if es_desafio_antibots(r_robots):
            return Prueba(dominio, "sin_respuesta", detalle="desafío antibots")
        if r_robots.redirige_a or (r_robots.estado_http == 200 and _parece_html(r_robots)):
            robots = Robots(url=r_robots.url)  # como en el perfil: sin reglas
        else:
            robots = interpretar(r_robots.estado_http, r_robots.texto, r_robots.url)
        portada_url = f"{esquema}://{dominio}/"
        if robots.bloquea_todo or not robots.permite(portada_url):
            return Prueba(dominio, "robots", detalle="robots.txt no deja leer la portada")
        portada = await cliente.obtener_siguiendo(portada_url, sitio=dominio,
                                                  intervalo=cliente.intervalo(robots.crawl_delay()),
                                                  permitido=robots.permite)
    except (ErrorDescarga, Aplazado) as error:
        return Prueba(dominio, "sin_respuesta", detalle=str(error)[:200])
    if portada.redirige_a:
        if parking := dominio_de_parking(portada.redirige_a):
            return Prueba(dominio, "aparcada", detalle=f"redirige a {parking}")
        return Prueba(dominio, "no_coincide", detalle=f"redirige a {portada.redirige_a}"[:200])
    if not 200 <= portada.estado_http < 300:
        return Prueba(dominio, "sin_respuesta", detalle=f"la portada responde HTTP {portada.estado_http}")
    html = portada.texto
    if huella := detectar_aparcada(html):
        return Prueba(dominio, "aparcada", detalle=huella)
    encaje = coincide(html, e.nombre, e.municipio, e.telefono)
    if encaje is None:
        return Prueba(dominio, "no_coincide", detalle="la portada no tiene su teléfono ni su nombre y municipio")
    confianza, motivo = encaje
    return Prueba(dominio, "encontrada" if confianza == "alta" else "por_confirmar", confianza, motivo)


async def buscar(cliente: ClienteDescarga, e: EmpresaSinWeb, ocupado: Callable[[str], str | None]) -> list[Prueba]:
    """Prueba los candidatos en orden y para en el primero con confianza alta.

    `ocupado(dominio)` dice por qué no se puede usar un dominio (excluido, de otra empresa...) o None.
    """
    pruebas = []
    for dominio in candidatos(e.nombre):
        if motivo := ocupado(dominio):
            pruebas.append(Prueba(dominio, "rechazada", detalle=motivo))
            continue
        prueba = await _probar(cliente, dominio, e)
        pruebas.append(prueba)
        if prueba.resultado == "encontrada":
            break
    return pruebas


# --- base de datos ---------------------------------------------------------------------------------

def motivo_no_valido(con: sqlite3.Connection, dominio: str, empresa_id: int) -> str | None:
    """Por qué no se puede asignar este dominio a la empresa, o None si se puede."""
    if plataforma := plataforma_de(dominio):
        return f"es una red social o un directorio ({plataforma}), no su web"
    if dominio_excluido(con, dominio):
        return "está en la lista de exclusiones"
    otra = con.execute("SELECT id, COALESCE(nombre, dominio) AS n FROM empresas WHERE dominio = ? AND id != ?",
                       (dominio, empresa_id)).fetchone()
    if otra:
        return f"ya es la web de otra empresa ({otra['n']})"
    return None


def asignar_web(con: sqlite3.Connection, empresa_id: int, valor: str, metodo: str, detalle: str | None = None) -> str:
    """Pone la web a una empresa que no la tenía; queda pendiente de perfil. Devuelve el dominio."""
    dominio = normalizar_dominio(valor)
    if dominio is None:
        raise ErrorRadar(f"No es una web válida: {valor}")
    fila = con.execute("SELECT dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if fila is None:
        raise ErrorRadar("No existe esa empresa")
    if fila["dominio"] is not None:
        raise ErrorRadar(f"La empresa ya tiene web: {fila['dominio']}")
    if motivo := motivo_no_valido(con, dominio, empresa_id):
        raise ErrorRadar(f"No se puede usar {dominio}: {motivo}.")
    with con:
        con.execute("UPDATE empresas SET dominio = ?, web_encontrada = ?, estado_perfil = NULL, perfil_detalle = NULL,"
                    " perfil_en = NULL WHERE id = ?", (dominio, metodo, empresa_id))
        con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en)"
                    " VALUES (?, ?, 'encontrada', ?, ?, ?, ?)",
                    (empresa_id, dominio, "alta" if metodo == "manual" else None,
                     detalle or ("pegada a mano en el panel" if metodo == "manual" else None), metodo, ahora()))
    return dominio


def sin_web(con: sqlite3.Connection, lote_id: int, *, forzar: bool = False) -> list[EmpresaSinWeb]:
    """Empresas del lote sin web, con nombre y no excluidas. Sin `forzar`, solo las que no se buscaron."""
    excluidas = set(empresas_excluidas(con, lote_id))
    filas = con.execute(
        "SELECT e.id, e.nombre, e.municipio, e.telefono,"
        " EXISTS (SELECT 1 FROM webs_buscadas w WHERE w.empresa_id = e.id AND w.metodo = 'nombre') AS buscada"
        " FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NULL AND e.nombre IS NOT NULL AND TRIM(e.nombre) != ''"
        " ORDER BY e.id", (lote_id,)).fetchall()
    return [EmpresaSinWeb(f["id"], f["nombre"], f["municipio"], f["telefono"]) for f in filas
            if f["id"] not in excluidas and (forzar or not f["buscada"])]


@dataclass
class ResumenBusqueda:
    procesadas: int = 0
    encontradas: int = 0
    por_confirmar: int = 0
    sin_resultado: int = 0
    dominios_probados: int = 0
    peticiones: int = 0
    errores: int = 0
    por_empresa: dict[int, str] = field(default_factory=dict)


def ejecutar_busqueda(con: sqlite3.Connection, lote_id: int, empresas: list[EmpresaSinWeb], cliente: ClienteDescarga,
                      avisar: Callable[[EmpresaSinWeb, list[Prueba]], None] = lambda *_: None) -> ResumenBusqueda:
    inicio = ahora()
    resumen = asyncio.run(_ejecutar(con, empresas, cliente, avisar))
    with con:
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES ('buscar_web', ?, ?, ?, ?, ?, ?)",
                    (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
                     json.dumps({k: v for k, v in asdict(resumen).items() if k != "por_empresa"},
                                ensure_ascii=False)))
    return resumen


async def _ejecutar(con, empresas, cliente, avisar) -> ResumenBusqueda:
    resumen = ResumenBusqueda()
    semaforo = asyncio.Semaphore(EMPRESAS_EN_PARALELO)
    async with cliente:
        async def una(e: EmpresaSinWeb) -> None:
            try:
                async with semaforo:
                    pruebas = await buscar(cliente, e, lambda d: motivo_no_valido(con, d, e.id))
                _guardar(con, e, pruebas)
            except Exception as error:  # una web rara no debe parar el lote
                resumen.errores += 1
                pruebas = [Prueba("-", "sin_respuesta", detalle=f"error interno: {type(error).__name__}: {error}")]
            resumen.procesadas += 1
            resumen.dominios_probados += sum(p.dominio != "-" for p in pruebas)
            if any(p.resultado == "encontrada" for p in pruebas):
                resumen.encontradas += 1
            elif any(p.resultado == "por_confirmar" for p in pruebas):
                resumen.por_confirmar += 1
            else:
                resumen.sin_resultado += 1
            avisar(e, pruebas)

        await asyncio.gather(*(una(e) for e in empresas))
        resumen.peticiones = cliente.peticiones
    return resumen


def _guardar(con: sqlite3.Connection, e: EmpresaSinWeb, pruebas: list[Prueba]) -> None:
    """Guarda cada empresa en cuanto termina; la web con confianza alta se asigna sola."""
    with con:
        for p in pruebas:
            if p.resultado == "encontrada":
                continue  # la guarda asignar_web
            con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, confianza, detalle, metodo,"
                        " buscada_en) VALUES (?, ?, ?, ?, ?, 'nombre', ?)",
                        (e.id, p.dominio, p.resultado, p.confianza, p.detalle, ahora()))
        if not pruebas:
            con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, detalle, metodo, buscada_en)"
                        " VALUES (?, '-', 'no_coincide', 'el nombre no da ningún dominio probable', 'nombre', ?)",
                        (e.id, ahora()))
    for p in pruebas:
        if p.resultado == "encontrada":
            try:
                asignar_web(con, e.id, p.dominio, "nombre", p.detalle)
            except ErrorRadar as error:  # p. ej. otra empresa de la misma tanda se quedó antes ese dominio
                p.resultado, p.detalle = "rechazada", str(error)[:200]
                with con:
                    con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, detalle, metodo,"
                                " buscada_en) VALUES (?, ?, 'rechazada', ?, 'nombre', ?)",
                                (e.id, p.dominio, p.detalle, ahora()))


# --- cola del panel --------------------------------------------------------------------------------

@dataclass
class PorBuscar:
    empresa_id: int
    nombre: str | None
    municipio: str | None
    telefono: str | None
    motivo: str | None  # por qué no traía web
    dominio: str | None  # la web, si ya se encontró
    web_encontrada: str | None
    propuestas: list[dict]  # por_confirmar: [{dominio, detalle}]
    buscada: bool
    busqueda: str


def cola(con: sqlite3.Connection, lote_id: int) -> list[PorBuscar]:
    """Empresas del lote que llegaron sin web: primero las que tienen propuesta, luego sin buscar y sin encontrar."""
    excluidas = set(empresas_excluidas(con, lote_id))
    filas = con.execute(
        "SELECT e.id, e.nombre, e.municipio, e.telefono, e.sin_web_origen, e.dominio, e.web_encontrada"
        " FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND (e.sin_web_origen IS NOT NULL OR (e.dominio IS NULL AND e.estado_perfil = 'sin_web'))"
        " ORDER BY e.id", (lote_id,)).fetchall()
    salida = []
    for f in filas:
        if f["id"] in excluidas:
            continue
        pruebas = con.execute("SELECT dominio, resultado, detalle, metodo FROM webs_buscadas WHERE empresa_id = ?"
                              " ORDER BY id", (f["id"],)).fetchall()
        propuestas = [] if f["dominio"] else [
            {"dominio": p["dominio"], "detalle": p["detalle"]} for p in pruebas if p["resultado"] == "por_confirmar"]
        salida.append(PorBuscar(f["id"], f["nombre"], f["municipio"], f["telefono"], f["sin_web_origen"], f["dominio"],
                                f["web_encontrada"], propuestas, any(p["metodo"] == "nombre" for p in pruebas),
                                busqueda_manual(f["nombre"] or "", f["municipio"])))
    orden = lambda x: (x.dominio is not None, not x.propuestas, x.buscada)  # noqa: E731
    return sorted(salida, key=orden)
