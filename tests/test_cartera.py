"""Inmobiliarias: cartera en el sitemap, captación de propietarios y tour virtual (docs/06, ampliaciones 15 y 16).

Sitemaps y portadas inventados: nada sale a internet."""

import respx

from radar.cartera import es_ficha_de_inmueble, es_subsitemap_de_inmuebles, leer_cartera, urls_con_fecha
from radar.senales.contexto import PaginaGuardada

from test_senales import BASE, HOY, contexto, indice, senal, urlset


def fichas(n, fecha="2026-10-01", ruta="/inmueble/piso-{i}-ref{i}00/"):
    return [(ruta.format(i=i), fecha) for i in range(n)]


def sub(url, cuerpo):
    return PaginaGuardada("subsitemap", url, 200, cuerpo.encode(), {})


# --- qué es una ficha y qué es un sub-sitemap de inmuebles ---------------------------------

def test_fichas_de_inmueble():
    assert es_ficha_de_inmueble(f"{BASE}/inmueble/piso-centro-ref1234/")
    assert es_ficha_de_inmueble(f"{BASE}/es/propiedad/79/casa-en-venta/")
    assert es_ficha_de_inmueble(f"{BASE}/ficha/casa/murcia/9524/30254476/")
    assert es_ficha_de_inmueble(f"{BASE}/en-gb/property-details/local-comercial/21734481")
    assert not es_ficha_de_inmueble(f"{BASE}/inmuebles/aguilas")  # un listado por zona, sin número
    assert not es_ficha_de_inmueble(f"{BASE}/propiedades/")
    assert not es_ficha_de_inmueble(f"{BASE}/blog/vender-tu-casa-en-2026/")
    # El número en la consulta (auditoría del 2026-12-12): /inmueble/?v=… es una ficha; /inmueble/ no.
    assert es_ficha_de_inmueble(f"{BASE}/inmueble/?v=10756-31064328")
    assert not es_ficha_de_inmueble(f"{BASE}/inmueble/")
    assert not es_ficha_de_inmueble(f"{BASE}/blog/?p=1234")
    assert not es_ficha_de_inmueble(f"{BASE}/inmuebles/?pagina=12")  # un listado paginado
    # La forma de ficha de algunos programas de inmobiliarias, sin ruta de inmueble.
    assert es_ficha_de_inmueble(f"{BASE}/es/casa-chalet-con-piscina-es1234567.html")
    assert not es_ficha_de_inmueble(f"{BASE}/es/apartamentos-en-venta-1-1.html")  # un listado


def test_sub_sitemap_de_inmuebles_con_el_numero_en_la_consulta():
    cuerpo = urlset(*[(f"/inmueble/?v=1075{i}-3106432{i}", None) for i in range(8)])
    cartera = leer_cartera(None, [sub(f"{BASE}/sitemap-inmuebles.xml", cuerpo)], [f"{BASE}/sitemap-inmuebles.xml"], HOY)
    assert cartera.inmuebles == 8


def test_sub_sitemaps_de_inmuebles():
    assert es_subsitemap_de_inmuebles(f"{BASE}/property-sitemap.xml")
    assert es_subsitemap_de_inmuebles(f"{BASE}/sitemap-posttype-realty.1.xml")
    assert es_subsitemap_de_inmuebles(f"{BASE}/wp-sitemap-posts-property-1.xml")
    assert not es_subsitemap_de_inmuebles(f"{BASE}/property_city-sitemap.xml")  # taxonomía
    assert not es_subsitemap_de_inmuebles(f"{BASE}/wp-sitemap-taxonomies-property_type-1.xml")
    assert not es_subsitemap_de_inmuebles(f"{BASE}/houzez_agent-sitemap.xml")
    assert not es_subsitemap_de_inmuebles(f"{BASE}/post-sitemap.xml")


def test_loc_con_cdata():
    cuerpo = b"<urlset><url><loc><![CDATA[https://x.es/inmueble/a-123/]]></loc><lastmod>2026-11-30</lastmod></url></urlset>"
    assert urls_con_fecha(cuerpo) == [("https://x.es/inmueble/a-123/", HOY.replace(month=11, day=30))]


# --- la cartera ---------------------------------------------------------------------------

def test_cartera_cuenta_cada_idioma_una_vez():
    espanol = fichas(60, ruta="/es/inmueble/piso-{i}-ref{i}00/")
    ingles = fichas(60, ruta="/en/property/flat-{i}-ref{i}00/")
    sitemap = PaginaGuardada("sitemap", f"{BASE}/sitemap.xml", 200, urlset(*espanol, *ingles).encode(), {})
    cartera = leer_cartera(sitemap, [], [], HOY)
    assert cartera.inmuebles == 60 and cartera.completa


def test_cartera_de_un_sub_sitemap_de_inmuebles():
    # En un sub-sitemap de inmuebles todo son fichas (aunque no lleven número), menos el listado.
    cuerpo = urlset(("/property/", None), *[(f"/property/chalet-{c}/", "2026-12-01") for c in "abcdefghij"])
    principal = PaginaGuardada("sitemap", f"{BASE}/sitemap.xml", 200, indice(("/property-sitemap.xml", None),
                                                                             ("/property-sitemap2.xml", None)).encode(), {})
    cartera = leer_cartera(principal, [sub(f"{BASE}/property-sitemap.xml", cuerpo)],
                           [f"{BASE}/property-sitemap.xml", f"{BASE}/property-sitemap2.xml"], HOY)
    assert (cartera.inmuebles, cartera.completa) == (10, False)  # el segundo sub-sitemap no se leyó
    # Leído tras una redirección (http → https): cuenta como leído.
    http = PaginaGuardada("sitemap", "http://bar-ejemplo.es/sitemap.xml", 200,
                          indice(("/property-sitemap.xml", None)).encode(), {})
    completa = leer_cartera(http, [sub(f"{BASE}/property-sitemap.xml", cuerpo)],
                            ["http://bar-ejemplo.es/property-sitemap.xml"], HOY)
    assert completa.completa


def test_cartera_recientes_y_fechas_que_no_sirven():
    def cartera(entradas):
        sitemap = PaginaGuardada("sitemap", f"{BASE}/sitemap.xml", 200, urlset(*entradas).encode(), {})
        return leer_cartera(sitemap, [], [], HOY)

    normal = cartera(fichas(40) + fichas(6, "2026-11-20", "/inmueble/nuevo-{i}-ref{i}99/"))
    assert (normal.inmuebles, normal.recientes) == (46, 6)
    misma_fecha = cartera(fichas(30, "2026-08-01"))
    assert misma_fecha.recientes is None and "misma fecha" in misma_fecha.motivo_fechas
    regenerado = cartera(fichas(25, "2026-12-03") + fichas(2, "2026-12-02", "/inmueble/otro-{i}-ref{i}77/"))
    assert regenerado.recientes is None and "fecha del día" in regenerado.motivo_fechas
    sin_fechas = cartera(fichas(10, None))
    assert sin_fechas.recientes is None and "no traen fecha" in sin_fechas.motivo_fechas


# --- señales -----------------------------------------------------------------------------

def test_cartera_grande():
    grande = senal("CARTERA_GRANDE", contexto(sitemap=urlset(*fichas(55))))
    assert (grande.valor, grande.evidencia) == (True, "55 inmuebles en el sitemap (mínimo: 50)")
    pequena = senal("CARTERA_GRANDE", contexto(sitemap=urlset(*fichas(12))))
    assert (pequena.valor, pequena.confianza) == (False, "alta")
    assert senal("CARTERA_GRANDE", contexto(sitemap=urlset(("/contacto/", None)))).valor is None
    assert senal("CARTERA_GRANDE", contexto()).valor is None  # sin sitemap


def test_cartera_pequena_con_sub_sitemaps_sin_leer_es_desconocida():
    ctx = contexto(sitemap=indice(("/property-sitemap.xml", None), ("/property-sitemap2.xml", None)),
                   subsitemaps=[(f"{BASE}/property-sitemap.xml", urlset(*fichas(20)))])
    o = senal("CARTERA_GRANDE", ctx)
    assert o.valor is None and "al menos 20" in o.evidencia


def test_cartera_activa():
    activa = senal("CARTERA_ACTIVA", contexto(sitemap=urlset(*fichas(30), *fichas(5, "2026-11-25", "/inmueble/n-{i}-r{i}55/"))))
    assert (activa.valor, activa.confianza) == (True, "media")
    assert activa.evidencia == "5 de 35 inmuebles con cambios en los últimos 30 días (mínimo: 5)"
    parada = senal("CARTERA_ACTIVA", contexto(sitemap=urlset(*fichas(30), ("/inmueble/x-ref1999/", "2026-07-01"))))
    assert parada.valor is False


def test_capta_propietarios():
    menu = '<html><body><nav><a href="/comprar/">Comprar</a><a href="/vende-tu-casa/">Vende tu casa</a></nav></body></html>'
    o = senal("CAPTA_PROPIETARIOS", contexto(menu))
    assert (o.valor, o.confianza, o.url_origen) == (True, "alta", f"{BASE}/vende-tu-casa/")
    por_ruta = '<html><body><a href="/es/valoracion-gratuita/">Pide la tuya</a></body></html>'
    assert senal("CAPTA_PROPIETARIOS", contexto(por_ruta)).valor is True
    vendido = '<html><body><a href="/inmueble/x-123/">Vendido</a><a href="/blog/como-vender-tu-casa/">Blog</a></body></html>'
    assert senal("CAPTA_PROPIETARIOS", contexto(vendido)).valor is False


def test_capta_propietarios_en_el_sitemap_y_enlace_de_serie():
    sitemap = urlset(("/quiero-vender/", None))
    assert senal("CAPTA_PROPIETARIOS", contexto(sitemap=sitemap)).evidencia == "página /quiero-vender/ en el sitemap"
    de_serie = '<html><body><a href="/publicainmueble.php">Publica tu inmueble</a></body></html>'
    o = senal("CAPTA_PROPIETARIOS", contexto(de_serie))
    assert (o.valor, o.confianza) == (True, "baja")  # lo trae el programa de la web: no cuenta


def test_tour_virtual_cuenta_como_video():
    tour = '<html><body><iframe src="https://my.matterport.com/show/?m=abc"></iframe></body></html>'
    o = senal("SIN_VIDEO", contexto(tour))
    assert o.valor is False and "tour virtual" in o.evidencia


# --- el perfil abre el sub-sitemap de inmuebles -----------------------------------------------

@respx.mock
def test_perfil_abre_el_de_inmuebles_aunque_ya_haya_300_paginas():
    from test_perfil import indice as indice_perfil, perfilar, urlset as urlset_perfil, web_normal

    web_normal(respx.mock)
    # El índice trae las URLs con CDATA, como algunos programas de webs inmobiliarias.
    subs = [f"{BASE}/post-sitemap.xml", f"{BASE}/page-sitemap.xml", f"{BASE}/property-sitemap.xml"]
    cuerpo = indice_perfil(*[f"<![CDATA[{u}]]>" for u in subs])
    respx.get(f"{BASE}/sitemap.xml").respond(200, content=cuerpo)
    rutas = {u: respx.get(u).respond(200, content=urlset_perfil(300)) for u in subs}
    respx.get(url__startswith=f"{BASE}/p").respond(404)  # las fichas que intenta leer después
    r = perfilar(con_gtm=False)
    assert [p.url for p in r.paginas if p.tipo == "subsitemap"] == [f"{BASE}/post-sitemap.xml",
                                                                    f"{BASE}/property-sitemap.xml"]
    assert not rutas[f"{BASE}/page-sitemap.xml"].called


# --- fichas de inmueble (ampliación 18) ----------------------------------------------------------

DESCRIPCION = "Piso luminoso y reformado, con terraza, ascensor y plaza de garaje, cerca de todo. " * 20


def ficha_html(precio="245.000 €", fotos=12, video="", descripcion=DESCRIPCION):
    imagenes = "".join(f'<img src="/fotos/casa-{i}-800x600.jpg"><img src="/fotos/casa-{i}-150x150.jpg">'
                       for i in range(fotos))
    return (f'<html><body><nav>Desde 90.000 €</nav><img src="/img/logo.png"><h1>Piso en el centro</h1>'
            f'<p class="precio">{precio}</p>{imagenes}{video}<p>{descripcion}</p>'
            f'<aside>Similar: 1.200.000 €</aside></body></html>')


def con_fichas(*htmls):
    ctx = contexto()
    ctx.inmuebles = [PaginaGuardada("inmueble", f"{BASE}/inmueble/piso-{i}-ref{i}00/", 200, h.encode(), {})
                     for i, h in enumerate(htmls)]
    return ctx


def test_precio_de_la_ficha():
    from radar.cartera import precio_de_ficha

    assert precio_de_ficha("", "Piso en el centro 245.000 € 3 hab.") == 245000
    assert precio_de_ficha("", "Chalet € 1,250,000") == 1250000
    assert precio_de_ficha("", "Ático 389.500,00 EUR") == 389500
    assert precio_de_ficha('<script type="application/ld+json">{"offers": {"price": "512000"}}</script>', "") == 512000
    assert precio_de_ficha("", "Consultar precio") is None
    assert precio_de_ficha("", "Piso 3 hab. 120 m2 245.000 €") == 245000  # no 2.245.000


def test_fotos_y_video_de_la_ficha():
    from radar.cartera import fotos_de_ficha, video_de_ficha

    assert fotos_de_ficha(ficha_html(fotos=12)) == 12  # cada foto en dos tamaños cuenta una vez; el logo no
    assert video_de_ficha('<iframe src="https://www.youtube.com/embed/abc">') == "youtube.com/embed"
    assert video_de_ficha('<iframe src="https://my.matterport.com/show/?m=1">') == "my.matterport.com/show"
    assert video_de_ficha("<p>sin vídeo</p>") is None


def test_cartera_premium():
    caro = senal("CARTERA_PREMIUM", con_fichas(ficha_html("520.000 €"), ficha_html("450.000 €"), ficha_html("950 €/mes")))
    assert (caro.valor, caro.confianza) == (True, "alta")
    assert caro.evidencia == "precio medio de 2 inmuebles en venta: 485.000 € (desde 350.000 €)"  # el alquiler no cuenta
    normal = senal("CARTERA_PREMIUM", con_fichas(ficha_html("245.000 €"), ficha_html("180.000 €")))
    assert normal.valor is False  # el precio del menú (90.000) y el de «similares» (1.200.000) no cuentan
    justo = senal("CARTERA_PREMIUM", con_fichas(ficha_html("380.000 €"), ficha_html("320.000 €")))
    assert justo.valor is True  # media 350.000 €: desde el 2026-12-10 cuenta como cara
    assert senal("CARTERA_PREMIUM", contexto()).valor is None  # sin fichas leídas


def test_pocas_fotos_y_sin_video():
    pocas = senal("POCAS_FOTOS", con_fichas(ficha_html(fotos=4), ficha_html(fotos=6)))
    assert (pocas.valor, pocas.confianza, pocas.evidencia) == (True, "media", "5 fotos de media en 2 inmuebles (mínimo: 10)")
    assert senal("POCAS_FOTOS", con_fichas(ficha_html(fotos=15))).valor is False
    assert senal("POCAS_FOTOS", con_fichas(ficha_html(fotos=0))).valor is None  # galería con JavaScript
    # Fichas casi sin texto en el HTML (se pintan con JavaScript): sus pocas fotos no cuentan…
    pintadas = senal("POCAS_FOTOS", con_fichas(ficha_html(fotos=4, descripcion=""), ficha_html(fotos=3, descripcion="")))
    assert pintadas.valor is None and "JavaScript" in pintadas.evidencia
    # …pero sus muchas fotos, sí.
    assert senal("POCAS_FOTOS", con_fichas(ficha_html(fotos=14, descripcion=""))).valor is False
    sin = senal("INMUEBLES_SIN_VIDEO", con_fichas(ficha_html(), ficha_html()))
    assert (sin.valor, sin.evidencia) == (True, "ninguno de los 2 inmuebles leídos tiene vídeo ni tour virtual")
    tour = '<iframe src="https://kuula.co/share/abc"></iframe>'
    assert senal("INMUEBLES_SIN_VIDEO", con_fichas(ficha_html(), ficha_html(video=tour))).valor is False


@respx.mock
def test_perfil_lee_las_3_fichas_mas_recientes():
    from test_perfil import perfilar, web_normal

    web_normal(respx.mock, robots="User-agent: *\nDisallow: /inmueble/privado-\n")
    entradas = [(f"/inmueble/piso-{i}-ref{i}00/", f"2026-11-{10 + i}") for i in range(5)]
    entradas.append(("/inmueble/privado-9-ref900/", "2026-12-01"))  # la más reciente, pero prohibida
    respx.get(f"{BASE}/sitemap.xml").respond(200, content=urlset(*entradas).encode())
    rutas = {r: respx.get(f"{BASE}{r}").respond(200, content=ficha_html().encode(), headers={"content-type": "text/html"})
             for r, _ in entradas}
    r = perfilar(con_gtm=False)
    leidas = [p.url for p in r.paginas if p.tipo == "inmueble"]
    assert leidas == [f"{BASE}/inmueble/piso-{i}-ref{i}00/" for i in (4, 3, 2)]
    assert not rutas["/inmueble/privado-9-ref900/"].called
