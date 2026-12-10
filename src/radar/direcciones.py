"""Dirección física de cada empresa, sacada de su propia web (docs/03, apartado 4).

No descarga nada: lee las páginas que ya bajaron `radar perfil` (portada) y `radar decisores`
(contacto, aviso legal, privacidad, equipo). Por orden de fiabilidad:

1. Datos estructurados (schema.org `PostalAddress` y `geo`, en JSON-LD o microdatos). Confianza alta.
2. Mapas incrustados o enlazados en la web (Google Maps, OpenStreetMap, Apple Maps): sus coordenadas
   y, si lo trae, el texto de la dirección. Solo se lee la URL que está en el HTML de la empresa; el
   mapa no se visita (docs/05). Confianza alta.
3. El texto: un código postal que existe, con el tipo de vía delante ("C/", "Avda.") o el municipio
   detrás, en contacto, portada o aviso legal (la LSSI obliga a publicar el domicilio). Confianza media.

El código postal y el municipio se comprueban con los datos del INE (src/radar/geo.py): un código que no
existe no cuenta, y el municipio tiene que ser uno de los de ese código.

Minimización (docs/05): en el aviso legal o la privacidad de un autónomo el domicilio suele ser su casa.
De esas páginas solo se guarda la calle si el titular es una sociedad; si no, solo el código postal y el
municipio. Las direcciones publicadas como la del negocio (schema.org, contacto, mapa) sí se guardan.
"""

import json
import math
import re
import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from urllib.parse import parse_qs, unquote_plus, urljoin, urlsplit

from bs4 import BeautifulSoup

from radar import geo
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.senales.contexto import Contexto, PaginaGuardada, cargar_contexto, compactar

PAGINAS_LEGALES = ("aviso_legal", "privacidad")
ORDEN_PAGINAS = ("contacto", "portada", "equipo", "aviso_legal", "privacidad")
MAX_CALLE = 90
MAX_EVIDENCIA = 200
MAX_DISTANCIA_KM = 60  # coordenadas a más distancia del municipio de la dirección: son de otro sitio

_VIA = re.compile(
    r"(?<![\w/])(?:c/|c\.\s|calle|avda\.?|av\.|avenida|avinguda|plaza|pza\.?|pl\.|pla[çc]a|paseo|passeig|"
    r"p[º°]\.?|ctra\.?|carretera|camino|cam[ií]|ronda|traves[ií]a|urb\.|urbanizaci[óo]n|pol[ií]gono|pol\.|"
    r"parque empresarial|gran v[ií]a|glorieta|rambla|carrer|partida|paraje|bulevar|alameda|cuesta|"
    r"callej[oó]n|edificio|centro comercial)(?=[\s.])", re.I)
_CP = re.compile(r"(?<![\d.,/])(?P<etiqueta>(?:c\.\s?p\.?|cp|código postal)[:.\s]*)?"
                 r"(?P<cp>(?:0[1-9]|[1-4]\d|5[0-2])\d{3})(?!\d|,\d|\.\d)", re.I)
_NO_ES_CP = re.compile(r"^\s*(?:€|eur|euros|m2|m²|metros|habitantes|personas|clientes|seguidores|visitas|"
                       r"unidades|pacientes|km|kg|kwh|kw|w\b|\+)", re.I)
_CORTE_MUNICIPIO = re.compile(r"[(,.|·•\n;:\[\]\d]|\s[-–—]\s|\s(?:tel|tlf|teléfono|telf|email|e-mail|móvil|"
                              r"horario|españa|spain|fax|whatsapp)\b", re.I)
_DE_LA_VIA = re.compile(r"^(?:dirección|direccion|domicilio(?: social)?|ubicación|estamos en|sede|oficinas?)"
                        r"\s*:?\s*", re.I)

# Coordenadas en las URL de los mapas.
_LON_LAT_GOOGLE = re.compile(r"!2d(-?\d{1,3}\.\d+)!3d(-?\d{1,3}\.\d+)")  # mapa incrustado (pb=...)
_LAT_LON_GOOGLE = re.compile(r"!3d(-?\d{1,3}\.\d+)!4d(-?\d{1,3}\.\d+)")  # ficha de un sitio
_ARROBA = re.compile(r"@(-?\d{1,3}\.\d+),(-?\d{1,3}\.\d+)")
_PAR = re.compile(r"^\s*(-?\d{1,3}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*$")
_OSM_MAPA = re.compile(r"#map=\d+/(-?\d{1,3}\.\d+)/(-?\d{1,3}\.\d+)")
_HOSTS_MAPA = ("google.", "openstreetmap.org", "maps.apple.com", "waze.com", "bing.com")


@dataclass
class Direccion:
    calle: str | None = None
    codigo_postal: str | None = None
    municipio: str | None = None
    provincia: str | None = None
    lat: float | None = None
    lon: float | None = None
    precision: str | None = None  # exacta (coordenadas) | municipio (centro del término municipal)
    metodo: str = "texto"         # schema | mapa | texto | maps (su ficha de Google Maps): de dónde sale
    confianza: str = "media"
    evidencia: str = ""
    url: str | None = None
    notas: list[str] = field(default_factory=list)

    def texto(self) -> str:
        partes = [self.calle, " ".join(p for p in (self.codigo_postal, self.municipio) if p)]
        if self.provincia and self.provincia != self.municipio:
            partes.append(f"({self.provincia})")
        return ", ".join(p for p in partes if p).replace(", (", " (")


@dataclass
class _Coordenadas:
    lat: float
    lon: float
    metodo: str  # schema | mapa
    evidencia: str
    url: str


# --- Comprobaciones --------------------------------------------------------------------------------

def _numero(valor) -> float | None:
    try:
        return float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _coordenadas(lat, lon) -> tuple[float, float] | None:
    lat, lon = _numero(lat), _numero(lon)
    if lat is None or lon is None or not geo.en_espana(lat, lon):
        return None
    if abs(lat) < 1 and abs(lon) < 1:
        return None  # 0,0: valor por defecto de algunas plantillas
    return round(lat, 6), round(lon, 6)


def distancia_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _limpiar_calle(texto: str) -> str | None:
    calle = _DE_LA_VIA.sub("", compactar(texto)).strip(" ,;-–—|·•")
    if len(calle) < 4 or not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3}", calle):
        return None
    if len(calle) > MAX_CALLE:
        calle = calle[:MAX_CALLE].rsplit(" ", 1)[0] + "…"
    return calle


def _municipio_tras(texto: str, cp: str) -> geo.Municipio | None:
    """El municipio que va detrás del código postal ("30001 Murcia (Murcia)"), si es uno de los suyos."""
    trozo = _CORTE_MUNICIPIO.split(texto.lstrip(" ,-–—"), maxsplit=1)[0]
    palabras = trozo.split()[:5]
    del_cp = geo.municipios_de_cp(cp)
    for n in range(len(palabras), 0, -1):
        m = geo.buscar_municipio(" ".join(palabras[:n]), cp=cp)
        if m is not None and m in del_cp:
            return m
    return None


# --- 1. schema.org ---------------------------------------------------------------------------------

def _objetos_jsonld(sopa: BeautifulSoup):
    for script in sopa.find_all("script", type=lambda t: t and "ld+json" in t.lower()):
        try:
            datos = json.loads(script.string or script.get_text() or "")
        except (ValueError, TypeError):
            continue
        pila = [datos]
        while pila:
            x = pila.pop()
            if isinstance(x, dict):
                yield x
                pila.extend(x.values())
            elif isinstance(x, list):
                pila.extend(x)


def _de_postal(direccion: dict, url: str) -> Direccion | None:
    cp = geo.normalizar_cp(str(direccion.get("postalCode") or "").strip()[:5])
    municipio = direccion.get("addressLocality")
    pais = str(direccion.get("addressCountry") or "").lower()
    if isinstance(direccion.get("addressCountry"), dict):
        pais = str(direccion["addressCountry"].get("name") or "").lower()
    if pais and pais not in ("es", "esp", "españa", "espana", "spain"):
        return None
    if cp and not geo.cp_existe(cp):
        cp = None
    m = geo.municipio_de(cp, municipio if isinstance(municipio, str) else None,
                         direccion.get("addressRegion") if isinstance(direccion.get("addressRegion"), str) else None)
    if cp is None and m is None:
        return None
    calle = direccion.get("streetAddress")
    calle = _limpiar_calle(calle) if isinstance(calle, str) else None
    evidencia = json.dumps({k: v for k, v in direccion.items() if not k.startswith("@")}, ensure_ascii=False)
    return Direccion(calle, cp, m.nombre if m else None, m.provincia if m else None, metodo="schema",
                     confianza="alta", evidencia=evidencia[:MAX_EVIDENCIA], url=url)


def de_schema(pagina: PaginaGuardada, sopa: BeautifulSoup) -> tuple[list[Direccion], list[_Coordenadas]]:
    direcciones, coordenadas = [], []
    for obj in _objetos_jsonld(sopa):
        tipo = obj.get("@type")
        if isinstance(obj.get("address"), dict):
            if d := _de_postal(obj["address"], pagina.url):
                direcciones.append(d)
        elif tipo == "PostalAddress" or (isinstance(tipo, list) and "PostalAddress" in tipo):
            if d := _de_postal(obj, pagina.url):
                direcciones.append(d)
        geo_obj = obj.get("geo") if isinstance(obj.get("geo"), dict) else obj if tipo == "GeoCoordinates" else None
        if geo_obj and (c := _coordenadas(geo_obj.get("latitude"), geo_obj.get("longitude"))):
            coordenadas.append(_Coordenadas(*c, "schema", f"schema.org geo: {c[0]}, {c[1]}", pagina.url))
    # Microdatos: itemprop="postalCode", "addressLocality", "streetAddress", "latitude", "longitude".
    for bloque in sopa.find_all(attrs={"itemtype": re.compile(r"PostalAddress", re.I)}):
        valores = {}
        for etiqueta in bloque.find_all(attrs={"itemprop": True}):
            valores[etiqueta["itemprop"]] = etiqueta.get("content") or compactar(etiqueta.get_text(" "))
        if d := _de_postal(valores, pagina.url):
            direcciones.append(d)
    lat = sopa.find(attrs={"itemprop": "latitude"})
    lon = sopa.find(attrs={"itemprop": "longitude"})
    if lat and lon and (c := _coordenadas(lat.get("content") or lat.get_text(), lon.get("content") or lon.get_text())):
        coordenadas.append(_Coordenadas(*c, "schema", f"microdatos geo: {c[0]}, {c[1]}", pagina.url))
    return direcciones, coordenadas


# --- 2. Mapas --------------------------------------------------------------------------------------

def coordenadas_de_url(url: str) -> tuple[float, float] | None:
    """Coordenadas que lleva la URL de un mapa (no se visita)."""
    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    if not any(h in host for h in _HOSTS_MAPA) or ("google." in host and "/maps" not in partes.path
                                                    and not host.startswith("maps.")):
        return None
    texto = unquote_plus(url)
    if m := _LAT_LON_GOOGLE.search(texto):
        return _coordenadas(m.group(1), m.group(2))
    if m := _LON_LAT_GOOGLE.search(texto):
        return _coordenadas(m.group(2), m.group(1))
    consulta = parse_qs(partes.query)
    for clave in ("q", "ll", "center", "query", "daddr", "destination", "sll", "marker"):
        for valor in consulta.get(clave, []):
            if m := _PAR.match(valor):
                return _coordenadas(m.group(1), m.group(2))
    if "mlat" in consulta and "mlon" in consulta:
        return _coordenadas(consulta["mlat"][0], consulta["mlon"][0])
    if m := _ARROBA.search(texto) or _OSM_MAPA.search(texto):
        return _coordenadas(m.group(1), m.group(2))
    return None


def texto_de_url(url: str) -> str | None:
    """La dirección escrita en la URL de un mapa (`?q=Calle Mayor 5, 30001 Murcia`), si la trae."""
    consulta = parse_qs(urlsplit(url).query)
    for clave in ("q", "query", "daddr", "destination", "address"):
        for valor in consulta.get(clave, []):
            if not _PAR.match(valor) and _CP.search(valor):
                return valor
    return None


def de_mapas(pagina: PaginaGuardada, sopa: BeautifulSoup) -> tuple[list[Direccion], list[_Coordenadas]]:
    direcciones, coordenadas = [], []
    urls = [e.get("src") or e.get("data-src") for e in sopa.find_all("iframe")]
    urls += [a.get("href") for a in sopa.find_all("a", href=True)]
    for url in urls:
        if not url:
            continue
        url = urljoin(pagina.url, url.strip())
        if c := coordenadas_de_url(url):
            host = urlsplit(url).hostname or ""
            coordenadas.append(_Coordenadas(*c, "mapa", f"mapa de {host} en la web: {c[0]}, {c[1]}", pagina.url))
        if (texto := texto_de_url(url)) and (d := de_texto(texto, pagina.url, "mapa")):
            direcciones.extend(d)
    return direcciones, coordenadas


# --- 3. Texto --------------------------------------------------------------------------------------

def de_texto(texto: str, url: str, metodo: str = "texto") -> list[Direccion]:
    """Direcciones de un texto: código postal que existe, con tipo de vía delante o municipio detrás."""
    texto = compactar(texto)
    salida = []
    for m in _CP.finditer(texto):
        cp = m.group("cp")
        despues = texto[m.end():m.end() + 80]
        if _NO_ES_CP.match(despues) or not geo.cp_existe(cp):
            continue
        antes = texto[max(0, m.start() - 160):m.start()]
        vias = list(_VIA.finditer(antes))
        calle = _limpiar_calle(antes[vias[-1].start():]) if vias else None
        municipio = _municipio_tras(despues, cp)
        if calle is None and municipio is None and not m.group("etiqueta"):
            continue  # un número de cinco cifras suelto no es una dirección
        if municipio is None:
            municipio = geo.municipio_de(cp)  # el código solo sirve a un municipio: es ese
        inicio = m.start() - (len(antes) - vias[-1].start()) if vias else m.start()
        evidencia = texto[max(0, inicio):m.end() + 40].strip()
        salida.append(Direccion(calle, cp, municipio.nombre if municipio else None,
                                municipio.provincia if municipio else geo.provincia_por_cp(cp), metodo=metodo,
                                confianza="media" if metodo == "texto" else "alta",
                                evidencia=evidencia[:MAX_EVIDENCIA], url=url))
    return salida


def _visible(sopa: BeautifulSoup) -> str:
    copia = BeautifulSoup(str(sopa), "lxml")
    for etiqueta in copia(["script", "style", "noscript", "template", "svg", "iframe"]):
        etiqueta.decompose()
    for br in copia.find_all("br"):
        br.replace_with(", ")
    return compactar(copia.get_text(" "))


def _titular_es_sociedad(texto: str, url: str) -> bool:
    from radar.decisores import datos_legales

    return datos_legales(texto, url)[1] is not None


# --- Junta ---------------------------------------------------------------------------------------

def _paginas(ctx: Contexto) -> list[PaginaGuardada]:
    paginas = ([ctx.portada] if ctx.portada and ctx.portada.cuerpo else []) + ctx.internas_de(*ORDEN_PAGINAS)
    return sorted(paginas, key=lambda p: ORDEN_PAGINAS.index(p.tipo) if p.tipo in ORDEN_PAGINAS else 9)


def _rango(d: Direccion, tipo: str) -> tuple:
    metodo = {"schema": 0, "mapa": 1, "texto": 2}[d.metodo]
    return (metodo, tipo in PAGINAS_LEGALES, d.calle is None, d.municipio is None, ORDEN_PAGINAS.index(tipo)
            if tipo in ORDEN_PAGINAS else 9)


def extraer(ctx: Contexto) -> Direccion | None:
    """La mejor dirección de la web de la empresa, o None si no publica ninguna reconocible."""
    candidatas: list[tuple[Direccion, str]] = []
    coordenadas: list[_Coordenadas] = []
    for pagina in _paginas(ctx):
        sopa = BeautifulSoup(pagina.texto[:2_000_000], "lxml")
        texto = _visible(sopa)
        encontradas, de_pagina = de_texto(texto, pagina.url), []
        for funcion in (de_schema, de_mapas):
            d, c = funcion(pagina, sopa)
            encontradas += d
            de_pagina += c
        if pagina.tipo in PAGINAS_LEGALES and (encontradas or de_pagina) \
                and not _titular_es_sociedad(texto, pagina.url):
            # Es el domicilio de una persona: ni su calle ni sus coordenadas (minimización, docs/05).
            de_pagina = []
            for d in encontradas:
                if d.calle:
                    d.calle = None
                    d.evidencia = f"{d.codigo_postal} {d.municipio or ''}".strip()
                    d.notas.append("calle no guardada: el titular del aviso legal no es una sociedad")
        candidatas += [(x, pagina.tipo) for x in encontradas]
        coordenadas += de_pagina

    elegida = min(candidatas, key=lambda x: _rango(*x))[0] if candidatas else None
    municipio = geo.municipio_de(elegida.codigo_postal, elegida.municipio) if elegida else None
    for c in coordenadas:  # las de schema.org primero
        if municipio and distancia_km(c.lat, c.lon, municipio.lat, municipio.lon) > MAX_DISTANCIA_KM:
            continue  # el mapa es de otra sede o de otra cosa
        if elegida is None:
            cercano = geo.municipio_cercano(c.lat, c.lon)
            elegida = Direccion(None, None, cercano.nombre if cercano else None,
                                cercano.provincia if cercano else None, metodo=c.metodo, confianza="alta",
                                evidencia=c.evidencia, url=c.url)
            if cercano:
                elegida.notas.append(f"municipio por cercanía a las coordenadas ({cercano.nombre})")
        elegida.lat, elegida.lon, elegida.precision = c.lat, c.lon, "exacta"
        if c.evidencia not in elegida.evidencia:
            elegida.evidencia = (elegida.evidencia + " · " + c.evidencia).strip(" ·")[:MAX_EVIDENCIA * 2]
        break
    if elegida and elegida.precision is None:
        m = municipio or geo.municipio_de(elegida.codigo_postal, elegida.municipio, elegida.provincia)
        if m:
            elegida.lat, elegida.lon, elegida.precision = m.lat, m.lon, "municipio"
    return elegida


# --- Base de datos ---------------------------------------------------------------------------------

def guardar(con: sqlite3.Connection, empresa_id: int, d: Direccion | None) -> None:
    """Sustituye la dirección de la empresa (o la borra si su web ya no publica ninguna, salvo la de su ficha de
    Google Maps, que no sale de la web)."""
    if d is None:
        con.execute("DELETE FROM direcciones WHERE empresa_id = ? AND metodo != 'maps'", (empresa_id,))
        return
    con.execute(
        "INSERT INTO direcciones (empresa_id, calle, codigo_postal, municipio, provincia, lat, lon, precision,"
        " metodo, confianza, evidencia, url_origen, notas, obtenida_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(empresa_id) DO UPDATE SET calle = excluded.calle, codigo_postal = excluded.codigo_postal,"
        " municipio = excluded.municipio, provincia = excluded.provincia, lat = excluded.lat, lon = excluded.lon,"
        " precision = excluded.precision, metodo = excluded.metodo, confianza = excluded.confianza,"
        " evidencia = excluded.evidencia, url_origen = excluded.url_origen, notas = excluded.notas,"
        " obtenida_en = excluded.obtenida_en",
        (empresa_id, d.calle, d.codigo_postal, d.municipio, d.provincia, d.lat, d.lon, d.precision, d.metodo,
         d.confianza, d.evidencia, d.url, "; ".join(d.notas) or None, ahora()))


def direcciones_de(con: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    marcas = ",".join("?" * len(ids))
    return {f["empresa_id"]: dict(f) for f in
            con.execute(f"SELECT * FROM direcciones WHERE empresa_id IN ({marcas})", list(ids))}


@dataclass
class ResumenDirecciones:
    procesadas: int = 0
    con_direccion: int = 0
    con_calle: int = 0
    exactas: int = 0       # con coordenadas de su web
    sin_web: int = 0       # perfil distinto de ok o sin portada guardada
    de_maps: int = 0       # la web tenía otra, pero se queda la de su ficha de Google Maps (en la zona)
    errores: int = 0


def empresas_para_direcciones(con: sqlite3.Connection, lote_id: int, limite: int | None = None) -> list[int]:
    filas = con.execute("SELECT e.id FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
                        " WHERE le.lote_id = ? AND e.dominio IS NOT NULL ORDER BY e.id", (lote_id,)).fetchall()
    ids = [f["id"] for f in filas]
    return ids[:limite] if limite is not None else ids


def zona_del_lote(con: sqlite3.Connection, lote_id: int) -> set[int]:
    """Los códigos de provincia donde trabaja el cliente del lote (los de sus servicios con zona), o vacío."""
    from radar.automatico import provincias_del_cliente
    from radar.config import cargar_ficha
    from radar.zonas import codigo_provincia

    lote = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()
    ficha = cargar_ficha(lote["cliente"]) if lote and lote["cliente"] else None
    codigos = {codigo_provincia(p) for p in provincias_del_cliente(ficha or {})}
    return {c for c in codigos if c is not None}


def provincia_de(d: Direccion | dict) -> int | None:
    """El código de provincia de una dirección: por su código postal, su provincia o sus coordenadas."""
    from radar.zonas import codigo_provincia

    campo = d.get if isinstance(d, dict) else (lambda nombre: getattr(d, nombre))
    cp = campo("codigo_postal")
    if cp and len(cp) == 5 and cp.isdigit():
        return int(cp[:2])
    if campo("provincia") and (codigo := codigo_provincia(campo("provincia"))):
        return codigo
    if campo("lat") is not None and campo("lon") is not None:
        m = geo.municipio_cercano(campo("lat"), campo("lon"))
        return codigo_provincia(m.provincia) if m else None
    return None


def direccion_de_maps(con: sqlite3.Connection, empresa_id: int) -> Direccion | None:
    """La dirección de la ficha de Google Maps de la empresa: la guardada o, si la web la sustituyó, la de su ficha."""
    from radar.maps import _direccion

    for n in con.execute("SELECT * FROM maps_negocios WHERE empresa_id = ? ORDER BY ficha_en IS NULL, id",
                         (empresa_id,)):
        if (d := _direccion(dict(n))) is not None:
            return d
    return None


def gana_la_web(de_maps: dict, de_web: Direccion, zona: set[int]) -> bool:
    """Si la dirección de la web sustituye a la de la ficha de Google Maps (decisión del usuario, 2026-12-10).
    La de Maps es la del local que se ve en el mapa; la de la web a menudo es la de la central de una franquicia
    («Best House Ontinyent» → Paseo de la Castellana, Madrid). Solo gana la web si la de Maps queda fuera de la zona
    de trabajo del cliente y la suya dentro."""
    return bool(zona) and provincia_de(de_maps) not in zona and provincia_de(de_web) in zona


def procesar_empresa(con: sqlite3.Connection, cache_paginas: Cache, empresa_id: int,
                     resumen: ResumenDirecciones, zona: set[int] | None = None) -> Direccion | None:
    ctx = cargar_contexto(con, cache_paginas, empresa_id)
    if ctx.falta_web():
        resumen.sin_web += 1
        return None
    d = extraer(ctx)
    de_maps = direccion_de_maps(con, empresa_id)
    if d is not None and de_maps is not None and not gana_la_web(vars(de_maps), d, zona or set()):
        with con:
            guardar(con, empresa_id, de_maps)  # se queda (o vuelve) la de su ficha de Google Maps
        resumen.procesadas += 1
        resumen.de_maps += 1
        return None
    with con:
        guardar(con, empresa_id, d)
    resumen.procesadas += 1
    if d:
        resumen.con_direccion += 1
        resumen.con_calle += d.calle is not None
        resumen.exactas += d.precision == "exacta"
    return d


def ejecutar_direcciones(con: sqlite3.Connection, lote_id: int, cache_paginas: Cache, *, limite: int | None = None,
                         avisar: Callable[[str, str], None] = lambda *_: None) -> ResumenDirecciones:
    inicio = ahora()
    resumen = ResumenDirecciones()
    zona = zona_del_lote(con, lote_id)
    for empresa_id in empresas_para_direcciones(con, lote_id, limite):
        dominio = con.execute("SELECT dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()["dominio"]
        try:
            d = procesar_empresa(con, cache_paginas, empresa_id, resumen, zona)
        except Exception as error:  # una web rara no debe parar el lote
            resumen.errores += 1
            avisar(dominio, f"error interno: {type(error).__name__}: {error}")
            continue
        if d is not None:
            avisar(dominio, d.texto() or "coordenadas sin dirección")
    with con:
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES ('direcciones', ?, ?, ?, ?, ?, ?)",
                    (lote_id, inicio, ahora(), resumen.procesadas, resumen.errores,
                     json.dumps(asdict(resumen), ensure_ascii=False)))
    return resumen
