import pytest

from radar.errores import ErrorRadar
from radar.exclusion import anadir, dominio_excluido, email_excluido, importar_csv

from conftest import FIXTURES


def test_anadir_normaliza_y_no_duplica(con):
    assert anadir(con, "dominio", "https://www.Bar.es/x", "pidió baja", "manual") is True
    assert anadir(con, "dominio", "bar.es", None, "manual") is False
    assert con.execute("SELECT valor FROM exclusiones").fetchall()[0][0] == "bar.es"


def test_valores_invalidos(con):
    with pytest.raises(ErrorRadar):
        anadir(con, "dominio", "no es dominio", None, "manual")
    with pytest.raises(ErrorRadar):
        anadir(con, "email", "sin-arroba", None, "manual")
    with pytest.raises(ErrorRadar):
        anadir(con, "telefono", "968000000", None, "manual")


def test_dominio_cubre_subdominios(con):
    anadir(con, "dominio", "bar.es", None, "manual")
    assert dominio_excluido(con, "bar.es")
    assert dominio_excluido(con, "tienda.bar.es")
    assert not dominio_excluido(con, "otrobar.es")


def test_exclusion_punycode_cubre_la_forma_unicode(con):
    anadir(con, "dominio", "xn--caabar-xwa.es", None, "manual")
    assert dominio_excluido(con, "cañabar.es")


def test_email_excluido_por_si_mismo_o_por_dominio(con):
    anadir(con, "email", "Ana@Uno.es", None, "manual")
    anadir(con, "dominio", "dos.es", None, "manual")
    assert email_excluido(con, "ana@uno.es")
    assert not email_excluido(con, "luis@uno.es")
    assert email_excluido(con, "cualquiera@dos.es")


def test_importar_csv_informa_invalidas(con):
    r = importar_csv(con, FIXTURES / "exclusiones_ejemplo.csv")
    assert r.nuevas == 2
    assert r.repetidas == 0
    assert len(r.invalidas) == 2
    assert dominio_excluido(con, "cerveceria-ejemplo.es")
    assert email_excluido(con, "persona@ejemplo.es")
    r = importar_csv(con, FIXTURES / "exclusiones_ejemplo.csv")
    assert (r.nuevas, r.repetidas) == (0, 2)
