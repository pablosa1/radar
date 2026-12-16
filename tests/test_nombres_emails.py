"""Nombres españoles y formatos de email: compuestos, partículas, tildes, "ñ" y ofuscaciones."""

import pytest

from radar import emails as em
from radar.nombres import analizar_nombre, es_razon_social, para_email


@pytest.mark.parametrize("texto, nombre, apellido1, apellido2", [
    ("María José García López", "María José", "García", "López"),
    ("José Luis Rodríguez Zapatero", "José Luis", "Rodríguez", "Zapatero"),
    ("Juan de la Cruz", "Juan", "de la Cruz", None),
    ("Juan de la Cruz Martínez", "Juan", "de la Cruz", "Martínez"),
    ("María de los Ángeles Pérez Ruiz", "María de los Ángeles", "Pérez", "Ruiz"),
    ("María del Carmen Núñez", "María del Carmen", "Núñez", None),
    ("Pedro Sánchez Pérez-Castejón", "Pedro", "Sánchez", "Pérez-Castejón"),
    ("Íñigo Ibáñez", "Íñigo", "Ibáñez", None),
    ("JUAN DE LA CRUZ MARTÍNEZ", "Juan", "de la Cruz", "Martínez"),  # avisos legales en mayúsculas
    ("Dña. Carmen Núñez Gil", "Carmen", "Núñez", "Gil"),
    ("Luis Miguel", "Luis", "Miguel", None),  # siempre queda al menos un apellido
    ("Ana Gil Ruiz", "Ana", "Gil", "Ruiz"),  # Gil es nombre y apellido: con 3 palabras, apellido
    ("Juan Martín Gil Ruiz", "Juan Martín", "Gil", "Ruiz"),
])
def test_separa_nombre_y_apellidos(texto, nombre, apellido1, apellido2):
    n = analizar_nombre(texto)
    assert (n.nombre, n.apellido1, n.apellido2) == (nombre, apellido1, apellido2)


@pytest.mark.parametrize("texto", [
    "Ana",  # una sola palabra
    "Restaurante El Sur",  # empresa
    "Bar Ejemplo S.L.",
    "Grupo Pérez Martínez",
    "Calle Mayor",  # no empieza por un nombre de pila
    "Juan García López Martínez Ruiz",  # demasiadas palabras
    "maría garcía",  # sin mayúsculas
    "Juan García 1998",
    "de la Cruz",
])
def test_no_son_personas(texto):
    assert analizar_nombre(texto) is None


def test_razon_social():
    assert es_razon_social("Bar Ejemplo, S.L.")
    assert es_razon_social("INMOBILIARIA EJEMPLO SLU")
    assert es_razon_social("Ejemplo S. Coop.")
    assert not es_razon_social("María García Mesa")  # "...sa" no es S.A.
    assert not es_razon_social("Juan Sanz")


def test_emails_sin_tildes_ni_particulas():
    assert para_email("de la Cruz") == "delacruz"
    assert para_email("Núñez-Pérez") == "nunezperez"
    assert para_email("Íñigo") == "inigo"


@pytest.mark.parametrize("formato, esperado", [
    ("nombre", "maria.jose"),
    ("nombre.apellido1", "maria.jose.garcia"),
    ("nombreapellido1", "mariajosegarcia"),
    ("inicial+apellido1", "mgarcia"),
    ("inicial.apellido1", "m.garcia"),
    ("nombre.inicial", "maria.jose.g"),
    ("nombre_apellido1", "maria_jose_garcia"),
    ("apellido1", "garcia"),
    ("nombre.apellido1.apellido2", "maria.jose.garcia.lopez"),
])
def test_formatos_con_nombre_compuesto(formato, esperado):
    assert em.local_para(formato, analizar_nombre("María José García López"), "punto") == esperado


def test_formatos_con_particulas():
    juan = analizar_nombre("Juan de la Cruz Martínez")
    assert em.local_para("nombre.apellido1", juan) == "juan.delacruz"
    assert em.local_para("inicial+apellido1", juan) == "jdelacruz"
    assert em.local_para("nombre.apellido1.apellido2", analizar_nombre("Juan de la Cruz")) is None


@pytest.mark.parametrize("email, formato", [
    ("mgarcia@bar.es", ("inicial+apellido1", "punto")),
    ("mariajose.garcia@bar.es", ("nombre.apellido1", "junto")),
    ("maria.garcia@bar.es", ("nombre.apellido1", "primero")),
    ("maria.jose@bar.es", ("nombre", "punto")),
    ("garcia@bar.es", ("apellido1", "punto")),
])
def test_aprende_el_formato(email, formato):
    assert em.aprender_formato(email, analizar_nombre("María José García López")) == formato


def test_email_de_otra_persona_no_ensena_formato():
    assert em.aprender_formato("pperez@bar.es", analizar_nombre("María José García López")) is None


def test_extrae_publicados_y_ofuscados():
    clave = 0x42
    cf = format(clave, "02x") + "".join(format(ord(c) ^ clave, "02x") for c in "reservas@bar.es")
    html = (f'<a href="mailto:Info@Bar.es?subject=Hola">escríbenos</a> mgarcia [arroba] bar.es '
            f'juan(at)bar(punto)es <span data-cfemail="{cf}">[email protected]</span> '
            '<img src="logo@2x.png"> 7f3a9b2c4d5e6f708192a3b4c5d6e7f8@sentry.wixpress.com ana@ejemplo.com')
    assert em.extraer_emails(html) == ["reservas@bar.es", "info@bar.es", "mgarcia@bar.es", "juan@bar.es"]


def _cifrar_js(email: str, alfabeto: str) -> str:
    ordenado = "".join(sorted(alfabeto))
    return "".join(alfabeto[ordenado.index(letra)] for letra in email)


def test_cifrado_js_identificador_radar_y_mailto_pegado():
    alfabeto = "qwertyuiopasdfghjklzxcvbnm1234567890@._-"
    cifrado = _cifrar_js("ana@casaluna.es", alfabeto)
    html = (f'<script>var a="{alfabeto}";var b=a.split("").sort().join("");var c="{cifrado}";'
            'var d="";for(var e=0;e<c.length;e++)d+=b.charAt(a.indexOf(c.charAt(e)));</script>')
    assert em.extraer_emails(html) == ["ana@casaluna.es"]
    # La web copia en la página el identificador de Radar con su email de contacto: no es de la empresa.
    html = '<p>Tu navegador: RadarBot/0.1 (+mailto:contacto@radar-ejemplo.es)</p><p>hola@casaluna.es</p>'
    assert em.extraer_emails(html) == ["hola@casaluna.es"]
    assert em.extraer_emails('<a href="mailto:mailto.pedro@gmail.com">Email</a>') == ["pedro@gmail.com"]


def test_ejemplos_de_formulario_no_son_emails():
    html = '<input placeholder="xxxxxx@xxxxxxx.es"> <p>ejemplo@gmail.com</p> <a href="mailto:hola@bar.es">'
    assert em.extraer_emails(html) == ["hola@bar.es"]


def test_genericos():
    assert em.es_generico("info@bar.es") and em.es_generico("info2@bar.es")
    assert not em.es_generico("mgarcia@bar.es")
    assert em.mejor_generico(["reservas@bar.es", "info@bar.es", "hola@bar.es"]) == "hola@bar.es"
    assert em.mejor_generico(["noreply@bar.es", "lopd@bar.es"]) is None
