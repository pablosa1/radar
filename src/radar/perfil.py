"""Perfil de cada empresa (docs/01_especificacion.md, paso 3).

Por empresa: robots.txt, portada y sitemap, más el contenedor público de Google
Tag Manager si la portada lo carga. robots.txt se lee siempre lo primero.

Estados: ok, sin_web (ya en la importación), caida, no_encontrada,
bloqueada_robots, bloqueada_antibots, aparcada, redirige_fuera.

Si el sitemap es un índice, se abren hasta 3 sub-sitemaps (primero el del blog y el de inmuebles)
y se para en cuanto se cuentan 300 páginas (docs/02, SITE_PAGE_COUNT), salvo el de inmuebles, que se abre
igual (docs/02, CARTERA_GRANDE).

Web que redirige a un dominio nuevo de la misma empresa (`misma_empresa`: inmovegamurcia.com → inmovegamurcia.es,
casanova.es → casanovamurcia.es, inmolar.remax.es → remaxinmolar.es): se perfila el dominio nuevo y, si sale bien
o bloqueado (antibots o robots), pasa a ser la web de la empresa (el detalle del perfil dice cuál era la anterior). No se cambia si el dominio nuevo es
de otra empresa del registro, una red social o un directorio, o está excluido.
"""

import asyncio
import gzip
import html as html_lib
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

from radar.cartera import es_subsitemap_de_inmuebles, fichas_para_leer
from radar.config import DIAS_CACHE
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.descarga.cliente import (Aplazado, ClienteDescarga, ErrorDescarga, Respuesta,
                                    es_desafio_antibots, mismo_sitio)
from radar.descarga.robots import Robots, interpretar
from radar.dominios import es_subdominio_de, normalizar_dominio, plataforma_de
from radar.exclusion import dominio_excluido, empresas_excluidas
from radar.senales.contexto import patrones

ESTADOS = ("ok", "sin_web", "caida", "no_encontrada", "bloqueada_robots", "bloqueada_antibots",
           "aparcada", "redirige_fuera")
GTM_HOST = "www.googletagmanager.com"
GTM_SITIO = "googletagmanager.com"
_ID_GTM = re.compile(r"\bGTM-[A-Z0-9]{4,10}\b")
EMPRESAS_EN_PARALELO = 10
MAX_SUBSITEMAPS = 3
UMBRAL_PAGINAS = 300
_LOC = re.compile(rb"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.IGNORECASE | re.DOTALL)
_URL_EN_SITEMAP = re.compile(rb"<url[\s>]", re.IGNORECASE)
# "post-sitemap" (Yoast) o "posts-post" (WordPress); no "posts-page", que son las páginas.
_SUBSITEMAP_BLOG = re.compile(r"(?<![a-z])post(?!s-(?!post))|blog|noticia|news|entrada|articul", re.IGNORECASE)


@dataclass
class PaginaDescargada:
    tipo: str  # robots, portada, sitemap, subsitemap, gtm
    url: str
    estado_http: int | None
    cuerpo: bytes
    cabeceras: dict[str, str] = field(default_factory=dict)


def contar_urls_sitemap(cuerpo: bytes) -> int:
    return len(_URL_EN_SITEMAP.findall(cuerpo))


def es_indice_sitemap(cuerpo: bytes) -> bool:
    return b"<sitemapindex" in cuerpo[:4096].lower()


def subsitemaps_de(cuerpo: bytes) -> list[str]:
    """URLs de un sitemap índice: primero las del blog o las entradas, después las de inmuebles."""
    urls = [html_lib.unescape(m.decode("utf-8", "replace")) for m in _LOC.findall(cuerpo)]

    def orden(url: str) -> int:
        if _SUBSITEMAP_BLOG.search(urlsplit(url).path):
            return 0
        return 1 if es_subsitemap_de_inmuebles(url) else 2

    return sorted(urls, key=orden)


@dataclass
class ResultadoPerfil:
    estado: str
    detalle: str | None = None
    paginas: list[PaginaDescargada] = field(default_factory=list)
    texto_portada: str | None = None  # solo en memoria, para el paso de GTM
    dominio_nuevo: str | None = None  # su web redirige a este dominio de la misma empresa, que es el perfilado


_SUFIJOS_DOBLES = {"com.es", "org.es", "nom.es", "gob.es", "edu.es", "co.uk", "org.uk", "com.mx", "com.ar", "com.co"}
MIN_MARCA = 5  # letras de una marca para reconocerla dentro de otra
ESTADOS_DOMINIO_NUEVO = ("ok", "bloqueada_antibots", "bloqueada_robots")  # con los que se pasa a él


def _etiquetas(dominio: str) -> list[str]:
    """Las partes del dominio sin la terminación ni www: "inmolar.remax.es" → ["inmolar", "remax"]."""
    partes = dominio.lower().split(".")
    sufijo = 2 if ".".join(partes[-2:]) in _SUFIJOS_DOBLES else 1
    return [p for p in partes[:-sufijo] if p != "www"]


def misma_empresa(origen: str, destino: str) -> bool:
    """True si `destino` parece el dominio nuevo de la misma empresa que `origen`: la misma marca con otra
    terminación, la marca con algo más ("casanova" → "casanovamurcia") o las partes del dominio juntas
    ("inmolar.remax" → "remaxinmolar")."""
    a, b = _etiquetas(origen), _etiquetas(destino)
    if not a or len(b) != 1:  # un subdominio de destino (central.marca.com) suele ser la central de una franquicia
        return False
    marca_a, marca_b = a[-1].replace("-", ""), b[-1].replace("-", "")
    if marca_a == marca_b:
        return True
    if len(marca_a) >= MIN_MARCA and marca_a in marca_b or len(marca_b) >= MIN_MARCA and marca_b in marca_a:
        return True
    juntas = [p.replace("-", "") for p in a]
    return len(a) > 1 and sum(map(len, juntas)) >= MIN_MARCA and all(p in marca_b for p in juntas)


# --- Webs aparcadas -------------------------------------------------------------

@cache
def _huellas_aparcada() -> dict:
    archivo = resources.files("radar") / "datos" / "paginas_aparcadas.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def detectar_aparcada(html: str) -> str | None:
    """Devuelve la huella encontrada si la portada es de un dominio en venta o del hosting, o está vacía."""
    if "<" not in html and len(html.strip()) < 50:  # «-» con HTTP 200: ni HTML ni texto (una web pintada
        return f"portada vacía ({len(html.strip())} caracteres, sin HTML)"  # con JavaScript trae etiquetas)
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


_NO_ENCONTRADA = r"(?:page\s+)?not\s+found|(?:p[áa]gina\s+)?no\s+encontrad[ao]|error"
_TITULO_404 = re.compile(rf"^\W*(?:error\s*)?404(?:\s*[-–—|:]?\s*(?:{_NO_ENCONTRADA}))?\W*$"
                         rf"|^\W*(?:page\s+not\s+found|not\s+found|p[áa]gina\s+no\s+encontrada)\W*$", re.IGNORECASE)


def titulo_de_no_encontrada(html: str) -> str | None:
    """El título si la portada es una página de error 404 servida con HTTP 200 («404 - Not Found»)."""
    m = re.search(r"<title[^>]*>(.*?)</title>", html[:20_000], re.IGNORECASE | re.DOTALL)
    titulo = " ".join(html_lib.unescape(m.group(1)).split()) if m else ""
    return titulo if titulo and _TITULO_404.search(titulo) else None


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


def _pagina(tipo: str, r: Respuesta) -> PaginaDescargada:
    return PaginaDescargada(tipo, r.url, r.estado_http, r.cuerpo, r.cabeceras)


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
        paginas.append(_pagina("robots", r_robots))
        if es_desafio_antibots(r_robots):
            return ResultadoPerfil("bloqueada_antibots", "desafío antibots al pedir robots.txt", paginas)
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
        paginas.append(_pagina("portada", portada))

        # Bloqueo antibots o acceso restringido: estado propio para revisarlas a mano.
        if es_desafio_antibots(portada):
            return ResultadoPerfil("bloqueada_antibots", f"desafío antibots (HTTP {portada.estado_http})", paginas)
        if portada.estado_http in (401, 403):
            return ResultadoPerfil("bloqueada_antibots", f"la portada responde HTTP {portada.estado_http}", paginas)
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
        if titulo := titulo_de_no_encontrada(portada.texto):
            return ResultadoPerfil("no_encontrada", f"la portada responde HTTP 200 con el título «{titulo}»", paginas)

        # 3. Sitemap: el que indique robots.txt o /sitemap.xml (y sus sub-sitemaps si es un índice).
        paginas.extend(await self._sitemaps(dominio, robots, portada, intervalo, notas))
        # 3b. Las fichas de inmueble más recientes del sitemap: precio, fotos y vídeo (docs/06, ampliación 18).
        paginas.extend(await self._fichas_de_inmueble(dominio, robots, paginas, intervalo, notas))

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

    async def _sitemaps(self, dominio, robots, portada, intervalo, notas) -> list[PaginaDescargada]:
        propios = [s for s in robots.sitemaps if mismo_sitio(urlsplit(s).hostname, dominio)]
        partes = urlsplit(portada.url)
        url = propios[0] if propios else f"{partes.scheme}://{partes.netloc}/sitemap.xml"
        principal = await self._un_sitemap(url, "sitemap", dominio, robots, intervalo, notas)
        if principal is None:
            return []
        paginas = [principal]
        if not principal.cuerpo or not es_indice_sitemap(principal.cuerpo):
            return paginas

        # Índice: se intentan como mucho MAX_SUBSITEMAPS (fallen o no, para no pasar del límite
        # de peticiones por empresa) y se para al contar UMBRAL_PAGINAS (salvo el primero de inmuebles).
        contadas = intentos = 0
        inmuebles_leido = False
        for sub in subsitemaps_de(principal.cuerpo):
            if intentos >= MAX_SUBSITEMAPS:
                break
            de_inmuebles = es_subsitemap_de_inmuebles(sub)
            # El primero de inmuebles se abre aunque ya se hayan contado 300 páginas: de él sale la cartera.
            if contadas >= UMBRAL_PAGINAS and not (de_inmuebles and not inmuebles_leido):
                continue
            if not mismo_sitio(urlsplit(sub).hostname, dominio):
                continue
            if not robots.permite(sub):
                notas.append(f"sub-sitemap {sub} prohibido por robots.txt")
                continue
            intentos += 1
            try:
                pagina = await self._un_sitemap(sub, "subsitemap", dominio, robots, intervalo, notas, avisar=False)
            except Aplazado as error:
                # La portada ya está: un 429 en un sub-sitemap no debe dejar la web como caída.
                notas.append(f"sub-sitemaps: {error}, no se abren más")
                break
            if pagina is not None:
                paginas.append(pagina)
                contadas += contar_urls_sitemap(pagina.cuerpo)
                inmuebles_leido = inmuebles_leido or (de_inmuebles and bool(pagina.cuerpo))
        return paginas

    async def _fichas_de_inmueble(self, dominio, robots, paginas, intervalo, notas) -> list[PaginaDescargada]:
        sitemap = next((p for p in paginas if p.tipo == "sitemap"), None)
        subsitemaps = [p for p in paginas if p.tipo == "subsitemap"]
        leidas = []
        cuantas, intentos = patrones("patrones_senales")["fichas"]["cuantas"], 0
        for url in fichas_para_leer(sitemap, subsitemaps):
            if intentos >= cuantas:
                break
            if not mismo_sitio(urlsplit(url).hostname, dominio) or not robots.permite(url):
                continue
            intentos += 1  # las que fallan también cuentan, para no pasar del límite de peticiones
            try:
                r = await self.cliente.obtener_siguiendo(url, sitio=dominio, intervalo=intervalo, permitido=robots.permite)
            except Aplazado as error:
                notas.append(f"fichas de inmueble: {error}, no se leen más")
                break
            except ErrorDescarga as error:
                notas.append(f"ficha de inmueble {url}: {error}")
                continue
            if not r.redirige_a and r.estado_http == 200 and r.cuerpo:
                leidas.append(_pagina("inmueble", r))
        return leidas

    async def _un_sitemap(self, url, tipo, dominio, robots, intervalo, notas, avisar=True) -> PaginaDescargada | None:
        nombre = "sitemap" if tipo == "sitemap" else f"sub-sitemap {url}"
        if not robots.permite(url):
            notas.append(f"{nombre} prohibido por robots.txt")
            return None
        try:
            r = await self.cliente.obtener_siguiendo(url, sitio=dominio, intervalo=intervalo, permitido=robots.permite)
        except ErrorDescarga as error:
            notas.append(f"{nombre}: {error}")
            return None
        if r.redirige_a:
            notas.append(f"sin {nombre} (redirige a otro sitio)")
            return None
        if r.estado_http != 200:
            # Se guarda igualmente: "no tiene sitemap" no es lo mismo que "no se miró".
            if avisar:
                notas.append(f"sin {nombre}")
            return PaginaDescargada(tipo, r.url, r.estado_http, b"", r.cabeceras)
        cuerpo = r.cuerpo
        if cuerpo[:2] == b"\x1f\x8b":  # sitemap.xml.gz
            try:
                cuerpo = gzip.decompress(cuerpo)
            except (OSError, EOFError):
                notas.append(f"{nombre} comprimido ilegible")
                return None
        if not _parece_sitemap(cuerpo):
            # Responde 200 pero no es un sitemap (normalmente, la portada otra vez): sin contenido.
            notas.append(f"sin {nombre} (la URL devuelve otra cosa)")
            return PaginaDescargada(tipo, r.url, r.estado_http, b"", r.cabeceras)
        return PaginaDescargada(tipo, r.url, r.estado_http, cuerpo, r.cabeceras)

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
        return PaginaDescargada("gtm", url, r.estado_http, r.cuerpo, r.cabeceras)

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
    """Empresas del lote con web, no excluidas y sin perfil reciente (las caídas se reintentan siempre, y las que
    redirigen a un dominio que parece suyo, para pasar a ese dominio)."""
    excluidas = set(empresas_excluidas(con, lote_id))
    corte = (datetime.now(timezone.utc) - timedelta(days=DIAS_CACHE)).isoformat(timespec="seconds")
    filas = con.execute(
        "SELECT e.id, e.dominio, e.estado_perfil, e.perfil_en, e.perfil_detalle FROM lote_empresas le"
        " JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NOT NULL ORDER BY e.id",
        (lote_id,),
    ).fetchall()
    empresas, recientes = [], 0
    for f in filas:
        if f["id"] in excluidas:
            continue
        a_su_dominio = f["estado_perfil"] == "redirige_fuera" and dominio_nuevo(
            con, f["id"], f["dominio"], f["perfil_detalle"]) is not None
        reciente = (f["perfil_en"] is not None and f["perfil_en"] >= corte and f["estado_perfil"] != "caida"
                    and not a_su_dominio)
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
                    if resultado.estado == "redirige_fuera" and (nuevo := dominio_nuevo(con, empresa_id, dominio,
                                                                                         resultado.detalle)):
                        resultado = await _perfilar_nuevo(perfilador, dominio, nuevo, resultado)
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


def dominio_nuevo(con: sqlite3.Connection, empresa_id: int, dominio: str, destino: str | None) -> str | None:
    """El dominio al que redirige la web si es de la misma empresa y se puede usar; None si no."""
    nuevo = normalizar_dominio(destino) if destino else None
    if nuevo is None or nuevo == dominio or not misma_empresa(dominio, nuevo):
        return None
    if plataforma_de(nuevo) or dominio_excluido(con, nuevo):
        return None
    otra = con.execute("SELECT 1 FROM empresas WHERE dominio = ? AND id != ?", (nuevo, empresa_id)).fetchone()
    return None if otra else nuevo


async def _perfilar_nuevo(perfilador: "Perfilador", dominio: str, nuevo: str,
                          anterior: ResultadoPerfil) -> ResultadoPerfil:
    """Perfila el dominio nuevo. Pasa a ser su web si sale `ok` o bloqueada (antibots o robots: es su web aunque no
    se pueda leer, y así entra en la búsqueda de Instagram por el nombre); si no, se queda el resultado de antes."""
    try:
        resultado = await perfilador.perfilar(nuevo, gtm_ahora=False)
    except (Aplazado, ErrorDescarga):
        return anterior
    if resultado.estado not in ESTADOS_DOMINIO_NUEVO:
        return anterior
    resultado.dominio_nuevo = nuevo
    resultado.detalle = "; ".join(filter(None, [f"su web {dominio} redirige a su dominio nuevo {nuevo}",
                                               resultado.detalle]))
    return resultado


def _guardar(con: sqlite3.Connection, cache_paginas: Cache, empresa_id: int, resultado: ResultadoPerfil) -> None:
    """Guarda cada empresa en cuanto termina: si la ejecución se corta, se reanuda donde iba."""
    with con:
        if resultado.dominio_nuevo:
            cambiada = con.execute("UPDATE empresas SET dominio = ? WHERE id = ? AND NOT EXISTS"
                                   " (SELECT 1 FROM empresas WHERE dominio = ?)",
                                   (resultado.dominio_nuevo, empresa_id, resultado.dominio_nuevo)).rowcount
            if not cambiada:  # otra empresa lo cogió mientras tanto: se queda como estaba
                resultado = ResultadoPerfil("redirige_fuera", resultado.dominio_nuevo)
        for p in resultado.paginas:
            cache_paginas.guardar(con, empresa_id, p.url, p.tipo, p.estado_http, p.cuerpo, p.cabeceras)
        con.execute(
            "UPDATE empresas SET estado_perfil = ?, perfil_detalle = ?, perfil_en = ? WHERE id = ?",
            (resultado.estado, resultado.detalle, ahora(), empresa_id),
        )
