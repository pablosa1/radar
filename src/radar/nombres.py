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
    return frozenset(sin_tildes(n) for n in _datos()["hombre"] + _datos()["mujer"] + _datos().get("extranjeros", []))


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


_ABREVIATURAS = re.compile(r"(?<!\w)(?:M\.?ª|Fco\.)(?=\s|$)", re.IGNORECASE)
_ABREVIADO = {"mª": "María", "fco": "Francisco"}


def _unidades(palabras: list[str]) -> list[str] | None:
    """Cada partícula va con la palabra que la sigue: [de, la, Cruz, Juan] → ["de la Cruz", "Juan"]."""
    unidades, actual = [], []
    for p in palabras:
        actual.append(p)
        if p not in _particulas():
            unidades.append(" ".join(actual))
            actual = []
    return None if actual else unidades


def _palabras_validas(unidades: list[str]) -> bool:
    for unidad in unidades:
        palabra = unidad.split()[-1]
        if not _PALABRA.match(palabra) or sin_tildes(palabra).strip(".") in _palabras_empresa():
            return False
    return True


def nombre_desde_registro(texto: str, *, exigir_nombre_de_pila: bool = False) -> Nombre | None:
    """Nombre escrito como en el BORME y otros registros, con los apellidos delante:
    "GARCÍA LÓPEZ JUAN CARLOS" o "García López, Juan Carlos" → Juan Carlos García López.

    Sin coma, el nombre de pila empieza en la tercera palabra (dos apellidos), o en la segunda si
    la tercera no es un nombre de pila y la segunda sí. Con `exigir_nombre_de_pila` (datos que pueden
    no ser una persona, como una columna de un CSV) el nombre de pila tiene que estar en la lista.
    """
    texto = _limpiar(texto)
    if texto is None:
        return None
    if "," in texto:
        apellidos_txt, _coma, nombre_txt = texto.partition(",")
        return _construir(_unidades(apellidos_txt.split()), _unidades(nombre_txt.replace(",", " ").split()),
                          exigir_nombre_de_pila)
    unidades = _unidades(texto.split())
    if not unidades or len(unidades) < 2:
        return None
    corte = 1
    if len(unidades) >= 3:
        corte = 1 if (not es_nombre_de_pila(unidades[2].split()[0]) and es_nombre_de_pila(unidades[1])) else 2
    return _construir(unidades[:corte], unidades[corte:], exigir_nombre_de_pila)


def nombre_borme(texto: str, slug: str | None) -> Nombre | None:
    """Nombre de un cargo del BORME según LibreBOR. El slug lleva siempre los apellidos delante
    ("corredor-sierra-beatriz"); si el nombre viene en orden normal ("Beatriz Corredor Sierra"),
    comparándolos se sabe exactamente dónde acaba el nombre de pila. Si no, como en el registro."""
    limpio = _limpiar(texto)
    if limpio is None or "," in limpio:
        return nombre_desde_registro(texto)
    palabras = limpio.split()
    normalizadas = [para_email(p) for p in palabras]
    trozos = [t for t in (slug or "").lower().split("-") if t]
    if trozos and normalizadas != trozos and len(trozos) == len(normalizadas):
        for k in range(1, len(palabras)):
            if normalizadas[:k] == trozos[-k:] and normalizadas[k:] == trozos[:-k]:
                return _construir(_unidades(palabras[k:]), _unidades(palabras[:k]), False)
    # Sin slug que lo aclare: si el propio nombre no deja duda ("CARLOS MARIA LOPEZ CASAS" empieza por un
    # nombre de pila y acaba en un apellido), en ese orden; si no, como en el registro, salvo que así el
    # nombre de pila no lo sea y al revés sí.
    registro = nombre_desde_registro(limpio)
    orden = orden_natural(limpio)
    if orden is True:
        return _natural(limpio) or registro
    if orden is False:
        return registro or analizar_nombre(limpio)
    if registro is not None and es_nombre_de_pila(registro.nombre.split()[0]):
        return registro
    return analizar_nombre(limpio) or registro


def orden_natural(texto: str) -> bool | None:
    """True si el nombre va claramente en orden normal ("JOSE MELLADO GONZALEZ": empieza por un nombre de
    pila y no acaba en otro), False si va claramente como en el registro ("IZQUIERDO SANCHEZ JOSE JUAN"),
    None si no se sabe ("MARTIN GARCIA JOSE", "JOSE MARTIN")."""
    limpio = _limpiar(texto)
    unidades = _unidades(limpio.split()) if limpio and "," not in limpio else None
    if not unidades or len(unidades) < 2:
        return None
    primero = es_nombre_de_pila(unidades[0].split()[-1])
    ultimo = es_nombre_de_pila(unidades[-1].split()[-1])
    if primero != ultimo:
        return primero
    return None


def orden_de_nombres(textos) -> str | None:
    """"natural" o "registro": cómo escribe los nombres un documento del BORME, por mayoría de los que no
    dejan duda (cada Registro Mercantil lo hace a su manera). None si empatan o no hay ninguno claro."""
    votos = [orden_natural(t) for t in textos]
    naturales, registro = votos.count(True), votos.count(False)
    if naturales != registro:
        return "natural" if naturales > registro else "registro"
    return None


def nombre_borme_en_orden(texto: str, orden: str | None) -> Nombre | None:
    """Nombre de un cargo leído en un documento del BORME. Si el propio nombre deja claro su orden, ese;
    si no, el del documento (`orden_de_nombres`)."""
    propio = orden_natural(texto)
    if propio is not None:
        orden = "natural" if propio else "registro"
    if orden == "registro":
        return nombre_desde_registro(texto)
    if orden == "natural":
        limpio = _limpiar(texto)
        if limpio is None or "," in limpio:
            return nombre_desde_registro(texto)
        return _natural(limpio, exigir_nombre_de_pila=False)
    return nombre_borme(texto, None)


def _natural(limpio: str, *, exigir_nombre_de_pila: bool = True) -> Nombre | None:
    """Nombre en orden normal tal como lo escribe un registro: con 4 partes, dos nombres y dos apellidos
    ("ENCARNACION CRUZ GRIMA AZORIN", "MARIA DE LOS ANGELES GARCIA LOPEZ"); si no, como cualquier nombre.
    Sin `exigir_nombre_de_pila`, un nombre de pila que no está en la lista también vale: el primero es el
    nombre y el resto, los apellidos."""
    unidades = _unidades(limpio.split())
    if unidades and len(unidades) == 4 and (not exigir_nombre_de_pila or es_nombre_de_pila(unidades[0])):
        return _construir(unidades[2:], unidades[:2], False)
    nombre = analizar_nombre(limpio)
    if nombre is None and not exigir_nombre_de_pila and unidades and 2 <= len(unidades) <= 3:
        nombre = _construir(unidades[1:], unidades[:1], False)
    return nombre


def nombre_de_partes(nombre_pila: str | None, apellidos: str | None) -> Nombre | None:
    """Nombre de pila y apellidos que ya vienen separados (Hunter: first_name y last_name)."""
    partes = []
    for texto in (nombre_pila or "", apellidos or ""):
        limpio = _limpiar(texto)
        if limpio and limpio == limpio.lower():  # "ciaran" → "Ciaran"
            limpio = _capitalizar(limpio)
        partes.append(limpio)
    if not partes[0] or not partes[1]:
        return None
    return _construir(_unidades(partes[1].split()), _unidades(partes[0].split()), False)


def _limpiar(texto: str) -> str | None:
    """Sin espacios de más, con "Mª" y "Fco." desarrollados y en mayúscula inicial si venía todo en mayúsculas.
    None si no puede ser el nombre de una persona (números, un email, una razón social)."""
    texto = " ".join(texto.split()).strip(" .;:()\"'«»")  # split() también parte por espacios duros
    if not texto or any(c.isdigit() for c in texto) or "@" in texto or es_razon_social(texto):
        return None
    letras = [c for c in _ABREVIATURAS.sub("", texto) if c.isalpha()]
    mayusculas = bool(letras) and all(c.isupper() for c in letras)
    texto = _ABREVIATURAS.sub(lambda m: _ABREVIADO[m.group(0).lower().replace(".", "")], texto)
    return _capitalizar(texto) if mayusculas else texto


def _construir(apellidos: list[str] | None, nombre: list[str] | None, exigir_nombre_de_pila: bool) -> Nombre | None:
    if not apellidos or not nombre:
        return None
    if not 2 <= len(apellidos) + len(nombre) <= 6 or len(apellidos) > 3 or not _palabras_validas(apellidos + nombre):
        return None
    if nombre[0].split()[0] in _particulas():
        return None
    if exigir_nombre_de_pila and not es_nombre_de_pila(nombre[0].split()[0]):
        return None
    nombre_pila = " ".join(nombre)
    return Nombre(f"{nombre_pila} {' '.join(apellidos)}", nombre_pila, apellidos[0], " ".join(apellidos[1:]) or None)


def nombre_de_persona(texto: str) -> Nombre | None:
    """Nombre escrito por una persona (una columna de un CSV): en orden normal ("Juan García López")
    o como en los registros ("GARCÍA LÓPEZ, JUAN"). None si no parece el nombre de una persona."""
    if "," in texto:
        return nombre_desde_registro(texto, exigir_nombre_de_pila=True)
    return analizar_nombre(texto) or nombre_desde_registro(texto, exigir_nombre_de_pila=True)


def misma_persona(a: Nombre, b: Nombre) -> bool:
    """"Juan García" y "Juan García López" son la misma persona; "Juan García Ruiz" y "Juan García López", no."""
    if sin_tildes(a.nombre) != sin_tildes(b.nombre) or sin_tildes(a.apellido1) != sin_tildes(b.apellido1):
        return False
    return not a.apellido2 or not b.apellido2 or sin_tildes(a.apellido2) == sin_tildes(b.apellido2)


def para_email(texto: str) -> str:
    """"de la Cruz" → "delacruz"; "Núñez-Pérez" → "nunezperez"."""
    return re.sub(r"[^a-z0-9]", "", sin_tildes(texto))


def partes_del_nombre(nombre: Nombre) -> list[str]:
    """Palabras del nombre de pila para un email, sin partículas: "María de los Ángeles" → [maria, angeles]."""
    return [para_email(p) for p in nombre.nombre.split() if p not in _particulas() and para_email(p)]
