"""Señales: al menos un caso positivo y uno negativo por señal, con HTML inventado (sin datos reales)."""

from datetime import date

import pytest

from radar.senales.catalogo import catalogo
from radar.senales.contexto import Contexto, PaginaGuardada, contiene_palabra, enlace_dice

from conftest import FIXTURES

D = "bar-ejemplo.es"
BASE = f"https://{D}"
HOY = date(2026, 12, 4)
COMPLETA = (FIXTURES / "senales" / "portada_completa.html").read_text(encoding="utf-8")
SENCILLA = (FIXTURES / "senales" / "portada_sencilla.html").read_text(encoding="utf-8")
JS = (FIXTURES / "senales" / "portada_js.html").read_text(encoding="utf-8")
GTM = (FIXTURES / "perfil" / "gtm.js").read_text(encoding="utf-8")
FICHA = {
    "palabras_vacante": ["community manager", "marketing", "redes sociales", "diseñador"],
}


def pagina(tipo, url, cuerpo, estado=200, cabeceras=None):
    datos = cuerpo.encode("utf-8") if isinstance(cuerpo, str) else cuerpo
    return PaginaGuardada(tipo, url, estado, datos, cabeceras or {})


def contexto(html=SENCILLA, *, estado="ok", robots=None, sitemap=None, subsitemaps=(), gtm=None,
             cabeceras=None, ficha=FICHA):
    paginas = {"robots": pagina("robots", f"{BASE}/robots.txt", robots or b"", 200 if robots else 404)}
    if html is not None:
        paginas["portada"] = pagina("portada", f"{BASE}/", html, cabeceras=cabeceras)
    if sitemap is not None:
        paginas["sitemap"] = pagina("sitemap", f"{BASE}/sitemap.xml", sitemap, 200 if sitemap else 404)
    if gtm is not None:
        paginas["gtm"] = pagina("gtm", "https://www.googletagmanager.com/gtm.js?id=GTM-ABC1234", gtm)
    subs = [pagina("subsitemap", url, cuerpo) for url, cuerpo in subsitemaps]
    return Contexto(D, estado, None, paginas, subs, ficha=ficha, cliente="mafix", hoy=HOY)


def senal(id_senal, ctx):
    return catalogo()[id_senal].funcion(ctx)


def urlset(*entradas):
    urls = "".join(f"<url><loc>{BASE}{ruta}</loc>" + (f"<lastmod>{fecha}</lastmod>" if fecha else "") + "</url>"
                   for ruta, fecha in entradas)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'


def indice(*entradas):
    locs = "".join(f"<sitemap><loc>{BASE}{ruta}</loc>" + (f"<lastmod>{fecha}</lastmod>" if fecha else "") + "</sitemap>"
                   for ruta, fecha in entradas)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</sitemapindex>'


# --- catálogo y reglas comunes ---------------------------------------------------------

def test_catalogo_tiene_todas_las_senales_de_la_fase_3():
    ids = {k for k, d in catalogo().items() if d.fase == "perfil"}
    assert ids == {
        "NO_WEBSITE", "WEB_JS", "SITE_PAGE_COUNT", "TECH_STACK", "NO_SCHEMA_MARKUP", "BLOCKS_AI_CRAWLERS",
        "BLOG_STALE", "COPYRIGHT_ANTIGUO", "INCUMBENT_AGENCY", "RUNNING_META_ADS", "RUNNING_GOOGLE_ADS",
        "REDES_ENLAZADAS", "SIN_INSTAGRAM", "SIN_VIDEO", "NO_ONLINE_BOOKING", "WHATSAPP_CONTACTO",
        "OPEN_ROLES", "HIRING_ROLE", "TIPO_NEGOCIO", "SECTOR_OBJETIVO", "SECTOR_DESCARTADO", "SIN_WEB_MAPS",
        "CARTERA_GRANDE", "CARTERA_ACTIVA", "CAPTA_PROPIETARIOS", "CARTERA_PREMIUM", "POCAS_FOTOS", "INMUEBLES_SIN_VIDEO",
        "FICHA_SIN_DATOS", "NO_ES_NEGOCIO", "AGENTE_INDIVIDUAL",
    }
    assert "ES_COMPETIDOR" not in catalogo()  # quitada el 2026-12-08 (falsos positivos)
    assert all(d.nombre and d.descripcion for d in catalogo().values())
    assert {k for k, d in catalogo().items() if d.creditos} == {"EMAIL_STATUS"}  # la única de pago (docs/02)


@pytest.mark.parametrize("estado", ["caida", "aparcada", "bloqueada_antibots", "redirige_fuera", None])
def test_sin_web_analizable_todo_es_desconocido_salvo_no_website(estado):
    ctx = contexto(COMPLETA, estado=estado)
    for id_senal, definicion in catalogo().items():
        if definicion.fase in ("estudio", "instagram", "meta"):
            continue  # las del estudio de redes, la extensión y Meta no leen la web (test_estudio_redes, test_meta_analisis)
        if id_senal == "TIPO_NEGOCIO":
            continue  # sale también del nombre y del dominio (tests/test_tipo_negocio.py)
        if id_senal in ("SIN_WEB_MAPS", "FICHA_SIN_DATOS", "NO_ES_NEGOCIO", "AGENTE_INDIVIDUAL"):
            continue  # salen de la fila del CSV y de su ficha de Maps, no de la web
        obs = definicion.funcion(ctx)
        if id_senal == "NO_WEBSITE" and estado is not None:
            assert obs.valor is not None
        else:
            assert obs.valor is None, id_senal
            assert obs.evidencia  # siempre se dice por qué


def test_portada_caducada_de_la_cache_es_desconocido():
    ctx = contexto(COMPLETA)
    ctx.paginas["portada"].cuerpo = None
    assert senal("SIN_VIDEO", ctx).valor is None


def test_evidencia_como_mucho_200_caracteres():
    largo = "<html><head><title>" + "agencia inmobiliaria en el centro " * 30 + "</title></head></html>"
    obs = senal("TIPO_NEGOCIO", contexto(largo))
    assert obs.valor == "inmobiliaria" and len(obs.evidencia) <= 200


def test_comparacion_de_palabras_sin_tildes_ni_mayusculas():
    assert contiene_palabra("Buscamos DISENADOR gráfico", "diseñador")
    assert not contiene_palabra("marketingdigital", "marketing")
    assert enlace_dice("Ofertas de empleo", ["empleo"]) == "empleo"
    assert enlace_dice("Más información sobre el programa de empleo juvenil", ["empleo"]) is None


# --- NO_WEBSITE ---------------------------------------------------------------------------

@pytest.mark.parametrize("estado", ["sin_web", "no_encontrada", "caida", "aparcada"])
def test_no_website_si(estado):
    assert senal("NO_WEBSITE", contexto(None, estado=estado)).valor is True


@pytest.mark.parametrize("estado", ["ok", "bloqueada_robots", "bloqueada_antibots", "redirige_fuera"])
def test_no_website_no(estado):
    assert senal("NO_WEBSITE", contexto(estado=estado)).valor is False


def test_no_website_sin_perfil_es_desconocido():
    assert senal("NO_WEBSITE", contexto(estado=None)).valor is None


# --- WEB_JS -------------------------------------------------------------------------------

def test_web_js():
    assert senal("WEB_JS", contexto(JS)).valor is True
    assert senal("WEB_JS", contexto(SENCILLA)).valor is False


def test_web_js_baja_la_confianza_de_los_noes():
    assert senal("SIN_INSTAGRAM", contexto(JS)).confianza == "baja"
    assert senal("SIN_INSTAGRAM", contexto(SENCILLA)).confianza == "alta"


# --- SITE_PAGE_COUNT ------------------------------------------------------------------------

def test_page_count_exacto():
    obs = senal("SITE_PAGE_COUNT", contexto(sitemap=urlset(*[(f"/p{i}", None) for i in range(12)])))
    assert (obs.valor, obs.confianza) == (12, "alta")


def test_page_count_300_o_mas():
    assert senal("SITE_PAGE_COUNT", contexto(sitemap=urlset(*[(f"/p{i}", None) for i in range(300)]))).valor == "300+"


def test_page_count_indice_leido_entero_y_a_medias():
    subs = [(f"{BASE}/a.xml", urlset(("/1", None), ("/2", None))), (f"{BASE}/b.xml", urlset(("/3", None)))]
    entero = contexto(sitemap=indice(("/a.xml", None), ("/b.xml", None)), subsitemaps=subs)
    assert senal("SITE_PAGE_COUNT", entero).valor == 3
    a_medias = contexto(sitemap=indice(*[(f"/{x}.xml", None) for x in "abcde"]), subsitemaps=subs)
    assert senal("SITE_PAGE_COUNT", a_medias).valor == "al menos 3"
    lleno = contexto(sitemap=indice(("/a.xml", None), ("/b.xml", None)),
                     subsitemaps=[(f"{BASE}/a.xml", urlset(*[(f"/p{i}", None) for i in range(300)]))])
    assert senal("SITE_PAGE_COUNT", lleno).valor == "300+"
    sin_abrir = senal("SITE_PAGE_COUNT", contexto(sitemap=indice(("/a.xml", None))))  # perfil anterior a la fase 3
    assert sin_abrir.valor is None and "--forzar" in sin_abrir.evidencia


def test_page_count_sin_sitemap_es_desconocido():
    assert senal("SITE_PAGE_COUNT", contexto(sitemap="")).valor is None


# --- TECH_STACK -----------------------------------------------------------------------------

def test_tech_stack_detecta_html_cabeceras_y_gtm():
    ctx = contexto(COMPLETA, gtm='{"function":"__hjtc"} static.hotjar.com',
                   cabeceras={"x-powered-by": "PHP/8.2"})
    obs = senal("TECH_STACK", ctx)
    assert {"WordPress", "Google Analytics 4", "TheFork", "WhatsApp", "Hotjar"} <= set(obs.valor)
    assert "Hotjar" in obs.evidencia and "GTM" in obs.evidencia

    shopify = senal("TECH_STACK", contexto(SENCILLA, cabeceras={"x-shopid": "123"}))
    assert shopify.valor == ["Shopify"]


def test_tech_stack_sin_huellas():
    obs = senal("TECH_STACK", contexto(SENCILLA))
    assert obs.valor == [] and obs.confianza == "media"


# --- NO_SCHEMA_MARKUP --------------------------------------------------------------------

def test_no_schema_markup():
    con_json_ld = senal("NO_SCHEMA_MARKUP", contexto(COMPLETA))
    assert con_json_ld.valor is False and "Restaurant" in con_json_ld.evidencia
    micro = '<html><body><div itemscope itemtype="https://schema.org/LocalBusiness">x</div></body></html>'
    assert senal("NO_SCHEMA_MARKUP", contexto(micro)).valor is False
    assert senal("NO_SCHEMA_MARKUP", contexto(SENCILLA)).valor is True


# --- BLOCKS_AI_CRAWLERS ------------------------------------------------------------------

def test_bloquea_ia():
    robots = "User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nUser-agent: CCBot\nDisallow: /\n"
    obs = senal("BLOCKS_AI_CRAWLERS", contexto(robots=robots))
    assert obs.valor is True and "GPTBot" in obs.evidencia and "CCBot" in obs.evidencia


def test_no_bloquea_ia():
    assert senal("BLOCKS_AI_CRAWLERS", contexto(robots="User-agent: *\nDisallow: /admin/\n")).valor is False
    assert senal("BLOCKS_AI_CRAWLERS", contexto(robots=None)).valor is False  # sin robots.txt
    # GPTBot nombrado pero solo con una carpeta prohibida: no bloquea la web.
    parcial = "User-agent: GPTBot\nDisallow: /privado/\n"
    assert senal("BLOCKS_AI_CRAWLERS", contexto(robots=parcial)).valor is False
    # Nombrado solo en un comentario, con todo cerrado a "*" salvo a RadarBot: no es un bloqueo a la IA.
    comentario = "# GPTBot pronto\nUser-agent: *\nDisallow: /\n\nUser-agent: RadarBot\nAllow: /\n"
    assert senal("BLOCKS_AI_CRAWLERS", contexto(robots=comentario)).valor is False


# --- BLOG_STALE ------------------------------------------------------------------------------

def test_blog_abandonado():
    sitemap = urlset(("/", "2026-11-30"), ("/blog/entrada-1/", "2024-01-10"), ("/blog/entrada-2/", "2025-03-01"))
    obs = senal("BLOG_STALE", contexto(sitemap=sitemap))
    assert obs.valor is True
    assert "2025-03-01" in obs.evidencia and obs.url_origen == f"{BASE}/blog/entrada-2/"
    assert "hace" not in obs.evidencia  # la evidencia no cambia de un día para otro


def test_blog_al_dia_desde_sub_sitemap_de_entradas():
    subs = [(f"{BASE}/post-sitemap.xml", urlset(("/mi-receta/", "2026-11-01")))]
    obs = senal("BLOG_STALE", contexto(sitemap=indice(("/post-sitemap.xml", None)), subsitemaps=subs))
    assert obs.valor is False


def test_blog_fecha_del_indice_sin_abrir_el_sub_sitemap():
    obs = senal("BLOG_STALE", contexto(sitemap=indice(("/post-sitemap.xml", "2023-05-05T10:00:00+00:00"))))
    assert obs.valor is True and "2023-05-05" in obs.evidencia


def test_sin_blog_es_desconocido():
    assert senal("BLOG_STALE", contexto(sitemap=urlset(("/", "2020-01-01"), ("/contacto/", None)))).valor is None


# --- COPYRIGHT_ANTIGUO -----------------------------------------------------------------------

def test_copyright_antiguo():
    obs = senal("COPYRIGHT_ANTIGUO", contexto(COMPLETA))
    assert obs.valor is True and "2019" in obs.evidencia


def test_copyright_reciente_y_rango():
    assert senal("COPYRIGHT_ANTIGUO", contexto(SENCILLA)).valor is False  # 2025 = año pasado
    rango = "<html><body><footer>Copyright © 2012 - 2026 Ejemplo</footer></body></html>"
    assert senal("COPYRIGHT_ANTIGUO", contexto(rango)).valor is False


def test_copyright_con_el_nombre_antes_del_anio():
    # Auditoría del 2026-12-12: «© Nombre de la empresa S.L 2026» y «©Marca Homes 2026».
    for pie in ("© Inmo Ejemplo Costa S.L 2019", "©Ejemplo Homes 2019"):
        obs = senal("COPYRIGHT_ANTIGUO", contexto(f"<html><body><footer>{pie}</footer></body></html>"))
        assert obs.valor is True and "2019" in obs.evidencia
    # Un código postal no es un año.
    postal = "<html><body><footer>© Inmo Ejemplo, 20001 Donostia</footer></body></html>"
    assert senal("COPYRIGHT_ANTIGUO", contexto(postal)).valor is None


def test_sin_copyright_es_desconocido():
    assert senal("COPYRIGHT_ANTIGUO", contexto("<html><body><p>Hola</p></body></html>")).valor is None


# --- INCUMBENT_AGENCY ------------------------------------------------------------------------

def test_agencia_en_el_pie():
    obs = senal("INCUMBENT_AGENCY", contexto(COMPLETA))
    assert obs.valor == "Agencia Ejemplo (agencia-ejemplo.es)"
    assert obs.url_origen == "https://agencia-ejemplo.es/"


def test_sin_agencia_y_plataformas_que_no_son_agencias():
    assert senal("INCUMBENT_AGENCY", contexto(SENCILLA)).valor is False
    wp = '<html><body><footer>Powered by <a href="https://wordpress.org/">WordPress</a></footer></body></html>'
    assert senal("INCUMBENT_AGENCY", contexto(wp)).valor is False


def test_agencia_con_otras_frases_y_en_frances():
    for frase in ("Diseño y maquetación", "Impulsado por", "Création du site internet par"):
        cuerpo = f'<html><body><footer><p>{frase} <a href="https://estudio-ejemplo.es/">Estudio Ejemplo</a></p></footer></body></html>'
        assert senal("INCUMBENT_AGENCY", contexto(cuerpo)).valor == "Estudio Ejemplo (estudio-ejemplo.es)", frase


def test_agencia_solo_en_el_pie():
    cuerpo = ('<html><body><nav><ul><li><a href="https://socio.es/">Diseño web</a></li></ul></nav>'
              + "<p>texto</p>" * 20 + '<footer><a href="/aviso-legal/">Aviso legal</a></footer></body></html>')
    assert senal("INCUMBENT_AGENCY", contexto(cuerpo)).valor is False
    pie_con_clase = ('<html><body><div class="site-footer"><p>Web by <a href="https://estudio.es/">'
                     + "Estudio " * 20 + "</a></p></div></body></html>")
    obs = senal("INCUMBENT_AGENCY", contexto(pie_con_clase))
    assert obs.valor == "estudio.es (estudio.es)"  # el texto largo no se guarda como nombre


# --- publicidad -------------------------------------------------------------------------------

def test_pixel_de_meta_en_la_portada():
    obs = senal("RUNNING_META_ADS", contexto(COMPLETA))
    assert obs.valor is True and "987654321098765" in obs.evidencia and "portada" in obs.evidencia


def test_pixel_de_meta_en_gtm_con_comillas_escapadas():
    portada = '<html><head><script src="https://www.googletagmanager.com/gtm.js?id=GTM-ABC1234"></script></head></html>'
    obs = senal("RUNNING_META_ADS", contexto(portada, gtm=GTM))
    assert obs.valor is True and "123456789012345" in obs.evidencia and "GTM" in obs.evidencia
    escapado = r'{"vtp_html":"<script>fbq(\x27init\x27, \x27555555555555\x27)<\/script>"}'
    assert "555555555555" in senal("RUNNING_META_ADS", contexto(portada, gtm=escapado)).evidencia


def test_sin_pixel_de_meta():
    assert senal("RUNNING_META_ADS", contexto(SENCILLA)).valor is False
    # Carga GTM pero el contenedor no se pudo leer: "no" con menos confianza.
    portada = '<html><head><script src="https://www.googletagmanager.com/gtm.js?id=GTM-X1Y2"></script></head></html>'
    assert senal("RUNNING_META_ADS", contexto(portada)).confianza == "media"


def test_google_ads():
    obs = senal("RUNNING_GOOGLE_ADS", contexto(COMPLETA))
    assert obs.valor is True and "AW-123456789" in obs.evidencia
    en_gtm = senal("RUNNING_GOOGLE_ADS", contexto(SENCILLA, gtm='{"function":"__awct","vtp_conversionId":"1"}'))
    assert en_gtm.valor is True
    assert senal("RUNNING_GOOGLE_ADS", contexto(SENCILLA)).valor is False


def test_google_ads_no_cuenta_el_codigo_interno_de_gtm():
    """Caso real: el contenedor de GTM menciona googleadservices.com aunque no haya etiqueta de Ads."""
    interno = 'var Qj={"https://www.googleadservices.com":"/as"};hk("www.googleadservices.com","/ccm/conversion")'
    assert senal("RUNNING_GOOGLE_ADS", contexto(SENCILLA, gtm=interno)).valor is False


# --- redes ------------------------------------------------------------------------------------

def test_redes_enlazadas_sin_nombres_de_personas_ni_enlaces_de_compartir():
    obs = senal("REDES_ENLAZADAS", contexto(COMPLETA))
    assert obs.valor == [
        {"red": "instagram", "usuario": "barejemplo"},
        {"red": "facebook", "usuario": "BarEjemploMurcia"},
        {"red": "linkedin", "usuario": "company/bar-ejemplo"},
        {"red": "linkedin", "usuario": "perfil personal"},
    ]
    assert "nombre-del-dueno" not in obs.evidencia


def test_sin_redes():
    assert senal("REDES_ENLAZADAS", contexto(SENCILLA)).valor == []


def test_sin_instagram():
    assert senal("SIN_INSTAGRAM", contexto(COMPLETA)).valor is False
    assert senal("SIN_INSTAGRAM", contexto(SENCILLA)).valor is True
    publicacion = '<html><body><a href="https://www.instagram.com/p/AbC123/">Mira</a></body></html>'
    assert senal("SIN_INSTAGRAM", contexto(publicacion)).confianza == "media"  # menciona, sin cuenta


def test_sin_video():
    assert senal("SIN_VIDEO", contexto(COMPLETA)).valor is False
    assert senal("SIN_VIDEO", contexto("<html><body><video src='a.mp4'></video></body></html>")).valor is False
    canal = '<html><body><a href="https://www.youtube.com/@barejemplo">Nuestro canal</a></body></html>'
    assert senal("SIN_VIDEO", contexto(canal)).valor is True  # un enlace al canal no es un vídeo en la web


def test_reserva_online():
    assert senal("NO_ONLINE_BOOKING", contexto(COMPLETA)).valor is False  # TheFork
    externo = '<html><body><a href="https://reservas-ejemplo.com/bar">Reserva tu mesa</a></body></html>'
    assert senal("NO_ONLINE_BOOKING", contexto(externo)).valor is False
    propio = '<html><body><a href="/reservas/">Reservar</a></body></html>'
    assert senal("NO_ONLINE_BOOKING", contexto(propio)).confianza == "media"
    assert senal("NO_ONLINE_BOOKING", contexto(SENCILLA)).valor is True


def test_whatsapp_sin_guardar_el_numero():
    obs = senal("WHATSAPP_CONTACTO", contexto(COMPLETA))
    assert obs.valor is True
    assert "600000000" not in (obs.evidencia + (obs.url_origen or ""))
    assert senal("WHATSAPP_CONTACTO", contexto(SENCILLA)).valor is False


def test_whatsapp_con_el_boton_de_un_plugin():
    joinchat = ('<html><body><p>Hola</p><div class="joinchat joinchat--right" data-settings=\'{"telephone":"34600000000"}\'>'
                '<div class="joinchat__button"></div></div></body></html>')
    obs = senal("WHATSAPP_CONTACTO", contexto(joinchat))
    assert obs.valor is True and "600000000" not in obs.evidencia


# --- empleo -----------------------------------------------------------------------------------

def test_open_roles():
    obs = senal("OPEN_ROLES", contexto(COMPLETA))
    assert obs.valor is True and obs.url_origen == f"{BASE}/trabaja-con-nosotros/"
    portal = '<html><body><a href="https://bar-ejemplo.factorialhr.com/">Únete</a></body></html>'
    assert senal("OPEN_ROLES", contexto(portal)).valor is True


def test_open_roles_no_confunde_avisos_de_fondos_europeos():
    assert senal("OPEN_ROLES", contexto(SENCILLA)).valor is False


def test_hiring_role():
    # El texto no dice "empleo", pero la ruta sí.
    vacante = '<html><body><a href="/empleo/">Buscamos community manager</a></body></html>'
    assert senal("OPEN_ROLES", contexto(vacante)).valor is True
    assert senal("HIRING_ROLE", contexto(vacante)).valor == ["community manager"]
    sin_detalle = senal("HIRING_ROLE", contexto(COMPLETA))
    assert sin_detalle.valor is None and "radar decisores" in sin_detalle.evidencia
    assert senal("HIRING_ROLE", contexto(SENCILLA)).valor == []


def test_hiring_role_sin_ficha_es_desconocido():
    assert senal("HIRING_ROLE", contexto(COMPLETA, ficha=None)).valor is None


# --- descarte ---------------------------------------------------------------------------------

def test_ya_no_se_detecta_la_competencia():
    """Quitada el 2026-12-08: inmobiliarias con un encabezado de "social media" salían como competencia."""
    from radar.ficha import validar_ficha
    from radar.errores import ErrorRadar

    assert "ES_COMPETIDOR" not in catalogo()
    with pytest.raises(ErrorRadar, match="palabras_competidor"):
        validar_ficha({"palabras_competidor": ["social media"]}, "x", "x.yaml")


# --- fichas de Google Maps sin negocio y agentes individuales ------------------------------------------

def _ficha_maps(**campos):
    base = dict(sin_web_origen="sin web", de_maps=True)
    return Contexto(None, "sin_web", **(base | campos))


def test_ficha_sin_datos():
    from radar.senales.descarte import ficha_sin_datos

    assert ficha_sin_datos(_ficha_maps(nombre="Inmo Ejemplo")).valor is True
    assert ficha_sin_datos(_ficha_maps(telefono="600 000 000")).valor is False
    assert ficha_sin_datos(_ficha_maps(direccion="Calle Mayor, 1")).valor is False
    assert ficha_sin_datos(_ficha_maps(sin_web_origen="red social o directorio (instagram.com)")).valor is False
    assert ficha_sin_datos(_ficha_maps(de_maps=False)).valor is False  # un CSV que no es de Maps: no se sabe
    assert ficha_sin_datos(Contexto("ejemplo.es", "ok", de_maps=True)).valor is False


def test_no_es_negocio_por_su_tipo_en_maps():
    from radar.senales.descarte import no_es_negocio

    assert no_es_negocio(_ficha_maps(sector="Urbanización", telefono="600 000 000")).valor is True
    assert no_es_negocio(_ficha_maps(sector="Edificio de apartamentos")).valor is True
    assert no_es_negocio(_ficha_maps(sector="Agencia inmobiliaria")).valor is False
    assert no_es_negocio(Contexto("ejemplo.es", "ok", sector="Urbanización")).valor is False  # con web, sí cuenta


@pytest.mark.parametrize("nombre, persona", [
    ("Lucía Ferrándiz Asesora Inmobiliaria", "Lucía Ferrándiz"),
    ("Tomás Ejemplar Rubio", "Tomás Ejemplar Rubio"),
    ("MARTA INVENTADA - Agente inmobiliario Remax Playa", "Marta Inventada"),
    ("Andrés Pruebas Real Estate", "Andrés Pruebas"),
    ("Casa Carmen", None),
    ("Villa Mercedes", None),
    ("Elvira Home", None),
    ("Inmobiliaria Ejemplo", None),
    ("Mar y Sol", None),
])
def test_agente_individual(nombre, persona):
    from radar.senales.descarte import agente_individual, nombre_de_agente

    assert nombre_de_agente(nombre) == persona
    assert agente_individual(Contexto(None, "sin_web", nombre=nombre)).valor is (persona is not None)

