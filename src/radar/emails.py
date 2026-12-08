"""Emails (docs/03_decisores_y_emails.md, apartado 2).

- Extracción de los publicados: texto, `mailto:`, ofuscados simples ([arroba], (at)...) y el
  ofuscado de Cloudflare (`data-cfemail`).
- Genéricos (info@, hola@...) frente a personales.
- Formato de la empresa aprendido de emails publicados que coinciden con una persona.
- Candidato para una persona: el publicado; si no, el del formato; si no, los de por defecto.
"""

import html as html_lib
import re
from functools import cache
from importlib import resources
from urllib.parse import unquote

import yaml

from radar.nombres import Nombre, para_email, partes_del_nombre

_EMAIL = re.compile(r"(?<![\w.%+-])[a-z0-9][a-z0-9._%+-]{0,63}@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?![\w-])",
                    re.IGNORECASE)
_ARROBA = re.compile(r"\s*[\[\(\{<]\s*(?:arroba|at)\s*[\]\)\}>]\s*|\s+arroba\s+", re.IGNORECASE)
_PUNTO = re.compile(r"\s*[\[\(\{<]\s*(?:punto|dot)\s*[\]\)\}>]\s*", re.IGNORECASE)
_CF_ATRIBUTO = re.compile(r"""data-cfemail=["']([0-9a-fA-F]+)["']""")
_CF_ENLACE = re.compile(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]+)")
_EXTENSIONES_FALSAS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "js", "css", "ico", "avif", "mp4", "pdf"}

# Formatos de docs/03. {n}: nombre de pila; {a1}/{a2}: apellidos; {i}: inicial del nombre; {j}: inicial del apellido.
FORMATOS = {
    "nombre.apellido1.apellido2": "{n}.{a1}.{a2}",
    "nombre.apellido1": "{n}.{a1}",
    "nombre_apellido1": "{n}_{a1}",
    "nombreapellido1": "{n}{a1}",
    "inicial.apellido1": "{i}.{a1}",
    "inicial+apellido1": "{i}{a1}",
    "nombre.inicial": "{n}.{j}",
    "apellido1": "{a1}",
    "nombre": "{n}",
}


@cache
def _datos() -> dict:
    archivo = resources.files("radar") / "datos" / "emails.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def _cloudflare(codigo: str) -> str | None:
    """Decodifica el email ofuscado de Cloudflare (XOR con el primer byte)."""
    try:
        datos = bytes.fromhex(codigo)
    except ValueError:
        return None
    if len(datos) < 2:
        return None
    clave = datos[0]
    return bytes(b ^ clave for b in datos[1:]).decode("utf-8", "replace")


def _valido(email: str) -> bool:
    local, _, dominio = email.rpartition("@")
    if dominio.rsplit(".", 1)[-1] in _EXTENSIONES_FALSAS:
        return False
    if any(dominio == d or dominio.endswith("." + d) for d in _datos()["dominios_ignorados"]):
        return False
    if len(local) >= 24 and re.fullmatch(r"[0-9a-f]+", local):  # identificadores internos (Sentry, Wix...)
        return False
    if re.fullmatch(r"x+", local) or local in _datos()["locales_de_ejemplo"]:  # xxxxxx@xxxxxxx.es, ejemplo@gmail.com
        return False
    return True


def extraer_emails(html: str) -> list[str]:
    """Emails publicados en una página, en minúsculas y sin repetir, en orden de aparición."""
    encontrados: list[str] = []
    for codigo in _CF_ATRIBUTO.findall(html) + _CF_ENLACE.findall(html):
        email = _cloudflare(codigo)
        if email:
            encontrados.append(email)
    texto = unquote(html_lib.unescape(html))
    texto = _PUNTO.sub(".", _ARROBA.sub("@", texto))
    encontrados += _EMAIL.findall(texto)
    resultado = []
    for email in encontrados:
        email = email.strip().strip(".").lower()
        if _EMAIL.fullmatch(email) and _valido(email) and email not in resultado:
            resultado.append(email)
    return resultado


def local_de(email: str) -> str:
    return email.rsplit("@", 1)[0]


def dominio_de(email: str) -> str:
    return email.rsplit("@", 1)[-1]


def es_generico(email: str) -> bool:
    local = re.sub(r"\d+$", "", local_de(email))
    return local in _datos()["genericos"]


def mejor_generico(emails: list[str]) -> str | None:
    """El genérico preferido (hola, info, contacto...), sin los que nadie lee (noreply, lopd...)."""
    orden = _datos()["genericos"]
    inutiles = set(_datos()["genericos_inutiles"])
    utiles = [e for e in emails if es_generico(e) and re.sub(r"\d+$", "", local_de(e)) not in inutiles]
    return min(utiles, key=lambda e: orden.index(re.sub(r"\d+$", "", local_de(e))), default=None)


def es_gratuito(email: str) -> bool:
    return dominio_de(email) in _datos()["dominios_gratuitos"]


def palabras_sector() -> list[str]:
    """Palabras del sector que no identifican la marca, de la más larga a la más corta."""
    return sorted(_datos()["palabras_sector"], key=len, reverse=True)


def formatos_por_defecto() -> list[str]:
    return list(_datos()["formatos_por_defecto"])


def _variantes_nombre(nombre: Nombre) -> dict[str, str]:
    """Formas de escribir el nombre de pila en un email: "María José" → maria.jose, mariajose, maria."""
    partes = partes_del_nombre(nombre)
    return {"punto": ".".join(partes), "junto": "".join(partes), "primero": partes[0]}


def local_para(formato: str, nombre: Nombre, compuesto: str = "punto") -> str | None:
    """Parte local del email de una persona en un formato. None si al nombre le falta algo."""
    plantilla = FORMATOS[formato]
    if "{a2}" in plantilla and not nombre.apellido2:
        return None
    variantes = _variantes_nombre(nombre)
    n = variantes[compuesto]
    if compuesto == "punto" and plantilla != "{n}" and not re.search(r"[._]", plantilla):
        n = variantes["junto"]  # "nombreapellido1" con un nombre compuesto: mariajosegarcia
    if "_" in plantilla:
        n = n.replace(".", "_")
    a1 = para_email(nombre.apellido1)
    return plantilla.format(n=n, a1=a1, a2=para_email(nombre.apellido2 or ""), i=n[:1], j=a1[:1])


def aprender_formato(email: str, nombre: Nombre) -> tuple[str, str] | None:
    """(formato, variante del nombre compuesto) si el email es de esta persona."""
    local = local_de(email)
    for formato in FORMATOS:
        for compuesto in ("punto", "junto", "primero"):
            if local_para(formato, nombre, compuesto) == local:
                return formato, compuesto
    return None
