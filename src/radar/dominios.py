"""Normalización de dominios.

`https://www.bar-ejemplo.es/carta?x=1` → `bar-ejemplo.es`
"""

import re
from functools import cache
from importlib import resources
from urllib.parse import urlsplit

import yaml

_ETIQUETA = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def normalizar_dominio(valor: str | None) -> str | None:
    """Devuelve el dominio en minúsculas, sin protocolo, `www.`, puerto, ruta ni parámetros.

    Devuelve None si el valor no es una web utilizable (vacío, texto libre, email, IP...).
    """
    if not valor:
        return None
    texto = valor.strip().lower()
    if "://" not in texto:
        texto = "http://" + texto
    # El host es lo que hay entre "://" y la primera "/", "?" o "#": la ruta puede tener cualquier cosa.
    autoridad = re.split(r"[/?#]", texto.split("://", 1)[1], maxsplit=1)[0]
    if not autoridad or "@" in autoridad or any(c.isspace() for c in autoridad):
        return None  # vacío, texto libre ("no tiene") o un email
    try:
        host = urlsplit(texto).hostname
    except ValueError:
        return None
    if not host:
        return None

    host = host.rstrip(".")
    if host.startswith("www."):
        host = host[4:]

    # Dominios con tildes o ñ: se validan en su forma ASCII (punycode) y se guardan
    # siempre en Unicode, para que "cañabar.es" y "xn--caabar-zwa.es" sean el mismo.
    try:
        host_ascii = host.encode("idna").decode("ascii")
        host = host_ascii.encode("ascii").decode("idna")
    except UnicodeError:
        return None

    etiquetas = host_ascii.split(".")
    if len(etiquetas) < 2 or not all(_ETIQUETA.match(e) for e in etiquetas):
        return None
    tld = etiquetas[-1]
    if len(tld) < 2 or not (tld.isalpha() or tld.startswith("xn--")):
        return None  # también descarta IPs como 192.168.1.1
    return host


def es_subdominio_de(dominio: str, base: str) -> bool:
    """True si `dominio` es `base` o un subdominio suyo."""
    return dominio == base or dominio.endswith("." + base)


@cache
def plataformas_no_web() -> tuple[str, ...]:
    archivo = resources.files("radar") / "datos" / "plataformas_no_web.yaml"
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8"))
    return tuple(datos["plataformas"])


def plataforma_de(dominio: str) -> str | None:
    """Si el dominio es una red social, directorio o similar, devuelve cuál; si no, None."""
    for plataforma in plataformas_no_web():
        if es_subdominio_de(dominio, plataforma):
            return plataforma
    return None
