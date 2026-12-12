"""Webs hechas con JavaScript pintadas con el navegador (ampliación 8). Sin navegador de verdad: el pintor es simulado."""

import asyncio

from radar.decisores import _necesita_descarga
from radar.descarga.cache import Cache
from radar.navegador import CABECERA, Pintada, empresas_web_js, renderizada, renderizar
from radar.senales.contexto import cargar_contexto
from radar.senales.presencia import web_js

from test_senales import JS, SENCILLA, senal, contexto
from test_senales_lote import perfil_guardado, preparar

PINTADA = "<html><body><h1>Inmobiliaria Ejemplo</h1>" + "<p>Pisos y casas en venta en la huerta.</p>" * 20 \
    + '<a href="/equipo">Equipo</a></body></html>'


def pintor(respuestas):
    llamadas = []

    async def pintar(url, permitido):
        llamadas.append(url)
        return respuestas.get(url)
    return pintar, llamadas


def test_solo_se_pintan_las_portadas_sin_texto(con, tmp_path, carpeta_datos):
    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    js = perfil_guardado(con, cache, "uno-ejemplo.es", JS.encode())
    perfil_guardado(con, cache, "dos-ejemplo.es", SENCILLA.encode())
    assert empresas_web_js(con, cache, lote_id).empresas == [js]

    pintar, llamadas = pintor({"https://uno-ejemplo.es/": Pintada("https://uno-ejemplo.es/", 200, PINTADA)})
    r = asyncio.run(renderizar(con, cache, [js], pintar, intervalo=0))
    assert llamadas == ["https://uno-ejemplo.es/"] and r.pintadas == 1 and r.con_texto == 1
    ctx = cargar_contexto(con, cache, js)
    assert renderizada(ctx) and "Pisos y casas" in ctx.texto_visible and not web_js(ctx)
    assert senal("WEB_JS", ctx).valor is True and senal("WEB_JS", ctx).confianza == "alta"
    # Ya pintada: no se repite salvo con --forzar.
    pendientes = empresas_web_js(con, cache, lote_id)
    assert pendientes.empresas == [] and pendientes.ya_renderizadas == 1
    assert empresas_web_js(con, cache, lote_id, forzar=True).empresas == [js]


def test_sin_pintar_web_js_sigue_igual():
    ctx = contexto(JS)
    assert not renderizada(ctx) and web_js(ctx) and senal("WEB_JS", ctx).confianza == "media"


def test_robots_prohibe_la_portada_o_falla(con, tmp_path, carpeta_datos):
    lote_id = preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", JS.encode())
    dos = perfil_guardado(con, cache, "dos-ejemplo.es", JS.encode())
    with con:  # robots.txt nuevo de uno que prohíbe todo a RadarBot (va después de la portada: se repite)
        cache.guardar(con, uno, "https://uno-ejemplo.es/robots.txt", "robots", 200,
                      b"User-agent: RadarBot\nDisallow: /\n")
        cache.guardar(con, uno, "https://uno-ejemplo.es/", "portada", 200, JS.encode(),
                      {"content-type": "text/html; charset=utf-8"})
    pintar, llamadas = pintor({})  # dos no se puede pintar
    r = asyncio.run(renderizar(con, cache, [uno, dos], pintar, intervalo=0))
    assert llamadas == ["https://dos-ejemplo.es/"]
    assert r.prohibidas == 1 and r.fallidas == 1 and r.pintadas == 0
    assert not renderizada(cargar_contexto(con, cache, dos))
    assert empresas_web_js(con, cache, lote_id).empresas == [uno, dos]


def test_decisores_vuelve_a_descargar_tras_pintar(con, tmp_path, carpeta_datos):
    preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", JS.encode())
    with con:
        cache.guardar(con, uno, "https://uno-ejemplo.es/", "internas", 200, b"")
    assert not _necesita_descarga(con, uno, False)
    with con:
        cache.guardar(con, uno, "https://uno-ejemplo.es/", "portada", 200, PINTADA.encode(), {CABECERA: "chromium"})
    assert _necesita_descarga(con, uno, False)


def test_si_su_javascript_lleva_a_otra_web_no_se_guarda(con, tmp_path, carpeta_datos):
    preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", JS.encode())
    pintar, _ = pintor({"https://uno-ejemplo.es/": Pintada("https://otra-web-ejemplo.es/", 200, PINTADA)})
    r = asyncio.run(renderizar(con, cache, [uno], pintar, intervalo=0))
    assert r.fallidas == 1 and not renderizada(cargar_contexto(con, cache, uno))


def test_si_pintada_es_una_pagina_404_queda_no_encontrada(con, tmp_path, carpeta_datos):
    preparar(con, tmp_path)
    cache = Cache(carpeta_datos)
    uno = perfil_guardado(con, cache, "uno-ejemplo.es", JS.encode())
    falsa = "<html><head><title>404 - Not Found</title></head><body>" + "<p>Nada por aquí.</p>" * 30 + "</body></html>"
    pintar, _ = pintor({"https://uno-ejemplo.es/": Pintada("https://uno-ejemplo.es/", 200, falsa)})
    r = asyncio.run(renderizar(con, cache, [uno], pintar, intervalo=0))
    assert r.fallidas == 1 and not renderizada(cargar_contexto(con, cache, uno))
    assert con.execute("SELECT estado_perfil FROM empresas WHERE id=?", (uno,)).fetchone()[0] == "no_encontrada"
