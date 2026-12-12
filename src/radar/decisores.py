"""Decisores y emails (docs/03_decisores_y_emails.md, apartados 1 y 2).

Por empresa con perfil `ok`:
1. Elige como mucho 6 páginas internas (equipo, contacto, aviso legal, privacidad, empleo) y las
   descarga respetando robots.txt y el ritmo del perfil.
2. Saca personas de los datos estructurados, las tarjetas de equipo, frases y el aviso legal.
   Se quedan como mucho 2 (las de cargo más prioritario según la ficha del cliente).
   A esas se suman las de otras fuentes (tabla candidatos, docs/03 apartado 1b): la columna de
   decisor del CSV, los administradores del BORME (`radar borme`) y la búsqueda por dominio de
   Hunter (`radar hunter`). La misma persona por varias vías cuenta una vez.
3. Reúne los emails publicados (y los que dio Hunter), aprende el formato de la empresa y deduce
   un candidato por persona.
4. Guarda personas, emails y las señales de contacto.

Solo se guarda lo que permite docs/05: nombre, cargo, email profesional y de dónde salió cada dato.
"""

import asyncio
import json
import re
import sqlite3
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from functools import cache
from importlib import resources
from typing import Callable
from urllib.parse import urljoin, urlsplit, urlunsplit

import yaml
from bs4 import BeautifulSoup

from radar import correo, emails as em
from radar.config import cargar_ficha
from radar.csv_entrada import clave_columna
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.descarga.cliente import Aplazado, ClienteDescarga, ErrorDescarga, es_desafio_antibots
from radar.descarga.robots import Robots, interpretar
from radar.exclusion import email_excluido, empresas_excluidas
from radar.formatos import orden_de_formatos
from radar.geo import buscar_municipio
from radar.nombres import Nombre, analizar_nombre, es_razon_social, misma_persona, sin_tildes
from radar.navegador import CABECERA as CABECERA_NAVEGADOR
from radar.perfil import EMPRESAS_EN_PARALELO, PaginaDescargada
from radar.zonas import nombre_provincia
from radar.senales.redes import redes_enlazadas
from radar.senales.contexto import MARCA_INTERNAS, Contexto, PaginaGuardada, cargar_contexto, compactar, contiene_palabra, enlace_dice

MAX_PAGINAS_INTERNAS = 6
MAX_PERSONAS = 2
_NO_HTML = re.compile(r"\.(pdf|jpe?g|png|gif|webp|svg|zip|docx?|xlsx?|mp4|mp3)$", re.IGNORECASE)
_CIF = re.compile(r"(?<![A-Z0-9])(?:ES[-\s]?)?([ABCDEFGHJNPQRSUVW])[-\s.]?(\d{7})[-\s.]?([0-9A-J])\b")
_PALABRA_NOMBRE = r"[A-ZÁÉÍÓÚÑÜÇ][\wáéíóúñüç'’-]+"
_NOMBRE = rf"(?P<nombre>{_PALABRA_NOMBRE}(?:\s+(?:(?:de|del|la|las|los|y|i)\s+)*{_PALABRA_NOMBRE}){{1,4}})"
_CONFIANZA = {"alta": 0, "media": 1, "baja": 2}
_METODO = {"schema": 0, "tarjeta": 1, "borme": 2, "csv": 3, "aviso_legal": 4, "frase": 5, "hunter": 6}
METODOS_WEB = ("schema", "tarjeta", "frase", "aviso_legal")
FUENTES = {"web": "la web", "csv": "el CSV", "borme": "el BORME", "hunter": "Hunter"}
ETIQUETAS_FUENTE = {"web": "web de la empresa", "csv": "CSV de entrada", "borme": "BORME (Registro Mercantil)",
                    "hunter": "Hunter (búsqueda por dominio)"}
_CONFIANZA_FUENTE = {"csv": "alta", "borme": "alta", "hunter": "media"}


@cache
def _datos() -> dict:
    archivo = resources.files("radar") / "datos" / "decisores.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


# --- 1. Páginas internas --------------------------------------------------------------------

def _sin_fragmento(url: str) -> str:
    partes = urlsplit(url)
    return urlunsplit((partes.scheme, partes.netloc, partes.path or "/", partes.query, ""))


def elegir_paginas(ctx: Contexto, robots: Robots) -> tuple[list[tuple[str, str]], list[str]]:
    """[(tipo, url)] en el orden de docs/03, como mucho MAX_PAGINAS_INTERNAS, y notas."""
    from radar.senales.empleo import enlace_empleo

    portada = _sin_fragmento(ctx.portada.url)
    base = f"{urlsplit(portada).scheme}://{urlsplit(portada).netloc}"
    elegidas: list[tuple[str, str]] = []
    vistas = {portada}
    notas: list[str] = []

    def anadir(tipo: str, url: str) -> bool:
        url = _sin_fragmento(url)
        if url in vistas or len(elegidas) >= MAX_PAGINAS_INTERNAS:
            return False
        if not robots.permite(url):
            notas.append(f"{tipo}: robots.txt prohíbe {url}")
            return False
        vistas.add(url)
        elegidas.append((tipo, url))
        return True

    # El enlace de empleo ("Trabaja con nosotros") no debe tomarse por la página de equipo ("nosotros").
    enlace = enlace_empleo(ctx)
    empleo = None
    if enlace and not ctx.es_externo(enlace[0]) and urlsplit(enlace[0]).scheme in ("http", "https"):
        empleo = _sin_fragmento(enlace[0])

    for conf in _datos()["paginas"]:
        tipo, maximo = conf["tipo"], conf["maximo"]
        if tipo == "empleo":
            if empleo:
                anadir(tipo, empleo)
            continue
        cuantas = 0
        for url, texto in ctx.enlaces:
            if cuantas >= maximo:
                break
            partes = urlsplit(url)
            if partes.scheme not in ("http", "https") or ctx.es_externo(url) or _NO_HTML.search(partes.path):
                continue
            # «contacto.html» cuenta como la ruta «contacto».
            tramos = [re.sub(r"\.(?:html?|php|aspx?)$", "", t) for t in partes.path.lower().split("/") if t]
            # El enlace de empleo no es la página de equipo, salvo que lleve a la de contacto
            # («Trabaja con nosotros» → contacto.html).
            if _sin_fragmento(url) == empleo and not (tipo == "contacto" and any(t in conf["rutas"] for t in tramos)):
                continue
            if enlace_dice(texto, conf["textos"], margen=15) or any(t in conf["rutas"] for t in tramos):
                if anadir(tipo, url):
                    cuantas += 1
        if cuantas == 0 and conf.get("ruta_directa"):
            anadir(tipo, base + conf["ruta_directa"])
    return elegidas, notas


def robots_de(ctx: Contexto) -> Robots:
    """Reglas del robots.txt guardado en el perfil (no se vuelve a pedir)."""
    r = ctx.robots
    if r is None or not r.cuerpo or r.texto.lstrip()[:1] == "<":
        return Robots(url=r.url if r else None)
    return interpretar(r.estado_http, r.texto, r.url)


@dataclass
class DescargaInternas:
    paginas: list[PaginaDescargada] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    completa: bool = True  # False si se paró (servidor que pide esperar o desafío antibots)


async def descargar_internas(cliente: ClienteDescarga, ctx: Contexto) -> DescargaInternas:
    robots = robots_de(ctx)
    elegidas, notas = elegir_paginas(ctx, robots)
    resultado = DescargaInternas(notas=notas)
    paginas = resultado.paginas
    intervalo = cliente.intervalo(robots.crawl_delay())
    portada = _sin_fragmento(ctx.portada.url)
    for tipo, url in elegidas:
        try:
            r = await cliente.obtener_siguiendo(url, sitio=ctx.dominio, intervalo=intervalo, permitido=robots.permite)
        except ErrorDescarga as error:
            notas.append(f"{tipo}: {error}")
            continue
        except Aplazado as error:
            notas.append(f"{tipo}: {error}; no se piden más páginas (se reintentará)")
            resultado.completa = False
            break
        if es_desafio_antibots(r):
            notas.append(f"{tipo}: desafío antibots; no se piden más páginas (se reintentará)")
            resultado.completa = False
            break
        if r.redirige_a or r.estado_http == 0:
            notas.append(f"{tipo}: {url} lleva a otro sitio o a una ruta prohibida")
            continue
        es_html = "html" in r.cabeceras.get("content-type", "html").lower()
        cuerpo = r.cuerpo if r.estado_http == 200 and es_html else b""  # se anota que se intentó
        if cuerpo and (cuerpo == ctx.portada.cuerpo or _sin_fragmento(r.url) == portada):
            # "Soft 404": la web devuelve la portada para una ruta que no existe (o redirige a ella).
            notas.append(f"{tipo}: {url} devuelve la portada")
            cuerpo = b""
        paginas.append(PaginaDescargada(tipo, r.url, r.estado_http, cuerpo, r.cabeceras))
    return resultado


# --- 2. Personas ------------------------------------------------------------------------------

@dataclass
class Persona:
    nombre: Nombre
    cargo: str | None
    metodo: str  # schema, tarjeta, frase, aviso_legal (web); csv, borme o hunter (otras fuentes)
    confianza: str
    url: str | None
    dueno: bool = False
    prioridad: int = 99
    detalle: str | None = None  # evidencia de otras fuentes (cargo en el BORME y fecha, fuentes de Hunter...)
    email: str | None = None  # el que dio Hunter

    @property
    def fuente(self) -> str:
        return "web" if self.metodo in METODOS_WEB else self.metodo


@dataclass
class ResultadoDecisores:
    personas: list[Persona] = field(default_factory=list)
    razon_social: str | None = None
    cif: str | None = None
    url_legal: str | None = None
    formulario: str | None = None
    publicados: list[str] = field(default_factory=list)
    principales: list[str] = field(default_factory=list)  # los de portada, equipo y contacto (no los legales)
    formato: tuple[str, str] | None = None  # (formato, variante del nombre compuesto)
    formato_evidencias: int = 0
    formato_fuente: str = "web"  # web, o hunter si se tomó el que da su búsqueda por dominio
    fuente_email: dict[str, str] = field(default_factory=dict)  # email → fuente, si no es la web
    cuentas: list[str] = field(default_factory=list)  # sus redes enlazadas desde la portada (usuarios, en minúsculas)
    emails: list[dict] = field(default_factory=list)  # lo que se guarda en la tabla emails
    avisos: list[str] = field(default_factory=list)


def grupos_de_cargos(ficha: dict | None) -> list[list[str]]:
    return (ficha or {}).get("cargos_preferidos") or _datos()["cargos_por_defecto"]


def cargos_conocidos(ficha: dict | None) -> tuple[str, ...]:
    """Cargos por defecto más los de la ficha del cliente, los largos primero."""
    grupos = _datos()["cargos_por_defecto"] + list((ficha or {}).get("cargos_preferidos") or [])
    return tuple(sorted({c for grupo in grupos for c in grupo}, key=len, reverse=True))


def prioridad_de(cargo: str | None, ficha: dict | None) -> int:
    """1, 2, 3... según el grupo de cargos que coincida (la ficha primero); 99 si ninguno."""
    if not cargo:
        return 99
    for grupos in (grupos_de_cargos(ficha), _datos()["cargos_por_defecto"]):
        for i, grupo in enumerate(grupos, start=1):
            if any(contiene_palabra(cargo, c) for c in grupo):
                return i
    return 99


def es_cargo_de_dueno(cargo: str | None) -> bool:
    return bool(cargo) and any(contiene_palabra(cargo, c) for c in _datos()["cargos_dueno"])


def _cargo_en(texto: str, cargos: tuple[str, ...]) -> str | None:
    """El texto, recortado, si contiene un cargo conocido."""
    texto = compactar(texto).strip(" ,.;:-–|")
    if not texto or len(texto) > 80:
        return None
    return texto if any(contiene_palabra(texto, c) for c in cargos) else None


def mejor_nombre(texto: str) -> Nombre | None:
    """El nombre válido más largo dentro del texto ("Bienvenidos Juan García López Murcia" → Juan García López)."""
    palabras = compactar(texto).split()[:8]
    for largo in range(len(palabras), 1, -1):
        for inicio in range(0, len(palabras) - largo + 1):
            nombre = analizar_nombre(" ".join(palabras[inicio:inicio + largo]))
            if nombre:
                return nombre
    return None


def _sopa(pagina: PaginaGuardada) -> BeautifulSoup:
    return BeautifulSoup(pagina.texto[:2_000_000], "lxml")


def _texto(sopa: BeautifulSoup, separador: str = " ") -> str:
    sopa = BeautifulSoup(str(sopa), "lxml")
    for etiqueta in sopa(["script", "style", "noscript", "template", "svg"]):
        etiqueta.decompose()
    return sopa.get_text(separador)


def personas_de_schema(sopa: BeautifulSoup, url: str) -> list[Persona]:
    encontradas = []

    def recorrer(nodo, relacion=None):
        if isinstance(nodo, list):
            for x in nodo:
                recorrer(x, relacion)
            return
        if not isinstance(nodo, dict):
            return
        tipos = nodo.get("@type")
        tipos = tipos if isinstance(tipos, list) else [tipos]
        if "Person" in tipos and isinstance(nodo.get("name"), str):
            nombre = analizar_nombre(nodo["name"])
            if nombre:
                cargo = nodo.get("jobTitle") if isinstance(nodo.get("jobTitle"), str) else None
                if not cargo and relacion in ("founder", "founders"):
                    cargo = "fundador"
                encontradas.append(Persona(nombre, cargo, "schema", "alta", url))
        for clave, valor in nodo.items():
            if clave in ("founder", "founders", "employee", "employees", "@graph", "member", "members"):
                recorrer(valor, clave)

    for script in sopa.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        try:
            recorrer(json.loads(script.get_text() or "null"))
        except (ValueError, RecursionError):
            continue
    return encontradas


def personas_de_tarjetas(sopa: BeautifulSoup, url: str, cargos: tuple[str, ...] | None = None) -> list[Persona]:
    """Bloques de equipo: un nombre (encabezado o negrita) y el cargo al lado o justo debajo."""
    cargos = cargos or cargos_conocidos(None)
    encontradas = []
    for etiqueta in sopa.find_all(["h2", "h3", "h4", "h5", "h6", "strong", "b"]):
        texto = compactar(etiqueta.get_text(" "))
        if not texto or len(texto) > 100:
            continue
        partes = re.split(r"\s*[,|–—-]\s+|\s+[|–—-]\s*", texto, maxsplit=1)
        nombre = analizar_nombre(partes[0])
        if nombre is None:
            continue
        cargo = _cargo_en(partes[1], cargos) if len(partes) > 1 else None
        siguiente = etiqueta.find_next(string=lambda s: s and s.strip() and s.strip() not in texto)
        if cargo is None and siguiente is not None:
            cargo = _cargo_en(str(siguiente), cargos)
        if cargo is None:
            cargo = _cargo_encima(etiqueta, cargos)
        if cargo:
            encontradas.append(Persona(nombre, cargo, "tarjeta", "alta", url))
    return encontradas


def _cargo_encima(etiqueta, cargos: tuple[str, ...]) -> str | None:
    """El cargo justo encima del nombre («Cofundadora · Dirección jurídica» y debajo el nombre), salvo que
    sea el de la tarjeta anterior (nombre, cargo, nombre sin cargo: el cargo es del primero)."""
    con_texto = lambda s: s and s.strip()  # noqa: E731
    anterior = etiqueta.find_previous(string=con_texto)
    if anterior is None or anterior.find_parent(["script", "style", "noscript", "template"]) is not None:
        return None
    cargo = _cargo_en(str(anterior), cargos)
    if cargo is None:
        return None
    antes = anterior.find_previous(string=con_texto)
    if antes is not None and analizar_nombre(compactar(str(antes))) is not None:
        return None
    return cargo


@cache
def _frases(conocidos: tuple[str, ...]) -> list[tuple[re.Pattern, str | None]]:
    cargos = "|".join(re.escape(c) for c in conocidos)
    cargo = rf"(?P<cargo>(?i:(?:nuestr[oa]\s+|el\s+|la\s+)?(?:{cargos})(?:\s+(?:y|e)\s+(?:{cargos}))?))"
    return [
        (re.compile(rf"(?i:fundad[oa])\s+(?i:(?:en\s+\d{{4}}\s+)?por)\s+{_NOMBRE}"), "fundador"),
        (re.compile(rf"(?i:dirigid[oa]\s+por)\s+{_NOMBRE}"), "dirige el negocio"),
        (re.compile(rf"(?i:al\s+frente)[^.]{{0,40}}?(?i:est[aá]n?|se\s+encuentran?)\s+{_NOMBRE}"),
         "al frente del negocio"),
        (re.compile(rf"{_NOMBRE}\s*,\s*{cargo}\b"), None),
        (re.compile(rf"{cargo}\s*[:–—-]\s*{_NOMBRE}"), None),
    ]


def personas_de_frases(texto: str, url: str, cargos: tuple[str, ...] | None = None) -> list[Persona]:
    encontradas = []
    for patron, cargo_fijo in _frases(cargos or cargos_conocidos(None)):
        for m in patron.finditer(texto):
            nombre = mejor_nombre(m.group("nombre"))
            if nombre:
                cargo = cargo_fijo or compactar(m.group("cargo"))
                encontradas.append(Persona(nombre, cargo, "frase", "media", url))
    return encontradas


_TITULAR = re.compile(
    r"(?i:titular(?:\s+de\s+(?:este|la|el)\s+(?:sitio\s+)?(?:web|página|dominio))?|responsable(?:\s+del\s+tratamiento)?"
    r"|raz[oó]n\s+social|denominaci[oó]n(?:\s+social)?|nombre(?:\s+y\s+apellidos)?)\s*\)?\s*:\s*(?P<valor>[^\n:;]{3,90})"
    # En frase (casos reales): "son titularidad de X", "cuya razón social es X", "cuyo titular es X".
    r"|(?i:titularidad\s+de|(?:titular|raz[oó]n\s+social|denominaci[oó]n\s+social)\s+es)\s+(?P<frase>[^\n:;]{3,90})")
_FIN_DEL_TITULAR = re.compile(
    r",?\s+(?i:con\s|provist|n\.?i\.?f|c\.?i\.?f|d\.?n\.?i|domicili|y\s+domicilio|inscrit|cuy[oa]s?\s)|\s*\(")
_TRATAMIENTO = re.compile(rf"\b(?:D\.|Dña\.|Dª|D\.ª|Don|Doña)\s+{_NOMBRE}")
# «C/ Don Pedro de Alba, 15»: el «Don» de una calle no es el titular.
_ANTES_DE_CALLE = re.compile(
    r"(?i:\b(?:c|cl|avda?|av|pza|pl|p[º°]|ctra|urb)\s*[/.]|\b(?:calle|carrer|avenida|avinguda|plaza|pla[çc]a"
    r"|paseo|passeig|camino|carretera|ronda|traves[ií]a|glorieta|pasaje|urbanizaci[oó]n|v[ií]a|rambla|bulevar))\s*$")
_DESPUES_DE_CALLE = re.compile(r"^\s*,?\s*(?:n[º°.]?\s*)?\d{1,4}(?![\d-])")  # el portal; un NIF tiene 8 cifras
# La razón social sin etiqueta, al empezar la línea en la que va el CIF o en la de encima:
# «EJEMPLO ESTUDIO, CB. está domiciliada… con CIF E…», «EJEMPLO INSTALACIONES, S.L.» y debajo «CIF: B…».
_RAZON_AL_EMPEZAR = re.compile(
    r"^\s*(?P<razon>[A-ZÁÉÍÓÚÑÜÇ0-9][^\n]{1,70}?[\s,.](?:S\.?\s?L\.?\s?[ULP]|S\.?\s?A\.?\s?U|S\.?\s?L"
    r"|S\.?\s?A|C\.?\s?B|S\.?\s?C|S\.?\s?COOP)\.?)(?![\wÁÉÍÓÚÑÜÇáéíóúñüç])")
_CON_NIF = re.compile(rf"{_NOMBRE}\s*,?\s+(?:con\s+)?(?i:N\.?I\.?F\.?|D\.?N\.?I\.?)\b")


def datos_legales(texto: str, url: str) -> tuple[list[Persona], str | None, str | None]:
    """Del aviso legal o la privacidad: (titular persona física, razón social, CIF de sociedad)."""
    personas, razon = [], None
    valores = [m.group("valor") or m.group("frase") for m in _TITULAR.finditer(texto)]
    for valor in valores:
        valor = _FIN_DEL_TITULAR.split(compactar(valor))[0].strip(" ,;")
        if es_razon_social(valor):
            razon = razon or valor
            continue
        nombre = mejor_nombre(valor)
        if nombre:
            personas.append(Persona(nombre, None, "aviso_legal", "media", url, dueno=True))
    for patron in (_TRATAMIENTO, _CON_NIF):
        for m in patron.finditer(texto):
            if patron is _TRATAMIENTO and (_ANTES_DE_CALLE.search(texto[max(0, m.start() - 20):m.start()])
                                           or _DESPUES_DE_CALLE.match(texto[m.end():m.end() + 8])):
                continue
            nombre = mejor_nombre(m.group("nombre"))
            if nombre:
                personas.append(Persona(nombre, None, "aviso_legal", "media", url, dueno=True))
    # Solo el CIF de una sociedad (empieza por letra de sociedad): el NIF de una persona no se guarda nunca.
    primero = next(_CIF.finditer(texto), None)
    cif = "".join(primero.groups()) if primero else None
    if razon is None and primero is not None:
        razon = _razon_junto_al_cif(texto, primero.start())
    return personas, razon, cif


def _razon_junto_al_cif(texto: str, inicio_cif: int) -> str | None:
    """La razón social que encabeza la línea del CIF o una de las dos líneas con texto de encima."""
    inicio = max(0, inicio_cif - 300)
    lineas = texto[inicio:inicio_cif].split("\n")
    if inicio > 0 and texto[inicio - 1] != "\n":
        lineas[0] = ""  # la ventana empieza a mitad de línea: ese trozo no es el principio de nada
    candidatas = [lineas[-1]] + [x for x in reversed(lineas[:-1]) if x.strip()][:2]
    for linea in candidatas:
        m = _RAZON_AL_EMPEZAR.match(compactar(linea))
        if m and es_razon_social(m.group("razon")):
            return m.group("razon").strip(" ,")
    return None


def parece_texto_legal(pagina: PaginaGuardada) -> bool:
    """La página tiene palabras de un aviso legal o una privacidad de verdad (no es la portada ni está vacía)."""
    texto = _texto(_sopa(pagina))
    return any(contiene_palabra(texto, marca) for marca in _datos()["marcas_texto_legal"])


def formulario_de_contacto(sopa: BeautifulSoup) -> bool:
    for form in sopa.find_all("form"):
        if form.get("role") == "search":
            continue
        if form.find("textarea") is not None:
            return True
    return False


def _juntar(actual: Persona, otra: Persona) -> None:
    """La misma persona vista por otra vía: se completa `actual` (la más fiable) con lo que aporte `otra`."""
    if otra.nombre.apellido2 and not actual.nombre.apellido2:
        n = actual.nombre  # se conserva cómo se escribe (con tildes) y se añade el segundo apellido
        actual.nombre = Nombre(f"{n.completo} {otra.nombre.apellido2}", n.nombre, n.apellido1, otra.nombre.apellido2)
    actual.cargo = actual.cargo or otra.cargo
    actual.dueno = actual.dueno or otra.dueno
    actual.url = actual.url or otra.url  # la página de la web donde también sale
    actual.email = actual.email or otra.email
    if otra.fuente != actual.fuente:
        vista = f"también en {FUENTES[otra.fuente]}" + (f" ({otra.detalle})" if otra.detalle else "")
        if vista not in (actual.detalle or ""):
            actual.detalle = "; ".join(x for x in (actual.detalle, vista) if x)


def extraer(ctx: Contexto, *, max_personas: int = MAX_PERSONAS, externos: list[Persona] | tuple = (),
            formato_externo: str | None = None, emails_csv: list[str] | tuple = (),
            emails_buscador: list[str] | tuple = ()) -> ResultadoDecisores:
    """Personas, razón social y formulario a partir de la portada y las páginas internas, más las
    personas de otras fuentes (`externos`), el formato de email que dio Hunter (`formato_externo`) y los
    emails de la columna Email del CSV (`emails_csv`)."""
    resultado = ResultadoDecisores()
    cargos = cargos_conocidos(ctx.ficha)
    candidatas: list[Persona] = []
    paginas = [ctx.portada] + ctx.internas_de("equipo", "contacto", "aviso_legal", "privacidad", "empleo")
    for pagina in paginas:
        sopa = _sopa(pagina)
        candidatas += personas_de_schema(sopa, pagina.url)
        if pagina.tipo in ("aviso_legal", "privacidad"):
            personas, razon, cif = datos_legales(_texto(sopa, "\n"), pagina.url)
            candidatas += personas
            if razon and not resultado.razon_social:
                resultado.razon_social, resultado.url_legal = razon, pagina.url
            resultado.cif = resultado.cif or cif
            continue
        if pagina.tipo in ("equipo", "portada"):
            candidatas += personas_de_tarjetas(sopa, pagina.url, cargos)
        if pagina.tipo != "empleo":
            candidatas += personas_de_frases(_texto(sopa), pagina.url, cargos)
        if not resultado.formulario and pagina.tipo in ("contacto", "portada") and formulario_de_contacto(sopa):
            resultado.formulario = pagina.url
        resultado.publicados += [e for e in em.extraer_emails(pagina.texto) if e not in resultado.publicados]
    resultado.principales = list(resultado.publicados)
    resultado.cuentas = [r["usuario"].lstrip("@").lower() for r in redes_enlazadas(ctx) if r["red"] in _REDES_DE_MARCA]
    for pagina in ctx.internas_de("aviso_legal", "privacidad"):
        resultado.publicados += [e for e in em.extraer_emails(pagina.texto) if e not in resultado.publicados]
    for email in emails_csv:  # como los del aviso legal: cuentan como publicados, no como principales
        if email not in resultado.publicados:
            resultado.publicados.append(email)
            resultado.fuente_email[email] = "csv"
    for email in emails_buscador:  # los de los resultados del buscador (radar buscar-emails), igual
        if email not in resultado.publicados:
            resultado.publicados.append(email)
            resultado.fuente_email[email] = "buscador"
    candidatas += [replace(p) for p in externos]  # copias: el contexto de la empresa se puede reutilizar
    for p in externos:  # los emails de Hunter cuentan como publicados (no como principales)
        if p.email and p.email not in resultado.publicados:
            resultado.publicados.append(p.email)
            resultado.fuente_email[p.email] = p.fuente
    resultado.formato_fuente = "hunter" if formato_externo else "web"
    resultado.formato = (formato_externo, "punto") if formato_externo else None

    # La misma persona por varias vías ("Juan García" en la web, "Juan García López" en el BORME):
    # se queda la más fiable, completada con lo que aporten las demás.
    elegidas: list[Persona] = []
    for p in sorted(candidatas, key=lambda p: (_CONFIANZA[p.confianza], _METODO[p.metodo])):
        actual = next((q for q in elegidas if misma_persona(q.nombre, p.nombre)), None)
        if actual is None:
            elegidas.append(p)
        else:
            _juntar(actual, p)
    personas = []
    for p in elegidas:
        p.prioridad = prioridad_de(p.cargo, ctx.ficha)
        p.dueno = p.dueno or es_cargo_de_dueno(p.cargo)
        if p.prioridad == 99 and (p.dueno or p.metodo == "csv"):
            p.prioridad = 1  # titular del aviso legal sin cargo, o el decisor que trae el CSV (docs/03)
        elif p.prioridad == 99 and p.metodo == "hunter":
            p.prioridad = 2  # Hunter lo marca como directivo aunque su cargo no esté en la lista
        if p.prioridad < 99:  # quien no decide no se guarda (docs/05, minimización)
            personas.append(p)
    personas.sort(key=lambda p: (p.prioridad, p.cargo is None, _CONFIANZA[p.confianza], _METODO[p.metodo]))
    resultado.personas = personas[:max_personas]
    return resultado


# --- 3. Emails ----------------------------------------------------------------------------------

def _misma_marca(dominio_email: str, dominio: str) -> bool:
    """El dominio de la empresa, un subdominio, la misma marca con otra terminación (bar.es / bar.com)
    o con palabras del sector (norvia.es / norviainmobiliaria.com, inmoteral.com / grupoteral.es)."""
    if dominio_email == dominio or dominio_email.endswith("." + dominio):
        return True
    if _marca(dominio_email) == _marca(dominio):
        return True
    # Núcleos de 4 letras o más: con 3 ("sol" de solinmobiliarias) se confundiría con inmosol.com.
    a, b = _nucleos(_marca(dominio_email), minimo=4), _nucleos(_marca(dominio), minimo=4)
    return bool(a & b) or any(_contiene(x, y) for x in a for y in b)


@cache
def _nucleos(marca: str, minimo: int = 3) -> frozenset[str]:
    """La marca sin guiones, con y sin los números del final, y su núcleo sin palabras del sector ni el
    municipio o la provincia del final: "inmobiliaria-casamayor" → {inmobiliariacasamayor, casamayor};
    "bonniesvalencia" → {bonniesvalencia, bonnies}. Nunca una palabra del sector sola
    (inmobiliaria10.es no hace suyos los emails de inmobiliaria.es)."""
    entera = re.sub(r"[^a-z0-9]", "", sin_tildes(marca).lower())
    sin_numeros = re.sub(r"\d+$", "", entera)
    sector = set(em.palabras_sector())
    nucleo, cambiado = sin_numeros, True
    while cambiado and nucleo not in sector:  # "inmobiliaria" no se recorta a "biliaria"
        cambiado = False
        for palabra in em.palabras_sector():
            if len(nucleo) > len(palabra) and nucleo.startswith(palabra):
                nucleo, cambiado = nucleo[len(palabra):], True
            elif len(nucleo) > len(palabra) and nucleo.endswith(palabra):
                nucleo, cambiado = nucleo[:-len(palabra)], True
    sin_lugar = next((nucleo[:-largo] for largo in range(len(nucleo) - 4, 4, -1)
                      if buscar_municipio(nucleo[-largo:]) or nombre_provincia(nucleo[-largo:])), None)
    if sin_lugar in em.datos()["palabras_corrientes"]:  # «fincasmurcia» → fincas no es una marca
        sin_lugar = None
    return frozenset(n for n in (entera, sin_numeros, nucleo, sin_lugar)
                     if n and len(n) >= minimo and n not in sector)


def _contiene(a: str, b: str) -> bool:
    """Una marca dentro de la otra, si la corta tiene 5 letras o más y es al menos la mitad de la larga
    ("jaimecoves" y "jaimecovespedrajas" sí; "costa" y "costablancaabogados" no)."""
    corta, larga = sorted((a, b), key=len)
    return len(corta) >= 5 and 2 * len(corta) >= len(larga) and corta in larga


def nombres_juntos(nombre: str | None) -> set[str]:
    """El nombre de la tabla con las palabras juntas, entero y sin lo que va tras un guion o un paréntesis
    (la oficina): "LÓPEZ de inmuebles - centro" → {lopezdeinmueblescentro, lopezdeinmuebles}."""
    if not nombre:
        return set()
    trozos = (nombre, re.split(r"\s+[-–—|·]\s+|\s*[(|·]", nombre)[0])
    sector = set(em.palabras_sector())  # «Inmobiliaria» sola no hace suyo inmobiliaria@gmail.com
    juntos = {j for t in trozos if len(j := re.sub(r"[^a-z0-9]", "", sin_tildes(t).lower())) >= 5 and j not in sector}
    # También sin las palabras del sector ni la franquicia: «Remax Lunaclara» → lunaclara.
    return juntos | {n for j in juntos for n in _nucleos(j) if len(n) >= 5}


def _buzon_de_marca(email: str, dominio: str, nombre: str | None = None) -> int:
    """2 si la parte local es la marca (casaclaramurcia@gmail.com para casaclaramurcia.es,
    perez@inmobiliariaperez.net) o el nombre de la empresa (lopezdeinmuebles@gmail.com para «LÓPEZ de
    inmuebles - centro», con web pisos-ejemplo.com); 1 si la lleva dentro o va dentro de ella
    (holasolarea@gmail.com para solarea.com, inmolar@remax.es para remaxinmolar.es); 0 si no."""
    local = re.sub(r"\d+$", "", re.sub(r"[^a-z0-9]", "", em.local_de(email)))
    nucleos = _nucleos(_marca(dominio))
    nombres = nombres_juntos(nombre)
    if local in nucleos or _nucleos(local) & nucleos or local in nombres:  # zz9inmobiliaria@gmail.com, zz9grupo.es
        return 2
    return int(any((len(n) >= 4 and n in local) or _contiene(local, n) for n in nucleos)
               or any(_contiene(local, n) for n in nombres))


def _buzon_de_oficina(email: str) -> bool:
    """La parte local es un municipio o una provincia: albacete@, jumilla@ (la oficina de allí)."""
    local = em.local_de(email)
    return len(local) >= 4 and (buscar_municipio(local) is not None or nombre_provincia(local) is not None)


def _empieza_por_generico(email: str) -> bool:
    """«infovalencia@», «info.murcia@», «contactoalicante@»: un genérico con la oficina detrás."""
    local = re.sub(r"[^a-z]", "", em.local_de(email))
    return any(local.startswith(g) and len(local) > len(g) for g in ("info", "contacto", "hola", "oficina", "comercial"))


def _buzon_util(email: str) -> bool:
    """No es un buzón que nadie lee (lopd@, protecciondatos@…) ni el de la central (numeroverde@, sede.madrid@)."""
    local = re.sub(r"[^a-z]", "", re.sub(r"\d+$", "", em.local_de(email)))
    datos = em.datos()
    return (local not in datos["genericos_inutiles"]
            and not any(local.startswith(c) for c in datos["buzones_de_central"]))


_REDES_DE_MARCA = ("instagram", "facebook", "tiktok", "youtube")


def _cuentas_de(marca: str, cuentas: list[str] | tuple) -> list[str]:
    """Las cuentas que son de esa marca: empiezan por ella o ella empieza por la cuenta (inmoterreros para
    inmoterrerosmurcia). Marca y cuenta de 5 letras o más, nunca una palabra del sector sola."""
    nucleos = _nucleos(marca, minimo=5)
    juntas = {c: re.sub(r"[^a-z0-9]", "", c) for c in cuentas}
    return [c for c, j in juntas.items() if len(j) >= 5 and any(j.startswith(n) or n.startswith(j) for n in nucleos)]


def _marca_de_sus_redes(dominio_email: str, cuentas: list[str] | tuple, dominio: str) -> bool:
    """El dominio del email es la marca de las redes que enlaza su web: info@alteart.es en la web de una
    promoción que enlaza instagram.com/alteartdevelopments (la promotora es quien la vende). No vale si la
    web enlaza también redes con su propia marca que no son de esa: entonces es un socio o un portal."""
    de_la_otra = _cuentas_de(_marca(dominio_email), cuentas)
    propias = _cuentas_de(_marca(dominio), cuentas)
    return bool(de_la_otra) and all(c in de_la_otra for c in propias)


def _buzon_de_la_empresa(validos: list[str], propios: list[str], dominio: str, nombre: str | None = None,
                         principales: list[str] | None = None, cuentas: list[str] | tuple = ()) -> str | None:
    """Sin genérico conocido: el buzón con el nombre de la marca, en su dominio o en un correo gratuito
    (primero el que es la marca tal cual); el que es la marca tal cual en el dominio de su franquicia
    (lauraperez@ o laura.perez@franquicia.es para lauraperez.com); el de una de sus oficinas en su
    dominio; uno de su dominio que empieza por un genérico (infovalencia@); con `principales` (los de
    portada, equipo y contacto), el primero de su dominio (ana@ en la web de la inmobiliaria; am000@ en
    la de una oficina de franquicia) y si no el primero de un correo gratuito (el Gmail del contacto);
    y, si en su dominio solo publica un email, ese (carmen@ en la web de una empresa pequeña)."""
    candidatos = [e for e in validos if e in propios or em.es_gratuito(e)]
    for nivel in (2, 1):
        for email in candidatos:
            if _buzon_de_marca(email, dominio, nombre) == nivel:
                return email
    franquicia = next((e for e in validos if e not in candidatos and _buzon_de_marca(e, dominio, nombre) == 2), None)
    if franquicia:
        return franquicia
    # Las reglas que siguen toman buzones de personas u oficinas: nunca uno inútil ni el de la central.
    utiles = [e for e in validos if _buzon_util(e)]
    oficina = next((e for e in utiles if e in propios and (_buzon_de_oficina(e) or _empieza_por_generico(e))), None)
    if oficina:
        return oficina
    if principales is not None:
        vistos = [e for e in principales if e in utiles]
        primero = next((e for e in vistos if e in propios), None) or next((e for e in vistos if em.es_gratuito(e)), None)
        if primero:
            return primero
    del_dominio = [e for e in utiles if e in propios]
    if len(del_dominio) == 1:
        return del_dominio[0]
    # Si no hay ninguno suyo: el de la marca de sus redes, si sale en portada, equipo o contacto (decisión del
    # usuario, 2026-12-12: la promoción que enlaza las redes de su promotora y publica su email).
    de_sus_redes = [e for e in utiles if not del_dominio and e not in candidatos and e in (principales or [])
                    and _marca_de_sus_redes(em.dominio_de(e), cuentas, dominio)]
    return (em.mejor_generico(de_sus_redes) or de_sus_redes[0]) if de_sus_redes else None


_SUFIJOS_DOBLES = {"com.es", "org.es", "nom.es", "gob.es", "edu.es", "co.uk", "org.uk", "com.mx", "com.ar", "com.co"}


def _marca(dominio: str) -> str:
    """"bar.es" → "bar"; "mail.bar.com.es" → "bar"."""
    partes = dominio.lower().split(".")
    sufijo = 2 if ".".join(partes[-2:]) in _SUFIJOS_DOBLES else 1
    return partes[-sufijo - 1] if len(partes) > sufijo else dominio


def elegir_generico(publicados: list[str], propios: list[str], dominio: str,
                    excluido: Callable[[str], bool] = lambda _e: False, nombre: str | None = None,
                    principales: list[str] | None = None, cuentas: list[str] | tuple = ()) -> str | None:
    """El genérico, del dominio de la empresa; si no tiene, de un correo gratuito; si no, el buzón con el
    nombre de la marca (perez@inmobiliariaperez.net, casaclaramurcia@gmail.com). Nunca de
    terceros (plantillas de WordPress con info@<tema>.com, la agencia que hizo la web...)."""
    validos = [e for e in publicados if not excluido(e)]
    return (em.mejor_generico([e for e in validos if e in propios])
            or em.mejor_generico([e for e in validos if em.es_gratuito(e)])
            or _buzon_de_la_empresa(validos, propios, dominio, nombre, principales, cuentas))


def deducir_emails(resultado: ResultadoDecisores, dominio: str, *, max_candidatos: int = 1,
                   excluido: Callable[[str], bool] = lambda _e: False,
                   recibe_correo: Callable[[str], bool] = lambda _d: True,
                   orden_formatos: Callable[[str], list[str]] | None = None, nombre: str | None = None) -> None:
    """Rellena resultado.formato y resultado.emails (publicados, deducidos y el mejor genérico).

    `recibe_correo(dominio)` es False si se sabe que el dominio no recibe correo (sin MX): entonces no se deduce.
    `orden_formatos(dominio)` da los formatos que se prueban sin formato propio (los aprendidos: formatos.py).
    `nombre` (el de la tabla) sirve para reconocer su buzón en Gmail aunque no se parezca a su web."""
    publicados = resultado.publicados
    propios = [e for e in publicados if _misma_marca(em.dominio_de(e), dominio)]
    # Se deduce con el dominio que la empresa usa en sus emails (web .com y correo .es, por ejemplo).
    dominio_correo = Counter(em.dominio_de(e) for e in propios).most_common(1)[0][0] if propios else dominio
    bajas: set[str] = set()  # personas cuyo email está en la lista de exclusión: no se guardan

    # Formato de la empresa: emails propios publicados que coinciden con una persona encontrada.
    vistos, vistos_hunter = Counter(), Counter()
    publicado_de: dict[str, str] = {}
    for p in resultado.personas:
        for email in publicados:
            if em.es_generico(email):
                continue
            # Un email del CSV de otro dominio (la agencia, la franquicia) no es el de la persona.
            if resultado.fuente_email.get(email) == "csv" and email not in propios and not em.es_gratuito(email):
                continue
            formato = em.aprender_formato(email, p.nombre)
            if formato:
                publicado_de.setdefault(p.nombre.clave, email)
                if email in propios:
                    (vistos_hunter if resultado.fuente_email.get(email) == "hunter" else vistos)[formato] += 1
    if vistos:  # lo visto en los emails de la propia web manda sobre lo que diga Hunter
        resultado.formato, resultado.formato_evidencias = vistos.most_common(1)[0]
        resultado.formato_fuente = "web"
    elif vistos_hunter and resultado.formato is None:  # Hunter no dio formato, pero sí emails de la empresa
        resultado.formato = vistos_hunter.most_common(1)[0][0]
        resultado.formato_fuente = "hunter"

    deducir = True
    # En el aviso legal y la privacidad suelen salir emails de terceros (consultoras, la agencia):
    # para decidir si la empresa usa otro dominio solo cuentan los de portada, equipo y contacto.
    principales = resultado.principales
    if principales and not any(e in propios for e in principales):
        deducir = False
        resultado.avisos.append("los emails publicados son de otro dominio: no se deduce ninguno")
    # Solo se pregunta por el correo del dominio si hay alguien a quien deducirle el email.
    a_deducir = any(p.nombre.clave not in publicado_de for p in resultado.personas)
    if deducir and a_deducir and not recibe_correo(dominio_correo):
        deducir = False
        resultado.avisos.append(f"{dominio_correo} no recibe correo (sin MX): no se deduce ningún email")

    orden: list[str] | None = None  # se calcula una vez, solo si hace falta
    for p in resultado.personas:
        clave = p.nombre.clave
        if clave in publicado_de:
            if excluido(publicado_de[clave]):
                bajas.add(clave)
            else:
                resultado.emails.append({"email": publicado_de[clave], "persona": clave, "tipo": "personal",
                                         "origen": "publicado", "patron": None,
                                         "fuente": resultado.fuente_email.get(publicado_de[clave], "web")})
            continue
        if not deducir:
            continue
        if resultado.formato:
            intentos = [resultado.formato]
        else:
            if orden is None:
                orden = orden_formatos(dominio_correo) if orden_formatos else em.formatos_por_defecto()
            intentos = [(f, "punto") for f in orden][:max_candidatos]
        for formato, compuesto in intentos:
            local = em.local_para(formato, p.nombre, compuesto)
            if not local:
                continue
            email = f"{local}@{dominio_correo}"
            if excluido(email):
                bajas.add(clave)
                break
            resultado.emails.append({"email": email, "persona": clave, "tipo": "personal",
                                     "origen": "deducido", "patron": formato, "fuente": None})
    if bajas:
        resultado.personas = [p for p in resultado.personas if p.nombre.clave not in bajas]
        resultado.emails = [e for e in resultado.emails if e["persona"] not in bajas]
        resultado.avisos.append(f"{len(bajas)} persona(s) en la lista de exclusión: no se guardan")

    generico = elegir_generico([e for e in publicados if e not in set(publicado_de.values())], propios, dominio,
                               excluido, nombre, resultado.principales, resultado.cuentas)
    if generico:
        resultado.emails.append({"email": generico, "persona": None, "tipo": "generico", "origen": "publicado",
                                 "patron": None, "fuente": resultado.fuente_email.get(generico, "web")})


# --- 4. Guardar y ejecutar ------------------------------------------------------------------------

def guardar(con: sqlite3.Connection, empresa_id: int, resultado: ResultadoDecisores) -> None:
    """Sustituye las personas y los emails de la empresa sin perder la verificación de los que siguen."""
    ahora_ = ahora()
    existentes = {sin_tildes(f["nombre_completo"]): f for f in con.execute(
        "SELECT id, nombre_completo, nombre, apellido1, apellido2 FROM personas WHERE empresa_id = ?", (empresa_id,))}
    ids: dict[str, int] = {}
    for p in resultado.personas:
        metodo = p.metodo if p.metodo in METODOS_WEB else None  # la columna solo admite los de la web
        valores = (p.nombre.completo, p.nombre.nombre, p.nombre.apellido1, p.nombre.apellido2, p.cargo,
                   p.prioridad, int(p.dueno), metodo, p.confianza, p.url, ahora_, p.fuente, p.detalle)
        # La misma persona aunque ahora tenga el segundo apellido (lo aportó el BORME o el CSV): se actualiza,
        # no se borra, para no perder la verificación de su email.
        clave = p.nombre.clave if p.nombre.clave in existentes else next(
            (k for k, f in existentes.items() if misma_persona(
                Nombre(f["nombre_completo"], f["nombre"] or "", f["apellido1"] or "", f["apellido2"]), p.nombre)),
            None)
        if clave is not None:
            ids[p.nombre.clave] = existentes.pop(clave)["id"]
            con.execute(
                "UPDATE personas SET nombre_completo = ?, nombre = ?, apellido1 = ?, apellido2 = ?, cargo = ?,"
                " prioridad_cargo = ?, es_probable_dueno = ?, metodo_extraccion = ?, confianza = ?, url_origen = ?,"
                " extraida_en = ?, fuente = ?, detalle = ? WHERE id = ?", (*valores, ids[p.nombre.clave]))
        else:
            ids[p.nombre.clave] = con.execute(
                "INSERT INTO personas (empresa_id, nombre_completo, nombre, apellido1, apellido2, cargo,"
                " prioridad_cargo, es_probable_dueno, metodo_extraccion, confianza, url_origen, extraida_en,"
                " fuente, detalle) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (empresa_id, *valores)).lastrowid
    for fila in existentes.values():  # ya no aparecen en la web: se borran (y sus emails)
        con.execute("DELETE FROM personas WHERE id = ?", (fila["id"],))

    deseados = {e["email"]: e for e in resultado.emails}
    for (email,) in con.execute("SELECT email FROM emails WHERE empresa_id = ?", (empresa_id,)).fetchall():
        if email not in deseados:
            con.execute("DELETE FROM emails WHERE email = ?", (email,))
    for email, e in deseados.items():
        persona_id = ids.get(e["persona"]) if e["persona"] else None
        fila = con.execute("SELECT empresa_id FROM emails WHERE email = ?", (email,)).fetchone()
        fuente = e.get("fuente")
        if fila is None:
            con.execute("INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, patron, fuente)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (empresa_id, persona_id, email, e["tipo"], e["origen"], e["patron"], fuente))
        elif fila["empresa_id"] == empresa_id:
            con.execute("UPDATE emails SET persona_id = ?, tipo = ?, origen = ?, patron = ?, fuente = ? WHERE email = ?",
                        (persona_id, e["tipo"], e["origen"], e["patron"], fuente, email))
        else:
            resultado.avisos.append(f"{email} ya es de otra empresa")


@dataclass
class ResumenDecisores:
    procesadas: int = 0
    descargadas: int = 0  # empresas cuyas páginas internas se pidieron ahora
    paginas: int = 0
    peticiones: int = 0
    con_persona: int = 0
    personas: int = 0
    emails_publicados: int = 0  # emails de persona publicados tal cual
    deducidos: int = 0
    con_formato: int = 0
    genericos: int = 0
    sin_perfil_ok: int = 0
    excluidas: int = 0
    errores: int = 0
    ficha: bool = True
    de_otras_fuentes: int = 0  # personas elegidas que vienen del CSV, el BORME o Hunter
    genericos_csv: int = 0  # genéricos del CSV guardados en empresas cuya web no se puede analizar
    max_candidatos: int = 1


COLUMNAS_EMAIL = ("email", "emails", "e-mail", "e_mail", "correo", "correo_electronico", "mail")


def emails_del_csv(con: sqlite3.Connection, empresa_id: int) -> list[str]:
    """Emails de la columna Email del CSV de entrada (el de Google Maps la trae: los sacó de su web),
    con los mismos filtros que los de la web. Varios en una celda: "info@bar.es | bar@gmail.com"."""
    fila = con.execute("SELECT extra_json FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    extra = json.loads(fila["extra_json"] or "{}") if fila else {}
    salida: list[str] = []
    for columna, valor in extra.items():
        if clave_columna(columna) in COLUMNAS_EMAIL and isinstance(valor, str):
            salida += [e for e in em.extraer_emails(valor) if e not in salida]
    return salida


def emails_del_buscador(con: sqlite3.Connection, empresa_id: int) -> list[str]:
    """Los emails suyos que salieron en los resultados del buscador (`radar buscar-emails`)."""
    from radar.buscar_emails import emails_del_buscador as del_buscador

    return del_buscador(con, empresa_id)


def candidatos_de(con: sqlite3.Connection, empresa_id: int) -> tuple[list[Persona], str | None]:
    """Personas de otras fuentes (tabla candidatos) y el formato de email que dio Hunter, si lo dio."""
    personas = []
    for f in con.execute("SELECT * FROM candidatos WHERE empresa_id = ? ORDER BY id", (empresa_id,)):
        nombre = Nombre(f["nombre_completo"], f["nombre"], f["apellido1"], f["apellido2"])
        personas.append(Persona(nombre, f["cargo"], f["fuente"], _CONFIANZA_FUENTE[f["fuente"]], f["url_origen"],
                                es_cargo_de_dueno(f["cargo"]), detalle=f["detalle"], email=f["email"]))
    fila = con.execute("SELECT detalle FROM consultas WHERE empresa_id = ? AND servicio = 'hunter'"
                       " ORDER BY id DESC LIMIT 1", (empresa_id,)).fetchone()
    formato = fila["detalle"] if fila and fila["detalle"] in em.FORMATOS else None
    return personas, formato


def empresas_para_decisores(con: sqlite3.Connection, lote_id: int, limite: int | None = None
                            ) -> tuple[list[int], int, int]:
    """(empresas con perfil ok y no excluidas, cuántas no tienen perfil ok, cuántas excluidas)."""
    excluidas = set(empresas_excluidas(con, lote_id))
    filas = con.execute(
        "SELECT e.id, e.estado_perfil FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? ORDER BY e.id", (lote_id,)).fetchall()
    validas = [f for f in filas if f["id"] not in excluidas]
    empresas = [f["id"] for f in validas if f["estado_perfil"] == "ok"]
    if limite is not None:
        empresas = empresas[:limite]
    return empresas, len(validas) - len([f for f in validas if f["estado_perfil"] == "ok"]), len(excluidas)


def _necesita_descarga(con: sqlite3.Connection, empresa_id: int, forzar: bool) -> bool:
    """Sí con --forzar, si no hay tanda de páginas internas desde el último perfil (o desde que se pintó la
    portada con el navegador: sus enlaces pueden ser otros) o si la última se cortó."""
    if forzar:
        return True
    perfil = con.execute("SELECT MAX(id) AS id FROM paginas WHERE empresa_id = ? AND (tipo = 'robots'"
                         " OR (tipo = 'portada' AND cabeceras_json LIKE ?))",
                         (empresa_id, f'%"{CABECERA_NAVEGADOR}"%')).fetchone()["id"]
    marca = con.execute(
        "SELECT estado_http FROM paginas WHERE empresa_id = ? AND tipo = ? AND id > ? ORDER BY id DESC LIMIT 1",
        (empresa_id, MARCA_INTERNAS, perfil or 0)).fetchone()
    return marca is None or marca["estado_http"] is None


def ejecutar_decisores(con: sqlite3.Connection, lote_id: int, cliente: ClienteDescarga, cache_paginas: Cache, *,
                       limite: int | None = None, forzar: bool = False, max_candidatos: int = 1,
                       hoy: date | None = None, avisar: Callable[[str, str], None] = lambda *_: None
                       ) -> ResumenDecisores:
    inicio = ahora()
    cliente_lote = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = cargar_ficha(cliente_lote)
    empresas, sin_ok, excluidas = empresas_para_decisores(con, lote_id, limite)
    resumen = ResumenDecisores(sin_perfil_ok=sin_ok, excluidas=excluidas, ficha=ficha is not None,
                               max_candidatos=max_candidatos)
    cache_paginas.purgar(con)

    # 1. Descarga de páginas internas (solo las que no se pidieron desde el último perfil).
    pendientes = [i for i in empresas if _necesita_descarga(con, i, forzar)]
    if pendientes:
        resumen.descargadas = len(pendientes)
        asyncio.run(_descargar(con, pendientes, cliente, cache_paginas, resumen, avisar))

    # 2-4. Extracción, emails y señales de contacto (sin peticiones).
    _procesar(con, empresas, cache_paginas, ficha, cliente_lote, resumen, forzar=forzar, hoy=hoy, avisar=avisar)
    if limite is None:  # con --limite solo se tocan las empresas que se han procesado
        resumen.genericos_csv = genericos_sin_web(con, lote_id, avisar=avisar)

    with con:
        con.execute(
            "INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
            " VALUES ('decisores', ?, ?, ?, ?, ?, ?)",
            (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
             json.dumps(asdict(resumen), ensure_ascii=False)))
    return resumen


def genericos_sin_web(con: sqlite3.Connection, lote_id: int,
                      avisar: Callable[[str, str], None] = lambda *_: None) -> int:
    """Empresas con web que Radar no puede leer (antibots, caída, robots...) pero con emails en la columna
    Email del CSV o en los resultados del buscador (radar buscar-emails): se guarda su genérico, elegido con las
    mismas reglas, sin tocar personas ni otros emails.
    Devuelve cuántos genéricos nuevos."""
    excluidas = set(empresas_excluidas(con, lote_id))
    nuevos = 0
    filas = con.execute(
        "SELECT e.id, e.dominio, e.nombre FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NOT NULL AND COALESCE(e.estado_perfil, '') != 'ok' ORDER BY e.id",
        (lote_id,)).fetchall()
    for f in filas:
        if f["id"] in excluidas:
            continue
        del_csv = emails_del_csv(con, f["id"])
        publicados = del_csv + [e for e in emails_del_buscador(con, f["id"]) if e not in del_csv]
        if not publicados:
            continue
        propios = [e for e in publicados if _misma_marca(em.dominio_de(e), f["dominio"])]
        generico = elegir_generico(publicados, propios, f["dominio"], lambda e: email_excluido(con, e), f["nombre"])
        if generico is None or con.execute("SELECT 1 FROM emails WHERE empresa_id = ? AND tipo = 'generico'",
                                           (f["id"],)).fetchone():
            continue
        if con.execute("SELECT 1 FROM emails WHERE email = ?", (generico,)).fetchone():
            avisar(f["dominio"], f"{generico} ya es de otra empresa")
            continue
        with con:
            con.execute("INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, patron, fuente)"
                        " VALUES (?, NULL, ?, 'generico', 'publicado', NULL, ?)",
                        (f["id"], generico, "csv" if generico in del_csv else "buscador"))
        nuevos += 1
    return nuevos


def reprocesar(con: sqlite3.Connection, lote_id: int, empresas: list[int], cache_paginas: Cache, *,
               hoy: date | None = None, avisar: Callable[[str, str], None] = lambda *_: None) -> ResumenDecisores:
    """Repite la extracción de personas y emails de estas empresas sin descargar nada (tras `radar borme`
    o `radar hunter`), con el --max-candidatos de la última ejecución de `radar decisores`."""
    cliente_lote = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = cargar_ficha(cliente_lote)
    ultima = con.execute("SELECT resumen_json FROM ejecuciones WHERE fase = 'decisores' AND lote_id = ?"
                         " ORDER BY id DESC LIMIT 1", (lote_id,)).fetchone()
    anterior = json.loads(ultima["resumen_json"] or "{}") if ultima else {}
    resumen = ResumenDecisores(ficha=ficha is not None, max_candidatos=int(anterior.get("max_candidatos") or 1))
    _procesar(con, empresas, cache_paginas, ficha, cliente_lote, resumen, forzar=False, hoy=hoy, avisar=avisar)
    return resumen


def _procesar(con: sqlite3.Connection, empresas: list[int], cache_paginas: Cache, ficha: dict | None,
              cliente_lote: str, resumen: ResumenDecisores, *, forzar: bool, hoy: date | None,
              avisar: Callable[[str, str], None]) -> None:
    """Extracción, emails y señales de contacto de cada empresa, con lo ya descargado."""
    from radar.senales.catalogo import catalogo, desconocido
    from radar.senales.ejecucion import guardar_observacion

    max_personas = int((ficha or {}).get("max_personas_por_empresa") or MAX_PERSONAS)
    senales_contacto = {k: d for k, d in catalogo().items() if d.fase == "decisores"}
    for empresa_id in empresas:
        ctx = cargar_contexto(con, cache_paginas, empresa_id, ficha=ficha, cliente=cliente_lote, hoy=hoy)
        try:
            if ctx.falta_web():
                continue
            externos, formato_externo = candidatos_de(con, empresa_id)
            resultado = extraer(ctx, max_personas=max_personas, externos=externos, formato_externo=formato_externo,
                                emails_csv=emails_del_csv(con, empresa_id),
                                emails_buscador=emails_del_buscador(con, empresa_id))
            deducir_emails(resultado, ctx.dominio, max_candidatos=resumen.max_candidatos,
                           excluido=lambda e: email_excluido(con, e),
                           recibe_correo=lambda d: correo.recibe_correo(con, d),
                           orden_formatos=lambda d: orden_de_formatos(con, correo.proveedor_de(con, d))[0],
                           nombre=ctx.nombre)
        except Exception as error:  # una web rara no debe parar el lote
            resumen.errores += 1
            avisar(ctx.dominio or "?", f"error interno: {type(error).__name__}: {error}")
            continue
        ctx.memo["decisores"] = resultado
        with con:
            guardar(con, empresa_id, resultado)
            for id_senal, definicion in senales_contacto.items():
                try:
                    obs = definicion.funcion(ctx)
                except Exception as error:
                    resumen.errores += 1
                    obs = desconocido(f"error interno: {type(error).__name__}: {error}")
                guardar_observacion(con, empresa_id, id_senal, obs, forzar)
        resumen.procesadas += 1
        resumen.personas += len(resultado.personas)
        resumen.con_persona += bool(resultado.personas)
        resumen.de_otras_fuentes += sum(p.fuente != "web" for p in resultado.personas)
        resumen.con_formato += resultado.formato is not None
        for e in resultado.emails:
            if e["tipo"] == "generico":
                resumen.genericos += 1
            elif e["origen"] == "publicado":
                resumen.emails_publicados += 1
            else:
                resumen.deducidos += 1


async def _descargar(con, empresas, cliente, cache_paginas, resumen, avisar) -> None:
    semaforo = asyncio.Semaphore(EMPRESAS_EN_PARALELO)

    async with cliente:
        async def una(empresa_id: int) -> None:
            ctx = cargar_contexto(con, cache_paginas, empresa_id)
            if ctx.falta_web():
                return
            try:
                async with semaforo:
                    descarga = await descargar_internas(cliente, ctx)
            except Exception as error:  # una web rara no debe parar el lote
                resumen.errores += 1
                avisar(ctx.dominio, f"error interno: {type(error).__name__}: {error}")
                return
            paginas, notas = descarga.paginas, descarga.notas
            with con:
                # La marca abre la tanda: el contexto solo usa las páginas internas posteriores a ella.
                # Su estado_http es 200 si la tanda se completó y NULL si se cortó (la próxima vez se repite).
                cache_paginas.guardar(con, empresa_id, ctx.portada.url, MARCA_INTERNAS,
                                      200 if descarga.completa else None, b"")
                for p in paginas:
                    cache_paginas.guardar(con, empresa_id, p.url, p.tipo, p.estado_http, p.cuerpo, p.cabeceras)
            resumen.paginas += sum(1 for p in paginas if p.cuerpo)
            utiles = ", ".join(p.tipo for p in paginas if p.cuerpo) or "ninguna página interna"
            avisar(ctx.dominio, utiles + (f" ({'; '.join(notas)})" if notas else ""))

        await asyncio.gather(*(una(i) for i in empresas))
        resumen.peticiones = cliente.peticiones
