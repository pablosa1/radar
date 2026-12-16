"""Webs hechas con JavaScript (docs/06, ampliación 8): `radar renderizar`.

Las portadas que casi no tienen texto en el HTML (WEB_JS: Wix, webs de React…) se vuelven a abrir con un
navegador sin ventana (Chromium, con Playwright), que ejecuta su JavaScript, y se guarda lo que pinta como una
portada nueva. Las señales y `radar decisores` leen después esa portada: sus textos y sus enlaces.

Mismas reglas que la descarga normal (docs/05): se identifica como RadarBot, respeta robots.txt (la portada y
cualquier recurso de la propia web que prohíba) y va de una en una, con el intervalo de siempre. No descarga
imágenes, vídeos ni fuentes. Repetir `radar perfil --forzar` deja la portada sin pintar: hay que volver a
renderizar.
"""

import asyncio
import sqlite3
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable
from urllib.parse import urlsplit

from radar.descarga.cache import Cache
from radar.descarga.cliente import mismo_sitio
from radar.descarga.robots import Robots, interpretar
from radar.errores import ErrorRadar
from radar.exclusion import empresas_excluidas
from radar.perfil import titulo_de_no_encontrada
from radar.senales.contexto import Contexto, cargar_contexto

CABECERA = "x-radar-navegador"  # marca la portada pintada con el navegador (se guarda con las cabeceras)
ESPERA_MS = 20_000  # lo que se espera a que la web termine de cargar
INTERVALO = 2.0  # segundos entre una web y la siguiente (como mínimo; más si robots.txt pide crawl-delay)
NO_SE_DESCARGAN = {"image", "media", "font"}


def renderizada(ctx: Contexto) -> bool:
    """La portada que leen las señales es la pintada con el navegador."""
    return bool(ctx.portada and ctx.portada.cabeceras.get(CABECERA))


@dataclass
class Pintada:
    url: str
    estado_http: int
    html: str
    cabeceras: dict[str, str] = field(default_factory=dict)


# Recibe la URL y lo que robots.txt permite; devuelve la página pintada o None si no se pudo.
Renderizador = Callable[[str, Callable[[str], bool]], Awaitable[Pintada | None]]


@asynccontextmanager
async def chromium(user_agent: str) -> AsyncIterator[Renderizador]:
    """Un Chromium sin ventana para todo el lote."""
    from playwright.async_api import Error as ErrorPlaywright, TimeoutError as Agotado, async_playwright

    async with async_playwright() as p:
        try:
            navegador = await p.chromium.launch(headless=True)
        except ErrorPlaywright as error:
            raise ErrorRadar("No se puede abrir Chromium. Instálalo con el Python de .venv: python -m playwright"
                             f" install chromium ({str(error).splitlines()[0][:120]})") from error
        contexto = await navegador.new_context(user_agent=user_agent, locale="es-ES",
                                               extra_http_headers={"Accept-Language": "es-ES,es;q=0.9"})

        async def pintar(url: str, permitido: Callable[[str], bool]) -> Pintada | None:
            sitio = urlsplit(url).hostname or ""
            pagina = await contexto.new_page()

            async def filtrar(ruta):
                peticion = ruta.request
                propia = mismo_sitio(urlsplit(peticion.url).hostname, sitio.removeprefix("www."))
                if peticion.resource_type in NO_SE_DESCARGAN or (propia and not permitido(peticion.url)):
                    await ruta.abort()
                else:
                    await ruta.continue_()

            await pagina.route("**/*", filtrar)
            try:
                try:
                    respuesta = await pagina.goto(url, wait_until="networkidle", timeout=ESPERA_MS)
                except Agotado:  # webs que nunca dejan de pedir cosas: vale lo pintado hasta ahora, si hay algo
                    respuesta = None
                    if not await pagina.evaluate("document.body ? document.body.innerText.trim().length : 0"):
                        return None
                html = await pagina.content()
                estado = respuesta.status if respuesta else 200
                cabeceras = await respuesta.all_headers() if respuesta else {}
                return Pintada(pagina.url, estado, html, cabeceras)
            except ErrorPlaywright:
                return None
            finally:
                await pagina.close()

        try:
            yield pintar
        finally:
            await navegador.close()


@dataclass
class Pendientes:
    empresas: list[int] = field(default_factory=list)
    ya_renderizadas: int = 0


def empresas_web_js(con: sqlite3.Connection, cache: Cache, lote_id: int, *, forzar: bool = False,
                    limite: int | None = None) -> Pendientes:
    """Empresas del lote con perfil «ok» cuya portada casi no tiene texto (WEB_JS)."""
    from radar.senales.presencia import web_js

    excluidas = set(empresas_excluidas(con, lote_id))
    pendientes = Pendientes()
    for f in con.execute("SELECT e.id FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
                         " WHERE le.lote_id = ? AND e.estado_perfil = 'ok' ORDER BY e.id", (lote_id,)):
        if f["id"] in excluidas:
            continue
        ctx = cargar_contexto(con, cache, f["id"])
        if ctx.portada is None:
            continue
        if renderizada(ctx):
            if not forzar:
                pendientes.ya_renderizadas += 1
                continue
        elif not web_js(ctx):
            continue
        if limite is not None and len(pendientes.empresas) >= limite:
            break
        pendientes.empresas.append(f["id"])
    return pendientes


def _robots(ctx: Contexto) -> Robots:
    r = ctx.paginas.get("robots")
    if r is None or r.estado_http is None:
        return Robots(url=None)
    return interpretar(r.estado_http, r.texto, r.url)


@dataclass
class ResumenRender:
    pintadas: int = 0
    con_texto: int = 0  # después de pintarla, ya no parece una web de JavaScript
    fallidas: int = 0
    prohibidas: int = 0


async def renderizar(con: sqlite3.Connection, cache: Cache, empresas: list[int], pintar: Renderizador, *,
                     intervalo: float = INTERVALO,
                     avisar: Callable[[str, str], None] = lambda *_: None) -> ResumenRender:
    from radar.senales.presencia import web_js

    resumen = ResumenRender()
    for n, empresa_id in enumerate(empresas):
        ctx = cargar_contexto(con, cache, empresa_id)
        robots = _robots(ctx)
        url = ctx.portada.url
        if not robots.permite(url):
            resumen.prohibidas += 1
            avisar(ctx.dominio, "robots.txt prohíbe la portada")
            continue
        if n:
            await asyncio.sleep(max(intervalo, min(robots.crawl_delay() or 0.0, 30.0)))
        pintada = await pintar(url, robots.permite)
        if pintada is None or not 200 <= pintada.estado_http < 300 or not pintada.html:
            resumen.fallidas += 1
            avisar(ctx.dominio, "no se pudo pintar" if pintada is None else f"HTTP {pintada.estado_http}")
            continue
        if not mismo_sitio(urlsplit(pintada.url).hostname, ctx.dominio):  # su JavaScript lleva a otra web
            resumen.fallidas += 1
            avisar(ctx.dominio, f"lleva a otro sitio: {pintada.url}")
            continue
        if titulo := titulo_de_no_encontrada(pintada.html):  # su JavaScript pinta un «404 - Not Found»
            with con:
                con.execute("UPDATE empresas SET estado_perfil = 'no_encontrada', perfil_detalle = ? WHERE id = ?",
                            (f"pintada con el navegador, la portada es una página de error («{titulo}»)", empresa_id))
            resumen.fallidas += 1
            avisar(ctx.dominio, f"la portada pintada es una página de error («{titulo}»)")
            continue
        with con:
            cache.guardar(con, empresa_id, pintada.url, "portada", pintada.estado_http,
                          pintada.html.encode("utf-8"), {**pintada.cabeceras, "content-type": "text/html; charset=utf-8", CABECERA: "chromium"})
        resumen.pintadas += 1
        despues = cargar_contexto(con, cache, empresa_id)
        if not web_js(despues):
            resumen.con_texto += 1
        avisar(ctx.dominio, f"pintada ({len(despues.texto_visible)} caracteres de texto)")
    return resumen
