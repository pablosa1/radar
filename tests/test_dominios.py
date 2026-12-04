import pytest

from radar.dominios import es_subdominio_de, normalizar_dominio, plataforma_de


@pytest.mark.parametrize(
    "entrada, esperado",
    [
        ("https://www.bar-ejemplo.es/carta?x=1", "bar-ejemplo.es"),
        ("bar-ejemplo.es", "bar-ejemplo.es"),
        ("www.bar-ejemplo.es", "bar-ejemplo.es"),
        ("HTTPS://WWW.Bar-Ejemplo.ES/", "bar-ejemplo.es"),
        ("http://bar-ejemplo.es:8080/ruta#ancla", "bar-ejemplo.es"),
        ("  bar-ejemplo.es/  ", "bar-ejemplo.es"),
        ("bar-ejemplo.es.", "bar-ejemplo.es"),
        ("tienda.bar-ejemplo.es", "tienda.bar-ejemplo.es"),
        ("usuario.wixsite.com/bar", "usuario.wixsite.com"),
        ("https://cañabar.es", "cañabar.es"),
        ("ejemplo.com.es", "ejemplo.com.es"),
        ("xn--caabar-xwa.es", "cañabar.es"),  # punycode → misma forma que en Unicode
        ("bar-ejemplo.es/carta del día", "bar-ejemplo.es"),  # espacios en la ruta
        ("https://bar-ejemplo.es/promo@2026", "bar-ejemplo.es"),  # @ en la ruta
    ],
)
def test_normaliza(entrada, esperado):
    assert normalizar_dominio(entrada) == esperado


@pytest.mark.parametrize(
    "entrada",
    ["", None, "   ", "no tiene", "-", "N/A", "info@bar-ejemplo.es", "192.168.1.1",
     "http://", "localhost", "bar_ejemplo.es", "-bar.es", "bar.e"],
)
def test_rechaza_lo_que_no_es_web(entrada):
    assert normalizar_dominio(entrada) is None


def test_subdominio():
    assert es_subdominio_de("bar.es", "bar.es")
    assert es_subdominio_de("tienda.bar.es", "bar.es")
    assert not es_subdominio_de("otrobar.es", "bar.es")


def test_plataformas():
    assert plataforma_de("instagram.com") == "instagram.com"
    assert plataforma_de("es-es.facebook.com") == "facebook.com"
    assert plataforma_de("sites.google.com") == "google.com"
    assert plataforma_de("bar-ejemplo.es") is None
    assert plataforma_de("noinstagram.com") is None
