"""Cifras listas para la plantilla: dato_1 y dato_2 (docs/06, ampliación 17)."""

from radar.datos_email import datos_para_email, frase
from radar.puntuacion import Empresa, Puntuacion, Senal

FICHA = {
    "pesos": {"SIN_VIDEO": 2, "WHATSAPP_CONTACTO": 1, "BLOG_STALE": 1},
    "plantillas": [{"id": "cartera_sin_video", "nombre": "x", "senales": ["CARTERA_GRANDE"],
                    "alguna": [["INMUEBLES_SIN_VIDEO", "SIN_VIDEO"]]}],
}


def senal(id_senal, valor=True, evidencia=None, confianza="alta"):
    return Senal(id_senal, id_senal, valor, evidencia, None, confianza)


def puntuacion(*senales, plantilla="", principal=None):
    empresa = Empresa(1, {}, False, senales={s.id: s for s in senales})
    return Puntuacion(empresa, "A", "", plantilla=plantilla, senal_principal=principal)


def test_frases_de_cada_senal():
    assert frase("REDES_ABANDONADAS", True, "Instagram @x: última publicación el 1 de septiembre de 2026 (leído por la"
                 " extensión de Instagram el 2026-12-07)") == "última publicación en Instagram el 1 de septiembre de 2026"
    assert frase("CARTERA_GRANDE", True, "120 inmuebles en el sitemap (mínimo: 50)") == "120 inmuebles publicados"
    assert frase("CARTERA_GRANDE", True, "al menos 300 inmuebles en el sitemap") == "más de 300 inmuebles publicados"
    assert frase("BLOG_STALE", True, "última entrada: 2024-11-11 (límite: 180 días)") == \
        "blog sin entradas nuevas desde noviembre de 2024"
    assert frase("HIRING_ROLE", ["community manager"], "ficha mafix: …") == "busca community manager"
    assert frase("IG_AUDIENCIA", True, "2.300 seguidores frente a 900 de mediana · @x") == "2.300 seguidores en Instagram"
    assert frase("COPYRIGHT_ANTIGUO", True, "«© 2021»") == "el pie de su web dice © 2021"
    assert frase("CONTENIDO_POBRE", True, "contenido pobre") is None  # nunca se dice
    assert frase("CARTERA_PREMIUM", True, "sin el formato esperado") is None


def test_primero_las_senales_de_su_plantilla():
    r = puntuacion(senal("WHATSAPP_CONTACTO"), senal("SIN_VIDEO"),
                   senal("CARTERA_GRANDE", evidencia="120 inmuebles en el sitemap (mínimo: 50)"),
                   plantilla="cartera_sin_video")
    assert datos_para_email(r, FICHA) == ["120 inmuebles publicados", "ningún vídeo en su web"]


def test_despues_la_principal_y_el_resto_por_peso_sin_las_de_confianza_baja():
    blog = senal("BLOG_STALE", evidencia="última entrada: 2024-11-11 (límite: 180 días)")
    r = puntuacion(senal("WHATSAPP_CONTACTO"), senal("SIN_VIDEO", confianza="baja"), blog, principal=blog)
    assert datos_para_email(r, FICHA) == ["blog sin entradas nuevas desde noviembre de 2024", "atiende por WhatsApp"]
    assert datos_para_email(puntuacion(senal("SIN_VIDEO", valor=False)), FICHA) == []  # ausente: nada


def test_plantilla_de_anuncios_solo_con_imagenes():
    # Ampliación 7, a mano: la persona mira la Biblioteca de anuncios de Meta y lo anota en la ficha.
    from radar.config import cargar_ficha
    from radar.puntuacion import elegir_plantilla

    ficha = cargar_ficha("mafix")
    empresa = Empresa(1, {}, False, revisiones={"anuncios_activos": ("sí", "3 anuncios activos")})
    assert elegir_plantilla(empresa, ficha, "Sistema de captación", "A") == "captacion_anuncios_sin_video"
    empresa.revisiones["anuncios_con_video"] = ("sí", None)
    assert elegir_plantilla(empresa, ficha, "Sistema de captación", "A") != "captacion_anuncios_sin_video"
