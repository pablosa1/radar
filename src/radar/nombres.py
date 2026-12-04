"""Nombres españoles (docs/03_decisores_y_emails.md).

- Un nombre válido tiene de 2 a 4 palabras con mayúscula inicial (sin contar partículas), empieza
  por un nombre de pila de la lista (`datos/nombres.yaml`) y no lleva palabras de empresa.
- "María José García López" → nombre "María José", apellido1 "García", apellido2 "López".
- Las partículas van con el apellido: "Juan de la Cruz" → apellido1 "de la Cruz".
- Para los emails se quitan tildes, espacios y partículas pegadas: "de la Cruz" → "delacruz".
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from importlib import resources

import yaml

_PALABRA = re.compile(r"^[A-ZÁÉÍÓÚÑÜÇÀÈÒÏ][a-záéíóúñüçàèòï·'’-]*(?:-[A-ZÁÉÍÓÚÑÜÇ][a-záéíóúñüçàèòï·'’]+)?$")
_TRATAMIENTOS = re.compile(r"^(?:d\.|dña\.|dª\.?|d\.ª|don|doña|sr\.|sra\.|srta\.)\s+", re.IGNORECASE)


@cache
def _datos() -> dict:
    archivo = resources.files("radar") / "datos" / "nombres.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


@cache
def nombres_de_pila() -> frozenset[str]:
    return frozenset(sin_tildes(n) for n in _datos()["hombre"] + _datos()["mujer"])


@cache
def _particulas() -> frozenset[str]:
    return frozenset(_datos()["particulas"])


@cache
def _tambien_apellidos() -> frozenset[str]:
    return frozenset(sin_tildes(n) for n in _datos()["tambien_apellidos"])


@cache
def _palabras_empresa() -> frozenset[str]:
    return frozenset(sin_tildes(p).strip(".") for p in _datos()["palabras_empresa"])


def es_nombre_de_pila(palabra: str) -> bool:
    return sin_tildes(palabra) in nombres_de_pila()


def es_razon_social(texto: str) -> bool:
    """"Bar Ejemplo, S.L." sí; "María García" no."""
    return _FORMA_SOCIETARIA().search(texto.strip().rstrip(";").upper()) is not None


@cache
def _FORMA_SOCIETARIA() -> re.Pattern:
    # "S.L.U." → S\.?\s*L\.?\s*U\.? ; vale escrita con o sin puntos y espacios.
    nucleos = {tuple(re.findall(r"[A-Z]+", f.upper())) for f in _datos()["formas_societarias"]}
    alternativas = [r"\.?\s*".join(map(re.escape, n)) + r"\.?" for n in sorted(nucleos, key=len, reverse=True)]
    return re.compile(rf"\S[\s,]+(?:{'|'.join(alternativas)})\s*$")


def _capitalizar(texto: str) -> str:
    """"JUAN DE LA CRUZ" → "Juan de la Cruz" (los avisos legales suelen ir en mayúsculas)."""
    palabras = []
    for palabra in texto.split():
        minuscula = palabra.lower()
        if minuscula in _particulas():
            palabras.append(minuscula)
        else:
            palabras.append("-".join(p[:1].upper() + p[1:] for p in minuscula.split("-")))
    return " ".join(palabras)


@dataclass(frozen=True)
class Nombre:
    completo: str  # como se muestra, con tildes
    nombre: str  # nombre de pila, quizá compuesto
    apellido1: str
    apellido2: str | None = None

    @property
    def clave(self) -> str:
        """Para reconocer a la misma persona escrita de dos formas."""
        return sin_tildes(self.completo)


def analizar_nombre(texto: str) -> Nombre | None:
    """Devuelve el nombre separado, o None si no parece el nombre de una persona."""
    texto = " ".join(texto.replace(" ", " ").split()).strip(" .,;:()\"'«»")
    texto = _TRATAMIENTOS.sub("", texto)
    if not texto or any(c.isdigit() for c in texto) or "@" in texto:
        return None
    letras = [c for c in texto if c.isalpha()]
    if letras and all(c.isupper() for c in letras):
        texto = _capitalizar(texto)
    palabras = texto.split()
    particulas = _particulas()
    if not palabras or palabras[0].lower() in particulas or palabras[-1].lower() in particulas:
        return None
    reales = [p for p in palabras if p not in particulas]
    if not 2 <= len(reales) <= 4:
        return None
    for p in palabras:
        if p in particulas:
            continue
        if not _PALABRA.match(p) or sin_tildes(p).strip(".") in _palabras_empresa():
            return None
    if not es_nombre_de_pila(palabras[0]):
        return None

    # Nombre de pila: el primero y, si siguen más nombres (con partículas en medio, como
    # "María de los Ángeles"), también, siempre que quede al menos un apellido.
    fin = 1
    i = 1
    while i < len(palabras):
        j = i
        while j < len(palabras) and palabras[j] in particulas:
            j += 1
        ambiguo = sin_tildes(palabras[j]) in _tambien_apellidos() if j < len(palabras) else False
        if (j < len(palabras) - 1 and es_nombre_de_pila(palabras[j]) and (j - i) <= 2
                and (not ambiguo or len(palabras) - (j + 1) >= 2)):
            fin = i = j + 1
            continue
        break
    nombre = " ".join(palabras[:fin])

    # Apellidos: cada partícula se une a la palabra que la sigue.
    apellidos, actual = [], []
    for p in palabras[fin:]:
        actual.append(p)
        if p not in particulas:
            apellidos.append(" ".join(actual))
            actual = []
    if not apellidos:
        return None
    apellido2 = " ".join(apellidos[1:]) or None
    return Nombre(texto, nombre, apellidos[0], apellido2)


def para_email(texto: str) -> str:
    """"de la Cruz" → "delacruz"; "Núñez-Pérez" → "nunezperez"."""
    return re.sub(r"[^a-z0-9]", "", sin_tildes(texto))


def partes_del_nombre(nombre: Nombre) -> list[str]:
    """Palabras del nombre de pila para un email, sin partículas: "María de los Ángeles" → [maria, angeles]."""
    return [para_email(p) for p in nombre.nombre.split() if p not in _particulas() and para_email(p)]
