"""Perfil: cada estado con respuestas HTTP simuladas (respx) y DNS falso. Nada sale a internet."""

import asyncio
import gzip

import httpx
import pytest
import respx

from radar.descarga.cliente import ClienteDescarga
from radar.perfil import Perfilador

from conftest import FIXTURES

D = "bar-ejemplo.es"
BASE = f"https://{D}"
GTM_ROBOTS = "https://www.googletagmanager.com/robots.txt"
GTM_JS = "https://www.googletagmanager.com/gtm.js?id=GTM-ABC1234"
PORTADA = (FIXTURES / "perfil" / "portada_ok.html").read_bytes()
SITEMAP = (FIXTURES / "perfil" / "sitemap.xml").read_bytes()
GTM = (FIXTURES / "perfil" / "gtm.js").read_bytes()


async def dns_ok(_host):
    return True


async def dns_no_existe(_host):
    return False


def nuevo_cliente(resolver=dns_ok):
    return ClienteDescarga("pruebas@ejemplo.es", intervalo_minimo=0, espera_reintento=0, resolver=resolver)


def perfilar(dominio=D, *, con_gtm=True, resolver=dns_ok):
    async def correr():
        async with nuevo_cliente(resolver) as cliente:
            return await Perfilador(cliente, con_gtm=con_gtm).perfilar(dominio)

    return asyncio.run(correr())


def web_normal(m, robots="User-agent: *\nAllow: /\n"):
    """Simula una web normal. Devuelve las rutas para comprobar cuáles se pidieron."""
    return {
        "robots": m.get(f"{BASE}/robots.txt").respond(200, text=robots),
        "portada": m.get(f"{BASE}/").respond(200, content=PORTADA,
                                             headers={"content-type": "text/html; charset=utf-8"}),
        "sitemap": m.get(f"{BASE}/sitemap.xml").respond(200, content=SITEMAP),
        "gtm_robots": m.get(GTM_ROBOTS).respond(404),
        "gtm": m.get(GTM_JS).respond(200, content=GTM),
    }


def tipos(resultado):
    return [p.tipo for p in resultado.paginas]


# --- ritmo e identificación --------------------------------------------------------

def test_ritmo_separa_peticiones_del_mismo_sitio_pero_no_de_otros():
    import time

    from radar.descarga.cliente import Ritmo

    async def correr():
        ritmo = Ritmo()
        inicio = time.monotonic()
        await asyncio.gather(*(ritmo.esperar("a.es", 0.2) for _ in range(3)))
        mismo = time.monotonic() - inicio
        inicio = time.monotonic()
        await asyncio.gather(*(ritmo.esperar(f"{i}.es", 0.2) for i in range(3)))
        return mismo, time.monotonic() - inicio

    mismo, distintos = asyncio.run(correr())
    assert mismo >= 0.38  # 3 peticiones = 2 esperas de 0,2 s
    assert distintos < 0.15


def test_crawl_delay_amplia_el_intervalo_con_tope():
    cliente = ClienteDescarga("pruebas@ejemplo.es")
    assert cliente.intervalo(None) == 1.0
    assert cliente.intervalo(0.5) == 1.0
    assert cliente.intervalo(5) == 5
    assert cliente.intervalo(10_000) == 120.0


def test_identificador():
    from radar.descarga.cliente import user_agent
    from radar.errores import ErrorRadar

    assert user_agent("a@b.es").endswith("(+mailto:a@b.es)")
    assert user_agent("https://crece.es/radarbot").endswith("(+https://crece.es/radarbot)")
    with pytest.raises(ErrorRadar, match="RADAR_CONTACTO"):
        user_agent(None)


# --- ok -------------------------------------------------------------------------

@respx.mock
def test_ok_descarga_robots_portada_sitemap_y_gtm():
    web_normal(respx.mock)
    r = perfilar()
    assert r.estado == "ok"
    assert tipos(r) == ["robots", "portada", "sitemap", "gtm"]
    assert respx.mock.calls[0].request.url == f"{BASE}/robots.txt"  # robots.txt va lo primero
    agente = respx.mock.calls.last.request.headers["user-agent"]
    assert agente.startswith("RadarBot/") and "mailto:pruebas@ejemplo.es" in agente


@respx.mock
def test_sin_gtm_no_pide_el_contenedor():
    rutas = web_normal(respx.mock)
    r = perfilar(con_gtm=False)
    assert tipos(r) == ["robots", "portada", "sitemap"]
    assert not rutas["gtm"].called and not rutas["gtm_robots"].called


@respx.mock
def test_robots_404_permite_todo():
    web_normal(respx.mock)
    respx.mock.get(f"{BASE}/robots.txt").respond(404)
    assert perfilar().estado == "ok"


@respx.mock
def test_servidor_que_devuelve_la_portada_para_todo():
    """Caso real (fase 2): robots.txt y sitemap.xml responden 200 con el HTML de la portada."""
    for ruta in ("robots.txt", "", "sitemap.xml"):
        respx.get(f"{BASE}/{ruta}").respond(200, content=PORTADA, headers={"content-type": "text/html"})
    r = perfilar(con_gtm=False)
    assert r.estado == "ok"
    assert "robots.txt devuelve HTML" in r.detalle
    assert "sin sitemap (la URL devuelve otra cosa)" in r.detalle
    sitemap = r.paginas[2]
    assert (sitemap.tipo, sitemap.estado_http, sitemap.cuerpo) == ("sitemap", 200, b"")


@respx.mock
def test_robots_sin_content_type_pero_con_html():
    respx.get(f"{BASE}/robots.txt").respond(200, content=b"\n<!DOCTYPE html><html><body>Disallow: /</body></html>")
    respx.get(f"{BASE}/").respond(200, content=PORTADA)
    respx.get(f"{BASE}/sitemap.xml").respond(404)
    assert perfilar(con_gtm=False).estado == "ok"  # no se interpreta el HTML como reglas


@respx.mock
def test_redireccion_a_www_es_el_mismo_sitio():
    respx.get(f"{BASE}/robots.txt").respond(301, headers={"location": f"https://www.{D}/robots.txt"})
    respx.get(f"https://www.{D}/robots.txt").respond(200, text="User-agent: *\nAllow: /\n")
    respx.get(f"{BASE}/").respond(301, headers={"location": f"https://www.{D}/"})
    respx.get(f"https://www.{D}/").respond(200, content=PORTADA)
    respx.get(f"https://www.{D}/sitemap.xml").respond(404)
    respx.get(GTM_ROBOTS).respond(404)
    respx.get(GTM_JS).respond(200, content=GTM)
    r = perfilar()
    assert r.estado == "ok"
    assert r.paginas[1].url == f"https://www.{D}/"
    assert "sin sitemap" in r.detalle


@respx.mock
def test_sin_https_prueba_http():
    respx.get(f"{BASE}/robots.txt").mock(side_effect=httpx.ConnectError("certificado inválido"))
    respx.get(f"http://{D}/robots.txt").respond(404)
    respx.get(f"http://{D}/").respond(200, content=PORTADA)
    respx.get(f"http://{D}/sitemap.xml").respond(404)
    r = perfilar(con_gtm=False)
    assert r.estado == "ok"
    assert "sin https" in r.detalle


@respx.mock
def test_https_que_no_contesta_prueba_http():
    respx.get(f"{BASE}/robots.txt").mock(side_effect=httpx.ConnectTimeout("puerto 443 filtrado"))
    respx.get(f"http://{D}/robots.txt").respond(404)
    respx.get(f"http://{D}/").respond(200, content=PORTADA)
    respx.get(f"http://{D}/sitemap.xml").respond(404)
    r = perfilar(con_gtm=False)
    assert r.estado == "ok"
    assert "sin https" in r.detalle


@respx.mock
def test_sitemap_de_robots_y_comprimido():
    web_normal(respx.mock, robots=f"User-agent: *\nAllow: /\nSitemap: {BASE}/mapa.xml.gz\n")
    respx.get(f"{BASE}/mapa.xml.gz").respond(200, content=gzip.compress(SITEMAP))
    r = perfilar(con_gtm=False)
    sitemap = r.paginas[2]
    assert sitemap.url == f"{BASE}/mapa.xml.gz"
    assert sitemap.cuerpo == SITEMAP


@respx.mock
def test_robots_con_comodin_prohibe_el_sitemap():
    web_normal(respx.mock, robots="User-agent: *\nDisallow: /*.xml$\n")
    r = perfilar(con_gtm=False)
    assert r.estado == "ok"
    assert tipos(r) == ["robots", "portada"]
    assert "sitemap prohibido por robots.txt" in r.detalle


@respx.mock
def test_gtm_prohibido_por_su_robots():
    web_normal(respx.mock)
    respx.get(GTM_ROBOTS).respond(200, text="User-agent: *\nDisallow: /\n")
    r = perfilar()
    assert "gtm" not in tipos(r)
    assert "Google Tag Manager no lo permite" in r.detalle


# --- bloqueada_robots --------------------------------------------------------------

@respx.mock
def test_bloqueada_por_robots_no_pide_la_portada():
    respx.get(f"{BASE}/robots.txt").respond(200, text="User-agent: RadarBot\nDisallow: /\n")
    portada = respx.get(f"{BASE}/")
    r = perfilar()
    assert r.estado == "bloqueada_robots"
    assert not portada.called
    assert tipos(r) == ["robots"]


@respx.mock
def test_bloqueo_a_todos_tambien_nos_aplica():
    respx.get(f"{BASE}/robots.txt").respond(200, text="User-agent: *\nDisallow: /\n")
    assert perfilar().estado == "bloqueada_robots"


@respx.mock
def test_grupo_propio_manda_sobre_el_general():
    web_normal(respx.mock, robots="User-agent: *\nDisallow: /\n\nUser-agent: RadarBot\nAllow: /\n")
    assert perfilar(con_gtm=False).estado == "ok"


# --- no_encontrada -----------------------------------------------------------------

def test_dominio_sin_dns():
    with respx.mock:  # si se hiciera alguna petición, fallaría
        r = perfilar(resolver=dns_no_existe)
    assert r.estado == "no_encontrada"
    assert r.paginas == []


@respx.mock
def test_portada_404():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(404)
    assert perfilar().estado == "no_encontrada"


# --- caida ---------------------------------------------------------------------------

@respx.mock
def test_portada_500_se_reintenta_y_queda_caida():
    respx.get(f"{BASE}/robots.txt").respond(404)
    portada = respx.get(f"{BASE}/").respond(500)
    r = perfilar()
    assert r.estado == "caida"
    assert portada.call_count == 3  # 1 + 2 reintentos


@respx.mock
def test_500_que_se_arregla_al_reintentar():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").mock(side_effect=[httpx.Response(502), httpx.Response(200, content=PORTADA)])
    respx.get(f"{BASE}/sitemap.xml").respond(404)
    assert perfilar(con_gtm=False).estado == "ok"


@respx.mock
def test_robots_500_cuenta_como_caida():
    respx.get(f"{BASE}/robots.txt").respond(500)
    portada = respx.get(f"{BASE}/")
    r = perfilar()
    assert r.estado == "caida"
    assert not portada.called


@respx.mock
def test_otro_4xx_cuenta_como_caida_con_detalle():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(400)
    r = perfilar()
    assert (r.estado, r.detalle) == ("caida", "la portada responde HTTP 400")


# --- bloqueada_antibots --------------------------------------------------------------

DESAFIO_CF = b"<html><head><title>Just a moment...</title></head><body><script src='/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1'></script></body></html>"


@pytest.mark.parametrize("estado", [401, 403])
def test_portada_401_o_403_queda_para_revisar_a_mano(estado):
    with respx.mock:
        respx.get(f"{BASE}/robots.txt").respond(404)
        respx.get(f"{BASE}/").respond(estado)
        r = perfilar()
    assert (r.estado, r.detalle) == ("bloqueada_antibots", f"la portada responde HTTP {estado}")


@pytest.mark.parametrize("estado", [403, 429, 503])
def test_desafio_antibots_en_la_portada(estado):
    with respx.mock:
        respx.get(f"{BASE}/robots.txt").respond(404)
        portada = respx.get(f"{BASE}/").respond(estado, content=DESAFIO_CF)
        r = perfilar()
    assert r.estado == "bloqueada_antibots"
    assert "desafío antibots" in r.detalle
    assert portada.call_count == 1  # ni se reintenta ni se aplaza


@respx.mock
def test_desafio_antibots_ya_en_robots_no_pide_la_portada():
    respx.get(f"{BASE}/robots.txt").respond(403, content=DESAFIO_CF)
    portada = respx.get(f"{BASE}/")
    r = perfilar()
    assert r.estado == "bloqueada_antibots"
    assert not portada.called


@respx.mock
def test_cabecera_cf_mitigated_es_desafio_aunque_responda_200():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(200, content=b"<html></html>", headers={"cf-mitigated": "challenge"})
    assert perfilar().estado == "bloqueada_antibots"


@respx.mock
def test_pagina_de_seguridad_con_200_es_desafio():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(200, content=b"<html><title>Security Check</title><p>Powered by Paagees Shield</p></html>")
    assert perfilar().estado == "bloqueada_antibots"


@respx.mock
def test_portada_con_200_y_titulo_404_es_no_encontrada():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(200, content=b"<html><head><title>404 - Not Found</title></head><body></body></html>")
    assert perfilar().estado == "no_encontrada"


def test_titulo_de_no_encontrada():
    from radar.perfil import titulo_de_no_encontrada

    for titulo in ("404", "Error 404", "Página no encontrada", "Page Not Found"):
        assert titulo_de_no_encontrada(f"<title>{titulo}</title>")
    assert not titulo_de_no_encontrada("<title>404 Inmobiliaria</title>")


@respx.mock
def test_503_sin_desafio_sigue_aplazandose():
    from radar.descarga.cliente import Aplazado

    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(503, text="mantenimiento")
    with pytest.raises(Aplazado):
        perfilar()


# --- sub-sitemaps ---------------------------------------------------------------------

def indice(*urls):
    locs = "".join(f"<sitemap><loc>{u}</loc></sitemap>" for u in urls)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</sitemapindex>'.encode()


def urlset(n):
    urls = "".join(f"<url><loc>{BASE}/p{i}</loc></url>" for i in range(n))
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'.encode()


@respx.mock
def test_indice_abre_primero_el_blog_y_como_mucho_3():
    web_normal(respx.mock)
    subs = [f"{BASE}/page-sitemap.xml", f"{BASE}/product-sitemap.xml", f"{BASE}/category-sitemap.xml",
            f"{BASE}/post-sitemap.xml", f"{BASE}/tag-sitemap.xml"]
    respx.get(f"{BASE}/sitemap.xml").respond(200, content=indice(*subs))
    rutas = {u: respx.get(u).respond(200, content=urlset(10)) for u in subs}
    r = perfilar(con_gtm=False)
    assert tipos(r) == ["robots", "portada", "sitemap", "subsitemap", "subsitemap", "subsitemap"]
    assert r.paginas[3].url == f"{BASE}/post-sitemap.xml"
    assert sum(ruta.called for ruta in rutas.values()) == 3
    assert rutas[f"{BASE}/post-sitemap.xml"].called


@respx.mock
def test_indice_para_al_llegar_a_300_paginas():
    web_normal(respx.mock)
    subs = [f"{BASE}/a.xml", f"{BASE}/b.xml", f"{BASE}/c.xml"]
    respx.get(f"{BASE}/sitemap.xml").respond(200, content=indice(*subs))
    rutas = {u: respx.get(u).respond(200, content=urlset(300)) for u in subs}
    r = perfilar(con_gtm=False)
    assert tipos(r).count("subsitemap") == 1
    assert not rutas[f"{BASE}/b.xml"].called


@respx.mock
def test_indice_no_abre_sub_sitemaps_de_otro_sitio_ni_prohibidos():
    web_normal(respx.mock, robots="User-agent: *\nDisallow: /privado/\n")
    respx.get(f"{BASE}/sitemap.xml").respond(
        200, content=indice("https://cdn-ajeno.com/s.xml", f"{BASE}/privado/s.xml", f"{BASE}/ok.xml"))
    respx.get(f"{BASE}/ok.xml").respond(200, content=urlset(5))
    r = perfilar(con_gtm=False)
    assert [p.url for p in r.paginas if p.tipo == "subsitemap"] == [f"{BASE}/ok.xml"]
    assert "prohibido por robots.txt" in r.detalle


def test_contar_y_leer_indices():
    from radar.perfil import contar_urls_sitemap, es_indice_sitemap, subsitemaps_de

    assert contar_urls_sitemap(urlset(7)) == 7
    assert contar_urls_sitemap(indice("https://x.es/a.xml")) == 0  # <urlset> no cuenta como <url>
    assert es_indice_sitemap(indice("https://x.es/a.xml")) and not es_indice_sitemap(urlset(1))
    assert subsitemaps_de(indice("https://x.es/a.xml?x=1&amp;y=2", "https://x.es/blog.xml")) == [
        "https://x.es/blog.xml", "https://x.es/a.xml?x=1&y=2"]


@respx.mock
def test_guarda_las_cabeceras_de_cada_pagina():
    web_normal(respx.mock)
    respx.get(f"{BASE}/").respond(200, content=PORTADA, headers={"x-powered-by": "PHP/8.2", "set-cookie": "s=1"})
    r = perfilar(con_gtm=False)
    assert r.paginas[1].cabeceras["x-powered-by"] == "PHP/8.2"


# --- aparcada ------------------------------------------------------------------------

@pytest.mark.parametrize("archivo", ["portada_en_venta.html", "portada_nginx.html"])
def test_aparcada_por_contenido(archivo):
    with respx.mock:
        respx.get(f"{BASE}/robots.txt").respond(404)
        respx.get(f"{BASE}/").respond(200, content=(FIXTURES / "perfil" / archivo).read_bytes())
        r = perfilar()
    assert r.estado == "aparcada"


@respx.mock
def test_portada_vacia_es_aparcada():
    # Auditoría del 2026-12-12: HTTP 200 con un solo carácter y nada de HTML.
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(200, content=b"-")
    r = perfilar()
    assert r.estado == "aparcada" and "vacía" in r.detalle


@respx.mock
def test_aparcada_por_redireccion_a_parking():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(302, headers={"location": "https://sedoparking.com/bar-ejemplo.es"})
    r = perfilar()
    assert (r.estado, r.detalle) == ("aparcada", "redirige a sedoparking.com")


# --- redirige_fuera ------------------------------------------------------------------

@respx.mock
def test_redirige_a_otro_dominio_sin_visitarlo():
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/").respond(301, headers={"location": "https://grupo-ejemplo.com/bar"})
    r = perfilar()  # si visitara grupo-ejemplo.com, respx fallaría: no está simulado
    assert r.estado == "redirige_fuera"
    assert r.detalle == "https://grupo-ejemplo.com/bar"


@respx.mock
def test_sub_sitemaps_que_fallan_tambien_cuentan_para_el_tope():
    web_normal(respx.mock)
    subs = [f"{BASE}/s{i}.xml" for i in range(6)]
    respx.get(f"{BASE}/sitemap.xml").respond(200, content=indice(*subs))
    rutas = {u: respx.get(u).mock(side_effect=httpx.ConnectError("caído")) for u in subs}
    r = perfilar(con_gtm=False)
    assert r.estado == "ok"
    assert sum(ruta.called for ruta in rutas.values()) == 3


@respx.mock
def test_429_en_un_sub_sitemap_no_tumba_la_web():
    web_normal(respx.mock)
    respx.get(f"{BASE}/sitemap.xml").respond(200, content=indice(f"{BASE}/a.xml", f"{BASE}/b.xml"))
    respx.get(f"{BASE}/a.xml").respond(429)
    b = respx.get(f"{BASE}/b.xml").respond(200, content=urlset(3))
    r = perfilar(con_gtm=False)
    assert r.estado == "ok"
    assert "no se abren más" in r.detalle and not b.called


def test_sub_sitemap_de_entradas_va_antes_que_el_de_paginas_de_wordpress():
    from radar.perfil import subsitemaps_de

    orden = subsitemaps_de(indice("https://x.es/wp-sitemap-posts-page-1.xml", "https://x.es/wp-sitemap-posts-post-1.xml"))
    assert orden[0] == "https://x.es/wp-sitemap-posts-post-1.xml"
