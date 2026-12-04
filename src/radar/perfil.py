"""Perfil de cada empresa (docs/01_especificacion.md, paso 3).

Por empresa: robots.txt, portada y sitemap, más el contenedor público de Google
Tag Manager si la portada lo carga. robots.txt se lee siempre lo primero.

Estados: ok, sin_web (ya en la importación), caida, no_encontrada,
bloqueada_robots, aparcada, redirige_fuera.
"""

import asyncio
import gzip
import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cache
from importlib import resources
from typing import Callable
from urllib.parse import urlsplit

import yaml
from bs4 import BeautifulSoup

from radar.config import DIAS_CACHE
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.descarga.cliente import Aplazado, ClienteDescarga, ErrorDescarga, Respuesta, mismo_sitio
from radar.descarga.robots import Robots, interpretar
from radar.dominios import es_subdominio_de, normalizar_dominio
from radar.exclusion import empresas_excluidas

ESTADOS = ("ok", "sin_web", "caida", "no_encontrada", "bloqueada_robots", "aparcada", "redirige_fuera")
GTM_HOST = "www.googletagmanager.com"
GTM_SITIO = "googletagmanager.com"
_ID_GTM = re.compile(r"\bGTM-[A-Z0-9]{4,10}\b")
EMPRESAS_EN_PARALELO = 10


@dataclass
class PaginaDescargada:
    tipo: str  # robots, portada, sitemap, gtm
    url: str
    estado_http: int | None
    cuerpo: bytes


@dataclass
class ResultadoPerfil:
    estado: str
    detalle: str | None = None
    paginas: list[PaginaDescargada] = field(default_factory=list)
    texto_portada: str | None = None  # solo en memoria, para el paso de GTM


# --- Webs aparcadas -------------------------------------------------------------

@cache
def _huellas_aparcada() -> dict:
    archivo = resources.files("radar") / "datos" / "paginas_aparcadas.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def detectar_aparcada(html: str) -> str | None:
    """Devuelve la huella encontrada si la portada es de un dominio en venta o del hosting."""
    huellas = _huellas_aparcada()
    sopa = BeautifulSoup(html[:300_000], "lxml")
    titulo = " ".join(sopa.title.get_text().split()).lower() if sopa.title else ""
    if titulo in huellas["titulos"]:
        return f"título «{titulo}»"
    texto = " ".join(sopa.get_text(" ").split()).lower()
    for frase in huellas["frases"]:
        if frase in texto:
            return f"«{frase}»"
    return None


def dominio_de_parking(url: str) -> str | None:
    host = normalizar_dominio(urlsplit(url).hostname or "")
    if host is None:
        return None
    for parking in _huellas_aparcada()["dominios_parking"]:
        if es_subdominio_de(host, parking):
            return parking
    return None


def _parece_html(r: Respuesta) -> bool:
    if "html" in r.cabeceras.get("content-type", "").lower():
        return True
    inicio = r.cuerpo[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return inicio.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def _parece_sitemap(cuerpo: bytes) -> bool:
    inicio = cuerpo[:4096].lower()
    return b"<urlset" in inicio or b"<sitemapindex" in inicio


# --- Perfil de un dominio ---------------------------------------------------------

class Perfilador:
    def __init__(self, cliente: ClienteDescarga, *, con_gtm: bool = True):
        self.cliente = cliente
        self.con_gtm = con_gtm
        self._robots_gtm: Robots | None = None
        self._candado_gtm = asyncio.Lock()

    async def perfilar(self, dominio: str, *, gtm_ahora: bool = True) -> ResultadoPerfil:
        """Lanza Aplazado (429/503) o ErrorDescarga (sin respuesta) si no se puede terminar."""
        if not await self.cliente.existe_dominio(dominio):
            return ResultadoPerfil("no_encontrada", "el dominio no existe (DNS)")

        paginas: list[PaginaDescargada] = []
        notas: list[str] = []
        minimo = self.cliente.intervalo(None)

        # 1. robots.txt, antes que nada. Si https no conecta (o no contesta), se prueba http.
        esquema = "https"
        try:
            r_robots = await self._obtener_robots(f"https://{dominio}/robots.txt", dominio, minimo)
        except ErrorDescarga as error:
            if error.tipo not in ("conexion", "tiempo"):
                raise
            esquema = "http"
            notas.append("sin https")
            r_robots = await self._obtener_robots(f"http://{dominio}/robots.txt", dominio, minimo)
        paginas.append(PaginaDescargada("robots", r_robots.url, r_robots.estado_http, r_robots.cuerpo))
        if r_robots.redirige_a:
            robots = Robots(url=r_robots.url)  # robots.txt en otro sitio: no se lee, sin reglas
        elif r_robots.estado_http == 200 and _parece_html(r_robots):
            # Hay servidores que devuelven su portada para cualquier URL ("soft 404").
            robots = Robots(url=r_robots.url)
            notas.append("robots.txt devuelve HTML (se trata como si no existiera)")
        else:
            robots = interpretar(r_robots.estado_http, r_robots.texto, r_robots.url)
        if robots.bloquea_todo:
            return ResultadoPerfil("caida", f"robots.txt responde HTTP {r_robots.estado_http}", paginas)

        intervalo = self.cliente.intervalo(robots.crawl_delay())
        portada_url = f"{esquema}://{dominio}/"
        if not robots.permite(portada_url):
            return ResultadoPerfil("bloqueada_robots", "robots.txt prohíbe la portada a RadarBot", paginas)

        # 2. Portada.
        portada = await self.cliente.obtener_siguiendo(
            portada_url, sitio=dominio, intervalo=intervalo, permitido=robots.permite
        )
        if portada.estado_http == 0:
            return ResultadoPerfil("bloqueada_robots", f"robots.txt prohíbe {portada.url}", paginas)
        paginas.append(PaginaDescargada("portada", portada.url, portada.estado_http, portada.cuerpo))

        if portada.redirige_a:
            parking = dominio_de_parking(portada.redirige_a)
            if parking:
                return ResultadoPerfil("aparcada", f"redirige a {parking}", paginas)
            return ResultadoPerfil("redirige_fuera", portada.redirige_a, paginas)
        if portada.estado_http in (404, 410):
            return ResultadoPerfil("no_encontrada", f"la portada responde HTTP {portada.estado_http}", paginas)
        if not 200 <= portada.estado_http < 300:
            return ResultadoPerfil("caida", f"la portada responde HTTP {portada.estado_http}", paginas)
        huella = detectar_aparcada(portada.texto)
        if huella:
            return ResultadoPerfil("aparcada", huella, paginas)

        # 3. Sitemap: el que indique robots.txt o /sitemap.xml.
        sitemap = await self._sitemap(dominio, robots, portada, intervalo, notas)
        if sitemap:
            paginas.append(sitemap)

        resultado = ResultadoPerfil("ok", "; ".join(notas) or None, paginas, texto_portada=portada.texto)

        # 4. Contenedor público de Google Tag Manager (opcional). La ejecución por lotes lo
        #    pide aparte (completar_gtm) para no ocupar un hueco de paralelismo mientras espera.
        if self.con_gtm and gtm_ahora:
            await self.completar_gtm(resultado)
        return resultado

    async def completar_gtm(self, resultado: ResultadoPerfil) -> None:
        """Añade el contenedor de GTM a un perfil `ok` si la portada carga GTM."""
        if not self.con_gtm or resultado.estado != "ok" or not resultado.texto_portada:
            return
        notas: list[str] = []
        gtm = await self._gtm(resultado.texto_portada, notas)
        if gtm:
            resultado.paginas.append(gtm)
        if notas:
            resultado.detalle = "; ".join(filter(None, [resultado.detalle, *notas]))

    async def _obtener_robots(self, url: str, dominio: str, intervalo: float) -> Respuesta:
        return await self.cliente.obtener_siguiendo(url, sitio=dominio, intervalo=intervalo, permitido=lambda _: True)

    async def _sitemap(self, dominio, robots, portada, intervalo, notas) -> PaginaDescargada | None:
        propios = [s for s in robots.sitemaps if mismo_sitio(urlsplit(s).hostname, dominio)]
        partes = urlsplit(portada.url)
        url = propios[0] if propios else f"{partes.scheme}://{partes.netloc}/sitemap.xml"
        if not robots.permite(url):
            notas.append("sitemap prohibido por robots.txt")
            return None
        try:
            r = await self.cliente.obtener_siguiendo(url, sitio=dominio, intervalo=intervalo, permitido=robots.permite)
        except ErrorDescarga as error:
            notas.append(f"sitemap: {error}")
            return None
        if r.redirige_a:
            notas.append("sin sitemap (redirige a otro sitio)")
            return None
        if r.estado_http != 200:
            # Se guarda igualmente: "no tiene sitemap" no es lo mismo que "no se miró".
            notas.append("sin sitemap")
            return PaginaDescargada("sitemap", r.url, r.estado_http, b"")
        cuerpo = r.cuerpo
        if cuerpo[:2] == b"\x1f\x8b":  # sitemap.xml.gz
            try:
                cuerpo = gzip.decompress(cuerpo)
            except (OSError, EOFError):
                notas.append("sitemap comprimido ilegible")
                return None
        if not _parece_sitemap(cuerpo):
            # Responde 200 pero no es un sitemap (normalmente, la portada otra vez): sin contenido.
            notas.append("sin sitemap (la URL devuelve otra cosa)")
            return PaginaDescargada("sitemap", r.url, r.estado_http, b"")
        return PaginaDescargada("sitemap", r.url, r.estado_http, cuerpo)

    async def _gtm(self, html: str, notas: list[str]) -> PaginaDescargada | None:
        ids = list(dict.fromkeys(_ID_GTM.findall(html)))
        if not ids:
            return None
        url = f"https://{GTM_HOST}/gtm.js?id={ids[0]}"
        robots = await self._robots_googletagmanager()
        if not robots.permite(url):
            notas.append(f"{ids[0]}: robots.txt de Google Tag Manager no lo permite")
            return None
        try:
            r = await self.cliente.obtener(url, sitio=GTM_SITIO, intervalo=self.cliente.intervalo(robots.crawl_delay()))
        except (ErrorDescarga, Aplazado) as error:
            notas.append(f"{ids[0]}: {error}")
            return None
        if r.estado_http != 200:
            notas.append(f"{ids[0]}: HTTP {r.estado_http}")
            return None
        return PaginaDescargada("gtm", url, r.estado_http, r.cuerpo)

    async def _robots_googletagmanager(self) -> Robots:
        """robots.txt de Google Tag Manager: se pide una sola vez por ejecución."""
        async with self._candado_gtm:
            if self._robots_gtm is None:
                url = f"https://{GTM_HOST}/robots.txt"
                try:
                    r = await self.cliente.obtener(url, sitio=GTM_SITIO, intervalo=self.cliente.intervalo(None))
                    self._robots_gtm = interpretar(r.estado_http, r.texto, url)
                except (ErrorDescarga, Aplazado):
                    self._robots_gtm = Robots(bloquea_todo=True, url=url)
            return self._robots_gtm


# --- Ejecución sobre un lote ---------------------------------------------------------

@dataclass
class Pendientes:
    empresas: list[tuple[int, str]]  # (id, dominio)
    con_web: int
    excluidas: int
    recientes: int  # con perfil de menos de 90 días (se reutiliza)


def empresas_pendientes(con: sqlite3.Connection, lote_id: int, *, forzar: bool = False,
                        limite: int | None = None) -> Pendientes:
    """Empresas del lote con web, no excluidas y sin perfil reciente (las caídas se reintentan siempre)."""
    excluidas = set(empresas_excluidas(con, lote_id))
    corte = (datetime.now(timezone.utc) - timedelta(days=DIAS_CACHE)).isoformat(timespec="seconds")
    filas = con.execute(
        "SELECT e.id, e.dominio, e.estado_perfil, e.perfil_en FROM lote_empresas le"
        " JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NOT NULL ORDER BY e.id",
        (lote_id,),
    ).fetchall()
    empresas, recientes = [], 0
    for f in filas:
        if f["id"] in excluidas:
            continue
        reciente = f["perfil_en"] is not None and f["perfil_en"] >= corte and f["estado_perfil"] != "caida"
        if reciente and not forzar:
            recientes += 1
            continue
        empresas.append((f["id"], f["dominio"]))
    if limite is not None:
        empresas = empresas[:limite]
    return Pendientes(empresas, len(filas), len(excluidas), recientes)


@dataclass
class ResumenPerfil:
    procesadas: int = 0
    por_estado: dict[str, int] = field(default_factory=dict)
    aplazadas: int = 0
    peticiones: int = 0
    errores: int = 0  # errores internos (fallos de Radar, no de la web)


def ejecutar_perfil(con: sqlite3.Connection, lote_id: int, empresas: list[tuple[int, str]],
                    cliente: ClienteDescarga, cache_paginas: Cache, *, con_gtm: bool = True,
                    avisar: Callable[[str, ResultadoPerfil], None] = lambda *_: None) -> ResumenPerfil:
    inicio = ahora()
    cache_paginas.purgar(con)
    resumen = asyncio.run(_ejecutar(con, empresas, cliente, cache_paginas, con_gtm, avisar))
    with con:
        con.execute(
            "INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
            " VALUES ('perfil', ?, ?, ?, ?, ?, ?)",
            (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
             json.dumps(asdict(resumen), ensure_ascii=False)),
        )
    return resumen


async def _ejecutar(con, empresas, cliente, cache_paginas, con_gtm, avisar) -> ResumenPerfil:
    resumen = ResumenPerfil()
    semaforo = asyncio.Semaphore(EMPRESAS_EN_PARALELO)

    async with cliente:
        perfilador = Perfilador(cliente, con_gtm=con_gtm)

        async def una(empresa_id: int, dominio: str, ultimo_intento: bool) -> tuple[int, str] | None:
            try:
                async with semaforo:
                    try:
                        resultado = await perfilador.perfilar(dominio, gtm_ahora=False)
                    except Aplazado as error:
                        if not ultimo_intento:
                            return empresa_id, dominio  # se deja para el final
                        resultado = ResultadoPerfil("caida", f"{error}, también al reintentar al final")
                    except ErrorDescarga as error:
                        resultado = ResultadoPerfil("caida", str(error))
                # GTM fuera del semáforo: su ritmo es común a todas las empresas.
                await perfilador.completar_gtm(resultado)
            except Exception as error:  # una web rara no debe parar el lote entero
                resumen.errores += 1
                resultado = ResultadoPerfil("caida", f"error interno: {type(error).__name__}: {error}")
            _guardar(con, cache_paginas, empresa_id, resultado)
            resumen.procesadas += 1
            resumen.por_estado[resultado.estado] = resumen.por_estado.get(resultado.estado, 0) + 1
            avisar(dominio, resultado)
            return None

        aplazadas = [a for a in await asyncio.gather(*(una(i, d, False) for i, d in empresas)) if a]
        resumen.aplazadas = len(aplazadas)
        await asyncio.gather(*(una(i, d, True) for i, d in aplazadas))
        resumen.peticiones = cliente.peticiones
    return resumen


def _guardar(con: sqlite3.Connection, cache_paginas: Cache, empresa_id: int, resultado: ResultadoPerfil) -> None:
    """Guarda cada empresa en cuanto termina: si la ejecución se corta, se reanuda donde iba."""
    with con:
        for p in resultado.paginas:
            cache_paginas.guardar(con, empresa_id, p.url, p.tipo, p.estado_http, p.cuerpo)
        con.execute(
            "UPDATE empresas SET estado_perfil = ?, perfil_detalle = ?, perfil_en = ? WHERE id = ?",
            (resultado.estado, resultado.detalle, ahora(), empresa_id),
        )
