"""Lo que reciben las señales: las páginas del último perfil de una empresa, ya leídas de la caché.

Solo se usan las páginas de la última ejecución del perfil (desde su último robots.txt), para
no mezclar un sitemap viejo con una portada nueva.
"""

import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from functools import cache, cached_property
from importlib import resources
from urllib.parse import urljoin, urlsplit

import yaml
from bs4 import BeautifulSoup

from radar.descarga.cache import Cache
from radar.descarga.cliente import decodificar, mismo_sitio

TIPOS_PERFIL = ("robots", "portada", "sitemap", "gtm")
MARCA_INTERNAS = "internas"  # fila que abre cada tanda de páginas internas (sin contenido)
TIPOS_INTERNOS = ("equipo", "contacto", "aviso_legal", "privacidad", "empleo")  # fase de decisores
MAX_HTML = 2_000_000  # caracteres que se analizan de la portada


@cache
def patrones(nombre: str) -> dict:
    """Lee src/radar/datos/<nombre>.yaml (listas de patrones editables sin programar)."""
    archivo = resources.files("radar") / "datos" / f"{nombre}.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def sin_tildes(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar palabras ("Diseñador" == "disenador")."""
    descompuesto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


def contiene_palabra(texto: str, palabra: str) -> bool:
    """`palabra` (o frase) aparece entera en `texto`, sin mirar mayúsculas ni tildes."""
    return re.search(rf"(?<!\w){re.escape(sin_tildes(palabra))}(?!\w)", sin_tildes(texto)) is not None


def enlace_dice(texto: str, frases: list[str], margen: int = 20) -> str | None:
    """Frase con la que coincide el texto de un enlace, si el enlace es básicamente esa frase.

    "Ofertas de empleo" sí; "Más información sobre el programa de empleo" no (es otra cosa).
    """
    return next((f for f in frases if len(texto) <= len(f) + margen and contiene_palabra(texto, f)), None)


def compactar(texto: str) -> str:
    return " ".join(texto.split())


@dataclass
class PaginaGuardada:
    tipo: str
    url: str
    estado_http: int | None
    cuerpo: bytes | None  # None si el contenido caducó (más de 90 días) o no se guardó
    cabeceras: dict[str, str] = field(default_factory=dict)

    @cached_property
    def texto(self) -> str:
        return decodificar(self.cuerpo or b"", self.cabeceras.get("content-type", ""))


@dataclass
class Contexto:
    dominio: str | None
    estado_perfil: str | None
    perfil_detalle: str | None = None
    paginas: dict[str, PaginaGuardada] = field(default_factory=dict)
    subsitemaps: list[PaginaGuardada] = field(default_factory=list)
    internas: list[PaginaGuardada] = field(default_factory=list)  # páginas de la fase de decisores
    inmuebles: list[PaginaGuardada] = field(default_factory=list)  # fichas de inmueble que leyó el perfil
    ficha: dict | None = None
    cliente: str | None = None
    hoy: date = field(default_factory=date.today)
    memo: dict = field(default_factory=dict)  # resultados compartidos entre señales (p. ej. tecnologías)
    sin_web_origen: str | None = None  # por qué el CSV (Google Maps) no traía web; None si la traía
    web_encontrada: str | None = None  # nombre o manual, si se encontró después (radar buscar-web)
    web_marca: str | None = None  # sin web propia: la página de su oficina en la web de su marca (franquicia)
    nombre: str | None = None  # nombre de la empresa (del CSV)
    sector: str | None = None  # columna de sector o categoría del CSV

    # --- disponibilidad -------------------------------------------------------------

    def falta_web(self) -> str | None:
        """Motivo por el que no se puede analizar la web, o None si se puede."""
        if self.estado_perfil is None:
            return "falta el perfil (radar perfil)"
        if self.estado_perfil != "ok":
            return f"perfil: {self.estado_perfil}"
        portada = self.paginas.get("portada")
        if portada is None or not portada.cuerpo:
            return "sin contenido de la portada (caducado o no guardado)"
        return None

    # --- portada --------------------------------------------------------------------

    @property
    def portada(self) -> PaginaGuardada | None:
        return self.paginas.get("portada")

    @cached_property
    def html(self) -> str:
        return self.portada.texto[:MAX_HTML] if self.portada and self.portada.cuerpo else ""

    @cached_property
    def html_min(self) -> str:
        return self.html.lower()

    @cached_property
    def sopa(self) -> BeautifulSoup:
        return BeautifulSoup(self.html, "lxml")

    @cached_property
    def texto_visible(self) -> str:
        sopa = BeautifulSoup(self.html, "lxml")
        for etiqueta in sopa(["script", "style", "noscript", "template", "svg"]):
            etiqueta.decompose()
        return compactar(sopa.get_text(" "))

    @cached_property
    def enlaces(self) -> list[tuple[str, str]]:
        """(URL absoluta, texto) de cada <a href> de la portada."""
        base = self.portada.url if self.portada else ""
        resultado = []
        for a in self.sopa.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("#", "javascript:")):
                continue
            texto = compactar(a.get_text(" ")) or a.get("title", "") or a.get("aria-label", "")
            resultado.append((urljoin(base, href), texto))
        return resultado

    def es_externo(self, url: str) -> bool:
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https"):
            return False
        return not mismo_sitio(partes.hostname, self.dominio or "")

    # --- otras páginas ----------------------------------------------------------------

    @cached_property
    def gtm_texto(self) -> str:
        """Contenedor de GTM con las barras y comillas sin escapar (`\\/` → `/`, `\\"` → `"`)."""
        gtm = self.paginas.get("gtm")
        if gtm is None or not gtm.cuerpo:
            return ""
        texto = gtm.texto
        for escapado, caracter in (("\\/", "/"), ('\\"', '"'), ("\\x22", '"'), ("\\x27", "'"), ("\\u0027", "'"),
                                   ("\\x3c", "<"), ("\\x3e", ">"), ("\\u003c", "<"), ("\\u003e", ">")):
            texto = texto.replace(escapado, caracter)
        return texto

    @property
    def carga_gtm(self) -> bool:
        return "googletagmanager.com/gtm.js" in self.html_min

    def internas_de(self, *tipos: str) -> list[PaginaGuardada]:
        """Páginas internas con contenido de esos tipos."""
        return [p for p in self.internas if p.tipo in tipos and p.cuerpo]

    @property
    def robots(self) -> PaginaGuardada | None:
        return self.paginas.get("robots")

    @property
    def sitemap(self) -> PaginaGuardada | None:
        return self.paginas.get("sitemap")


def cargar_contexto(con: sqlite3.Connection, cache_paginas: Cache, empresa_id: int, *,
                    ficha: dict | None = None, cliente: str | None = None, hoy: date | None = None) -> Contexto:
    empresa = con.execute(
        "SELECT dominio, estado_perfil, perfil_detalle, sin_web_origen, web_encontrada, web_marca, nombre, sector"
        " FROM empresas WHERE id = ?",
        (empresa_id,)).fetchone()
    ctx = Contexto(empresa["dominio"], empresa["estado_perfil"], empresa["perfil_detalle"],
                   sin_web_origen=empresa["sin_web_origen"], web_encontrada=empresa["web_encontrada"],
                   web_marca=empresa["web_marca"], nombre=empresa["nombre"], sector=empresa["sector"],
                   ficha=ficha, cliente=cliente, hoy=hoy or date.today())
    filas = con.execute(
        "SELECT id, tipo, url, estado_http, ruta_cache, cabeceras_json FROM paginas"
        " WHERE empresa_id = ? ORDER BY id", (empresa_id,)
    ).fetchall()
    inicio = max((f["id"] for f in filas if f["tipo"] == "robots"), default=None)
    if inicio is None:
        return ctx
    # Las páginas internas valen solo de la última tanda de `radar decisores` (tras su marca).
    marca = max((f["id"] for f in filas if f["tipo"] == MARCA_INTERNAS and f["id"] > inicio), default=inicio)
    for f in filas:
        if f["id"] < inicio or f["tipo"] == MARCA_INTERNAS:
            continue
        if f["tipo"] in TIPOS_INTERNOS and f["id"] < marca:
            continue
        pagina = PaginaGuardada(
            f["tipo"], f["url"], f["estado_http"], cache_paginas.leer(f["ruta_cache"]),
            json.loads(f["cabeceras_json"]) if f["cabeceras_json"] else {},
        )
        if f["tipo"] == "subsitemap":
            ctx.subsitemaps.append(pagina)
        elif f["tipo"] == "inmueble":
            ctx.inmuebles.append(pagina)
        elif f["tipo"] in TIPOS_INTERNOS:
            # Si se repite la fase, vale la última descarga de cada URL.
            ctx.internas = [p for p in ctx.internas if p.url != pagina.url] + [pagina]
        else:
            ctx.paginas[f["tipo"]] = pagina  # la última de cada tipo
    return ctx
