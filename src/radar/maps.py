"""Google Maps con la extensión de Maps (docs/06, ampliación 20; reglas en docs/05).

Decidido por el usuario el 2026-12-09 con el visto bueno del abogado: solo información pública del negocio
(nombre, enlace de su ficha, web, dirección, si está cerrado y, por decisión del usuario, teléfono y tipo de
negocio). Nunca reseñas, valoraciones, fotos, horarios ni personas: aunque la extensión mandara más, aquí solo se
leen esos campos.

Dos usos, en la misma cola de la extensión:
1. **Completar un lote** que viene de Google Maps: abre la ficha de cada empresa (el enlace está en su CSV). Si
   está cerrada definitivamente, la empresa sale descartada al puntuar; si le faltan, se rellenan su web, su
   teléfono, su tipo de negocio y su dirección (con sus coordenadas exactas).
2. **Buscar negocios** de un tipo en una ciudad. Maps solo enseña lo que hay cerca de donde se busca, así que la
   ciudad se recorre punto a punto (una rejilla alrededor de su centro). Todo va a una base propia
   (`maps_negocios`), uno por ficha, sin repetir; desde el panel se crea un lote con los que aún no están en Radar.
"""

import csv
import io
import json
import math
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote, urlsplit

from radar import geo
from radar.db import ahora
from radar.dominios import normalizar_dominio, plataforma_de
from radar.errores import ErrorRadar

ESTADOS = ("abierto", "cerrado_temporal", "cerrado_definitivo")
ZOOM = 15
VALIDEZ_FICHA_DIAS = 90       # una ficha leída vale 90 días; después se vuelve a mirar (por si ha cerrado)
MAX_NEGOCIOS = 300            # negocios que se aceptan de una búsqueda
MAX_CONSULTAS = 10            # tipos de negocio por tanda
MAX_PUNTOS = 200              # puntos por ciudad y tipo
MAX_RADIO_KM = 40
MIN_PASO_KM = 0.5
# Rejilla recursiva (migración 024): una búsqueda cuya lista no llegó al final se divide en cuatro con un zoom más.
MAX_NIVEL = 3                 # zoom 15 → 18 como mucho (una vista de unos 700 × 400 m)
MIN_PARA_DIVIDIR = 15         # con menos negocios en la lista, no hay más que buscar ahí
# Con más zoom Maps no acota la lista a lo que se ve: el 2026-12-10 el nivel 1 daba 50 negocios por búsqueda pero
# 0,5 nuevos (el nivel 0, 6,9) y el 97 % se volvía a dividir. Una búsqueda que trae menos nuevos no se divide.
MIN_NUEVOS_PARA_DIVIDIR = 2
VISTA_PX = (1500, 900)        # ancho y alto aproximados del mapa en la pestaña (sin la lista de la izquierda)
_CUADRANTES = (("noreste", 1, 1), ("noroeste", 1, -1), ("suroeste", -1, -1), ("sureste", -1, 1))
CAMPO_URL = "Google Maps URL"  # columna del CSV con el enlace a la ficha (también se busca en las demás)

_ID_MAPS = re.compile(r"!1s(0x[0-9a-f]{1,16}:0x[0-9a-f]{1,16})", re.I)
_COORDENADAS = re.compile(r"!3d(-?\d{1,3}\.\d+)!4d(-?\d{1,3}\.\d+)")
_HOST_MAPS = re.compile(r"^(?:www\.)?google\.[a-z]{2,3}(?:\.[a-z]{2})?$")
_TELEFONO = re.compile(r"^[+\d][\d\s().-]{5,24}$")


# --- Enlaces de Google Maps --------------------------------------------------------------------------

def id_de_url(url: str | None) -> str | None:
    """El identificador de la ficha (0x…:0x…), que va en su enlace; None si no lo lleva."""
    m = _ID_MAPS.search(url or "")
    return m.group(1).lower() if m else None


def coordenadas_de_url(url: str | None) -> tuple[float, float] | None:
    m = _COORDENADAS.search(url or "")
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def es_ficha(url: str | None) -> bool:
    """Enlace a la ficha de un negocio en Google Maps (https://www.google.<dominio>/maps/place/…)."""
    partes = urlsplit(url or "")
    return (partes.scheme == "https" and bool(_HOST_MAPS.match(partes.hostname or ""))
            and partes.path.startswith("/maps/place/") and id_de_url(url) is not None)


def url_limpia(url: str) -> str:
    """El enlace sin parámetros (los de Google cambian en cada visita) y en www.google.com. El identificador de la
    ficha va en la ruta (/maps/place/<nombre>/data=…!1s0x…:0x…), así que se conserva."""
    partes = urlsplit(url)
    return f"https://www.google.com{partes.path}"


def url_busqueda(consulta: str, lat: float, lon: float, zoom: int = ZOOM) -> str:
    return f"https://www.google.com/maps/search/{quote(consulta)}/@{lat:.5f},{lon:.5f},{zoom}z?hl=es"


def url_de_empresa(extra_json: str | None) -> str | None:
    """El enlace a la ficha de Maps que traía la fila del CSV (columna «Google Maps URL» u otra)."""
    if not extra_json:
        return None
    extra = json.loads(extra_json)
    valores = [extra.get(CAMPO_URL)] + [v for k, v in extra.items() if k != CAMPO_URL]
    return next((url_limpia(v) for v in valores if isinstance(v, str) and es_ficha(v)), None)


# --- Lo que manda la extensión ------------------------------------------------------------------------

def _texto(valor, maximo: int) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ErrorRadar("Dato no válido: texto")
    texto = " ".join(valor.split())
    return texto[:maximo] or None


def _web(valor) -> str | None:
    """La web del negocio. Maps a veces la pasa por su redirección (google.com/url?q=…): se saca la de dentro."""
    url = _texto(valor, 500)
    if url is None:
        return None
    partes = urlsplit(url)
    if partes.scheme not in ("http", "https") or not partes.hostname:
        return None
    if _HOST_MAPS.match(partes.hostname):
        dentro = (parse_qs(partes.query).get("q") or parse_qs(partes.query).get("url") or [None])[0]
        return _web(dentro) if dentro and not _HOST_MAPS.match(urlsplit(dentro).hostname or "") else None
    return url


def negocio_valido(datos) -> dict:
    """Los campos que se guardan de un negocio, comprobados. Lo demás que llegue se ignora."""
    if not isinstance(datos, dict):
        raise ErrorRadar("Dato no válido: negocio")
    url = datos.get("url")
    if not isinstance(url, str) or len(url) > 2000 or not es_ficha(url):
        raise ErrorRadar("Dato no válido: el enlace no es de una ficha de Google Maps")
    nombre = limpiar_nombre(_texto(datos.get("nombre"), 200))
    if not nombre:
        raise ErrorRadar("Dato no válido: negocio sin nombre")
    telefono = _texto(datos.get("telefono"), 30)
    if telefono and not _TELEFONO.match(telefono):
        telefono = None
    estado = datos.get("estado") or "abierto"
    if estado not in ESTADOS:
        raise ErrorRadar("Dato no válido: estado del negocio")
    coordenadas = coordenadas_de_url(url)
    lat, lon = datos.get("lat"), datos.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and -90 <= lat <= 90 and -180 <= lon <= 180:
        coordenadas = (float(lat), float(lon))
    return {"id_maps": id_de_url(url), "nombre": nombre, "url": url_limpia(url), "web": _web(datos.get("web")),
            "telefono": telefono, "direccion": _sin_valoracion(_texto(datos.get("direccion"), 300)),
            "tipo": _texto(datos.get("tipo"), 100), "estado": estado,
            "lat": coordenadas[0] if coordenadas else None, "lon": coordenadas[1] if coordenadas else None}


def _digitos(telefono: str | None) -> str:
    return re.sub(r"\D", "", telefono or "")[-9:]


# Lo que el navegador añade al nombre de un enlace ya visitado en la lista de resultados («Franco·Enlace visitado»).
_ENLACE_VISITADO = re.compile(r"\s*·?\s*(Enlace visitado|Visited link)\s*$", re.IGNORECASE)


def _sin_valoracion(direccion: str | None) -> str | None:
    return None if direccion and _VALORACION.match(direccion) else direccion


def limpiar_nombre(nombre: str | None) -> str | None:
    if not nombre:
        return nombre
    return _ENLACE_VISITADO.sub("", nombre).strip() or None


def empresa_de(con: sqlite3.Connection, n: dict) -> int | None:
    """La empresa de Radar que es este negocio: la que trae su ficha en el CSV, la de su web o la de su teléfono."""
    fila = con.execute("SELECT id FROM empresas WHERE extra_json LIKE ? ORDER BY id LIMIT 1",
                       (f"%{n['id_maps']}%",)).fetchone()
    if fila is None and n.get("web") and (dominio := normalizar_dominio(n["web"])) and not plataforma_de(dominio):
        fila = con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()
    if fila is None and len(_digitos(n.get("telefono"))) == 9:
        fila = con.execute("SELECT id FROM empresas WHERE telefono IS NOT NULL AND"
                           " SUBSTR(REPLACE(REPLACE(REPLACE(REPLACE(telefono, ' ', ''), '.', ''), '-', ''), '+', ''), -9)"
                           " = ? ORDER BY id LIMIT 1", (_digitos(n["telefono"]),)).fetchone()
    return fila[0] if fila else None


def guardar_negocio(con: sqlite3.Connection, n: dict, *, busqueda_id: int | None = None,
                    empresa_id: int | None = None, ficha: bool = False) -> tuple[int, bool]:
    """Añade el negocio a la base o pone al día el que ya estaba (por su ficha). Devuelve (id, nuevo).

    La dirección de la ficha (completa) no la pisa la de una lista de resultados (solo la calle)."""
    momento = ahora()
    viejo = con.execute("SELECT * FROM maps_negocios WHERE id_maps = ?", (n["id_maps"],)).fetchone()
    if empresa_id is None:
        empresa_id = viejo["empresa_id"] if viejo and viejo["empresa_id"] else empresa_de(con, n)
    if viejo is None:
        cursor = con.execute(
            "INSERT INTO maps_negocios (id_maps, nombre, url, web, telefono, direccion, tipo, estado, lat, lon,"
            " empresa_id, busqueda_id, ficha_en, visto_en, creado_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (n["id_maps"], n["nombre"], n["url"], n["web"], n["telefono"], n["direccion"], n["tipo"], n["estado"],
             n["lat"], n["lon"], empresa_id, busqueda_id, momento if ficha else None, momento, momento))
        return cursor.lastrowid, True
    direccion = n["direccion"] if ficha or not viejo["ficha_en"] else viejo["direccion"]
    con.execute(
        "UPDATE maps_negocios SET nombre = ?, url = ?, web = COALESCE(?, web), telefono = COALESCE(?, telefono),"
        " direccion = COALESCE(?, direccion), tipo = COALESCE(?, tipo), estado = ?, lat = COALESCE(?, lat),"
        " lon = COALESCE(?, lon), empresa_id = ?, ficha_en = COALESCE(?, ficha_en), visto_en = ? WHERE id = ?",
        (n["nombre"], n["url"], n["web"], n["telefono"], direccion, n["tipo"], n["estado"], n["lat"], n["lon"],
         empresa_id, momento if ficha else None, momento, viejo["id"]))
    return viejo["id"], False


# --- Completar las empresas de un lote con su ficha --------------------------------------------------

# Una valoración («4,2(51)», a veces con el icono de la estrella pegado): no es una dirección.
_VALORACION = re.compile(r"^\d[,.]\d\s*(\(\d[\d.,]*\))?\W*$")


def _direccion(n: dict):
    """La dirección de la ficha como dirección de Radar (src/radar/direcciones.py), con sus coordenadas."""
    from radar.direcciones import Direccion, de_texto

    texto = n.get("direccion")
    if texto and _VALORACION.match(texto):
        texto = None  # la lista de resultados la confundía con la valoración («4,2(51)»): solo valen las coordenadas
    if not texto and n.get("lat") is None:
        return None
    encontradas = de_texto(texto, n["url"], metodo="maps") if texto else []
    if encontradas:
        d = encontradas[0]
    elif n.get("lat") is not None and (m := geo.municipio_cercano(n["lat"], n["lon"])):
        d = Direccion(municipio=m.nombre, provincia=m.provincia, metodo="maps", url=n["url"])
    else:
        return None
    d.evidencia = f"su ficha de Google Maps: {texto or 'sus coordenadas'}"[:300]
    d.confianza = "alta"
    if n.get("lat") is not None:
        d.lat, d.lon, d.precision = n["lat"], n["lon"], "exacta"
    return d


def completar_empresa(con: sqlite3.Connection, empresa_id: int, n: dict) -> list[str]:
    """Rellena lo que le falta a la empresa con lo de su ficha. Devuelve qué se ha rellenado (o por qué no)."""
    from radar import direcciones
    from radar.buscar_web import asignar_web, recalcular_senales_web

    e = con.execute("SELECT * FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if e is None:
        raise ErrorRadar("No existe esa empresa")
    hecho = []
    with con:
        if n["telefono"] and not e["telefono"]:
            con.execute("UPDATE empresas SET telefono = ? WHERE id = ?", (n["telefono"], empresa_id))
            hecho.append("teléfono")
        if n["tipo"] and not e["sector"]:
            con.execute("UPDATE empresas SET sector = ? WHERE id = ?", (n["tipo"], empresa_id))
            hecho.append("tipo de negocio")
        actual = con.execute("SELECT metodo FROM direcciones WHERE empresa_id = ?", (empresa_id,)).fetchone()
        if (actual is None or actual["metodo"] == "maps") and (d := _direccion(n)) is not None:
            direcciones.guardar(con, empresa_id, d)
            hecho.append("dirección")
    if n["web"] and e["dominio"] is None and e["web_marca"] is None:
        dominio = normalizar_dominio(n["web"])
        if dominio and (plataforma := plataforma_de(dominio)):
            hecho.append(f"su web en Maps es {plataforma}: no cuenta como web")
        elif dominio:
            try:
                asignar_web(con, empresa_id, n["web"], "maps", "la pone su ficha de Google Maps")
                recalcular_senales_web(con, empresa_id)
                hecho.append(f"web {dominio}")
            except ErrorRadar as error:
                hecho.append(f"web no usada ({error})")
    return hecho


def guardar_ficha(con: sqlite3.Connection, empresa_id: int, cuerpo: dict) -> str:
    """Lo que leyó la extensión en la ficha de una empresa del lote. Devuelve el resumen para su registro."""
    if con.execute("SELECT 1 FROM empresas WHERE id = ?", (empresa_id,)).fetchone() is None:
        raise ErrorRadar("No existe esa empresa")
    if cuerpo.get("estado") == "no_existe":
        with con:
            con.execute("INSERT INTO maps_sin_ficha (empresa_id, motivo, mirada_en) VALUES (?, ?, ?)"
                        " ON CONFLICT(empresa_id) DO UPDATE SET motivo = excluded.motivo, mirada_en = excluded.mirada_en",
                        (empresa_id, "el enlace de Maps ya no lleva a ningún negocio", ahora()))
        return "su ficha ya no existe en Google Maps"
    if cuerpo.get("estado") != "ficha":
        raise ErrorRadar("Dato no válido: estado")
    n = negocio_valido(cuerpo.get("negocio"))
    with con:
        guardar_negocio(con, n, empresa_id=empresa_id, ficha=True)
        con.execute("DELETE FROM maps_sin_ficha WHERE empresa_id = ?", (empresa_id,))
    hecho = completar_empresa(con, empresa_id, n)
    estado = {"abierto": "abierto", "cerrado_temporal": "CERRADO TEMPORALMENTE",
              "cerrado_definitivo": "CERRADO DEFINITIVAMENTE: queda descartada"}[n["estado"]]
    return estado + (" · " + ", ".join(hecho) if hecho else " · no le faltaba nada")


def es_ficha_propia(negocio, extra_json: str | None) -> bool:
    """La ficha es la de la empresa (leída para ella, o la del enlace de su CSV), no un negocio enlazado solo
    por la web o el teléfono."""
    return negocio["ficha_en"] is not None or negocio["id_maps"].lower() in (extra_json or "").lower()


def cerradas(con: sqlite3.Connection, ids: list[int]) -> dict[int, str]:
    """Empresas cerradas definitivamente según Google Maps → motivo para descartarlas. Solo cuenta su propia
    ficha (la leída para ella o la del enlace de su CSV): un negocio enlazado solo por la web o el teléfono puede ser
    otra oficina de la marca, o el local viejo de un negocio que se mudó, y no la cierra."""
    if not ids:
        return {}
    marcas = ",".join("?" * len(ids))
    return {f["empresa_id"]: f"cerrado definitivamente en Google Maps (visto el {f['visto_en'][:10]})"
            for f in con.execute(
                "SELECT n.empresa_id, n.visto_en FROM maps_negocios n JOIN empresas e ON e.id = n.empresa_id"
                " WHERE n.estado = 'cerrado_definitivo' AND (n.ficha_en IS NOT NULL OR"
                f" INSTR(LOWER(COALESCE(e.extra_json, '')), n.id_maps) > 0) AND n.empresa_id IN ({marcas})",
                list(ids))}


# --- Búsquedas por zonas -----------------------------------------------------------------------------

_RUMBOS = ("este", "noreste", "norte", "noroeste", "oeste", "suroeste", "sur", "sureste")


def puntos(lat: float, lon: float, radio_km: float, paso_km: float) -> list[tuple[str, float, float]]:
    """Rejilla de puntos cada `paso_km` dentro de un círculo de `radio_km`, del centro hacia fuera,
    cada uno con su nombre ("centro", "4 km al noreste")."""
    por_lat = paso_km / 111.32
    por_lon = paso_km / (111.32 * math.cos(math.radians(lat)))
    n = int(radio_km // paso_km)
    salida = []
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            distancia = paso_km * math.hypot(i, j)
            if distancia > radio_km + 1e-9:
                continue
            if i == 0 and j == 0:
                nombre = "centro"
            else:
                angulo = math.degrees(math.atan2(i, j)) % 360
                nombre = f"{distancia:.0f} km al {_RUMBOS[round(angulo / 45) % 8]}"
            salida.append((distancia, nombre, round(lat + i * por_lat, 5), round(lon + j * por_lon, 5)))
    salida.sort(key=lambda p: p[0])
    return [(nombre, la, lo) for _d, nombre, la, lo in salida]


def crear_busquedas(con: sqlite3.Connection, consultas: list[str], ciudad: str, provincia: str | None,
                    radio_km: float, paso_km: float) -> tuple[int, int, str]:
    """Prepara las búsquedas de cada tipo de negocio en cada punto de la ciudad.
    Devuelve (nuevas, ya estaban, nombre oficial del municipio)."""
    consultas = list(dict.fromkeys(" ".join(c.split()).lower() for c in consultas if c and c.strip()))
    if not consultas:
        raise ErrorRadar("Escribe al menos un tipo de negocio")
    if len(consultas) > MAX_CONSULTAS or any(len(c) > 60 for c in consultas):
        raise ErrorRadar(f"Como mucho {MAX_CONSULTAS} tipos de negocio, de 60 letras cada uno")
    municipio = geo.buscar_municipio(ciudad, provincia)
    if municipio is None:
        raise ErrorRadar(f"No encuentro el municipio «{ciudad}»" + (f" en {provincia}" if provincia else "")
                         + ": escríbelo como en el INE o añade la provincia")
    if not (0 < radio_km <= MAX_RADIO_KM) or not (paso_km >= MIN_PASO_KM):  # «not >=» también rechaza NaN
        raise ErrorRadar(f"El radio va de 0 a {MAX_RADIO_KM} km y la separación, desde {MIN_PASO_KM} km")
    lista = puntos(municipio.lat, municipio.lon, radio_km, paso_km)
    if len(lista) > MAX_PUNTOS:
        raise ErrorRadar(f"Saldrían {len(lista)} puntos por tipo (como mucho {MAX_PUNTOS}): sube la separación"
                         " o baja el radio")
    nuevas = ya = 0
    momento = ahora()
    with con:
        for consulta in consultas:
            for nombre, lat, lon in lista:
                cursor = con.execute(
                    "INSERT OR IGNORE INTO maps_busquedas (consulta, ciudad, zona, lat, lon, zoom, creada_en)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)", (consulta, municipio.nombre, nombre, lat, lon, ZOOM, momento))
                nuevas += cursor.rowcount
                ya += 1 - cursor.rowcount
    return nuevas, ya, municipio.nombre


def vista_km(lat: float, zoom: int) -> tuple[float, float]:
    """Ancho y alto aproximados, en km, de lo que enseña el mapa a ese zoom (Web Mercator)."""
    metros_por_pixel = 156_543.03 * math.cos(math.radians(lat)) / 2 ** zoom
    return VISTA_PX[0] * metros_por_pixel / 1000, VISTA_PX[1] * metros_por_pixel / 1000


def dividir(con: sqlite3.Connection, b: sqlite3.Row) -> int:
    """Si la lista de la búsqueda no llegó al final y aún rinde (trajo MIN_NUEVOS_PARA_DIVIDIR negocios nuevos o
    más), crea sus cuatro hijas (un cuarto de su vista cada una, con un zoom más). Devuelve cuántas son nuevas."""
    if (b["detalle"] != SIN_FINAL or (b["encontrados"] or 0) < MIN_PARA_DIVIDIR
            or (b["nuevos"] or 0) < MIN_NUEVOS_PARA_DIVIDIR or (b["nivel"] or 0) >= MAX_NIVEL):
        return 0
    ancho, alto = vista_km(b["lat"], b["zoom"])
    momento, nuevas = ahora(), 0
    for nombre, norte, este in _CUADRANTES:
        lat = round(b["lat"] + norte * alto / 4 / 111.32, 5)
        lon = round(b["lon"] + este * ancho / 4 / (111.32 * math.cos(math.radians(b["lat"]))), 5)
        nuevas += con.execute(
            "INSERT OR IGNORE INTO maps_busquedas (consulta, ciudad, zona, lat, lon, zoom, creada_en, padre_id, nivel)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (b["consulta"], b["ciudad"], f"{b['zona']} › {nombre}"[:120], lat, lon, b["zoom"] + 1, momento,
             b["id"], (b["nivel"] or 0) + 1)).rowcount
    return nuevas


HERMANAS_PARA_PODAR = 2  # hermanas ya hechas que, sin traer nada nuevo entre todas, dejan fuera a las demás


def podar(con: sqlite3.Connection) -> int:
    """Quita de la cola las búsquedas pendientes que ya no van a rendir (una pendiente no tiene hijas):
    - las de una madre que trajo menos de MIN_NUEVOS_PARA_DIVIDIR negocios nuevos (de antes de esa regla);
    - las de una zona cuyas hermanas ya hechas (HERMANAS_PARA_PODAR o más) no trajeron, entre todas,
      MIN_NUEVOS_PARA_DIVIDIR negocios nuevos: el resto de esa zona dará lo mismo.
    Devuelve cuántas quita."""
    with con:
        madre = con.execute("DELETE FROM maps_busquedas WHERE estado = 'pendiente' AND padre_id IN (SELECT id FROM"
                            " maps_busquedas WHERE estado = 'hecha' AND COALESCE(nuevos, 0) < ?)",
                            (MIN_NUEVOS_PARA_DIVIDIR,)).rowcount
        hermanas = con.execute(
            "DELETE FROM maps_busquedas WHERE estado = 'pendiente' AND padre_id IN (SELECT padre_id FROM"
            " maps_busquedas WHERE estado = 'hecha' AND padre_id IS NOT NULL GROUP BY padre_id"
            " HAVING COUNT(*) >= ? AND COALESCE(SUM(nuevos), 0) < ?)",
            (HERMANAS_PARA_PODAR, MIN_NUEVOS_PARA_DIVIDIR)).rowcount
    return madre + hermanas


def refinar(con: sqlite3.Connection) -> int:
    """Divide las búsquedas ya hechas cuya lista no llegó al final y aún no tienen hijas (las de antes de la
    rejilla recursiva). Devuelve cuántas búsquedas nuevas ha creado."""
    nuevas = 0
    with con:
        for b in con.execute("SELECT * FROM maps_busquedas b WHERE estado = 'hecha' AND detalle = ? AND nivel < ?"
                             " AND NOT EXISTS (SELECT 1 FROM maps_busquedas h WHERE h.padre_id = b.id)",
                             (SIN_FINAL, MAX_NIVEL)).fetchall():
            nuevas += dividir(con, b)
    return nuevas


SIN_FINAL = "la lista no llegó al final"


def guardar_busqueda(con: sqlite3.Connection, busqueda_id: int, cuerpo: dict) -> str:
    """Los negocios de la lista de una búsqueda. Devuelve el resumen para el registro de la extensión."""
    b = con.execute("SELECT * FROM maps_busquedas WHERE id = ?", (busqueda_id,)).fetchone()
    if b is None:  # la quitó podar mientras la extensión aún la tenía en su lista: lo leído se guarda igual
        if cuerpo.get("estado") != "resultados" or not isinstance(cuerpo.get("negocios"), list) \
                or len(cuerpo["negocios"]) > MAX_NEGOCIOS:
            return "ya no estaba en la cola"
        with con:
            nuevos = sum(guardar_negocio(con, negocio_valido(n))[1] for n in cuerpo["negocios"])
        return f"{len(cuerpo['negocios'])} negocios · {nuevos} nuevos en la base (ya no estaba en la cola)"
    if cuerpo.get("estado") == "error":
        with con:
            con.execute("UPDATE maps_busquedas SET estado = 'error', detalle = ?, hecha_en = ? WHERE id = ?",
                        (_texto(cuerpo.get("motivo"), 300), ahora(), busqueda_id))
        return "error"
    negocios = cuerpo.get("negocios")
    if cuerpo.get("estado") != "resultados" or not isinstance(negocios, list) or len(negocios) > MAX_NEGOCIOS:
        raise ErrorRadar("Dato no válido: negocios")
    validos = [negocio_valido(n) for n in negocios]
    nuevos = 0
    with con:
        for n in validos:
            _id, nuevo = guardar_negocio(con, n, busqueda_id=busqueda_id)
            nuevos += nuevo
        completa = bool(cuerpo.get("completa"))
        con.execute("UPDATE maps_busquedas SET estado = 'hecha', encontrados = ?, nuevos = ?, detalle = ?,"
                    " hecha_en = ? WHERE id = ?",
                    (len(validos), nuevos, None if completa else SIN_FINAL, ahora(), busqueda_id))
        hijas = dividir(con, con.execute("SELECT * FROM maps_busquedas WHERE id = ?", (busqueda_id,)).fetchone())
    cerrados = sum(n["estado"] == "cerrado_definitivo" for n in validos)
    return (f"{len(validos)} negocios · {nuevos} nuevos en la base"
            + (f" · {cerrados} cerrados definitivamente" if cerrados else "")
            + (f" · la lista no llegó al final: se divide en {hijas} búsquedas más pequeñas" if hijas else ""))


# --- Cola de la extensión -----------------------------------------------------------------------------

def tareas(con: sqlite3.Connection, lote_id: int | None, busquedas_primero: bool = False) -> list[dict]:
    """Primero las fichas de las empresas del lote (sin leer, o leídas hace más de 90 días), después las
    búsquedas pendientes, por turnos entre zonas (la primera hija de cada una, luego la segunda...). Con
    `busquedas_primero` (el modo automático: lo que importa es barrer la zona), al revés."""
    fichas, busquedas = [], []
    salida = fichas
    if lote_id is not None:
        limite = (datetime.now(timezone.utc) - timedelta(days=VALIDEZ_FICHA_DIAS)).isoformat(timespec="seconds")
        leidas, empresas_leidas = set(), set()  # por su enlace o por la empresa (si Maps la abrió con otro id)
        for f in con.execute("SELECT id_maps, empresa_id FROM maps_negocios WHERE ficha_en IS NOT NULL"
                             " AND ficha_en >= ?", (limite,)):
            leidas.add(f["id_maps"])
            empresas_leidas.add(f["empresa_id"])
        sin_ficha = {f[0] for f in con.execute("SELECT empresa_id FROM maps_sin_ficha")}
        for f in con.execute("SELECT e.id, e.nombre, e.extra_json FROM lote_empresas le"
                             " JOIN empresas e ON e.id = le.empresa_id WHERE le.lote_id = ? ORDER BY e.id", (lote_id,)):
            url = url_de_empresa(f["extra_json"])
            if url and f["id"] not in sin_ficha | empresas_leidas and id_de_url(url) not in leidas:
                salida.append({"tipo": "ficha", "empresa_id": f["id"], "nombre": f["nombre"] or "", "url": url})
    # Por turnos entre zonas: primero la primera hija de cada zona, luego la segunda... Así, cuando una zona ya no
    # rinde, podar quita sus hermanas antes de que les llegue el turno.
    for b in con.execute("SELECT * FROM maps_busquedas b WHERE estado = 'pendiente' ORDER BY (SELECT COUNT(*) FROM"
                         " maps_busquedas h WHERE h.padre_id = b.padre_id AND h.id < b.id), id"):
        busquedas.append({"tipo": "buscar", "busqueda_id": b["id"], "consulta": b["consulta"],
                       "zona": f"{b['ciudad']}, {b['zona']}", "url": url_busqueda(b["consulta"], b["lat"], b["lon"],
                                                                                  b["zoom"])})
    return busquedas + fichas if busquedas_primero else fichas + busquedas


# --- Panel: resumen y nuevos lotes --------------------------------------------------------------------

def vincular(con: sqlite3.Connection) -> int:
    """Enlaza con su empresa los negocios de la base que ya están en Radar (por ejemplo, tras crear un lote)."""
    enlazados = 0
    with con:
        for f in con.execute("SELECT * FROM maps_negocios WHERE empresa_id IS NULL").fetchall():
            if (empresa_id := empresa_de(con, dict(f))) is not None:
                con.execute("UPDATE maps_negocios SET empresa_id = ? WHERE id = ?", (empresa_id, f["id"]))
                enlazados += 1
    return enlazados


def resumen(con: sqlite3.Connection) -> dict:
    busquedas = [dict(f) for f in con.execute(
        "SELECT consulta, ciudad, COUNT(*) AS total, SUM(estado = 'hecha') AS hechas, SUM(estado = 'error') AS errores,"
        " SUM(estado = 'pendiente') AS pendientes, COALESCE(SUM(encontrados), 0) AS encontrados,"
        " COALESCE(SUM(nuevos), 0) AS nuevos, MAX(hecha_en) AS ultima FROM maps_busquedas"
        " GROUP BY consulta, ciudad ORDER BY MIN(id) DESC")]
    base = dict(con.execute(
        "SELECT COUNT(*) AS total, COALESCE(SUM(estado = 'cerrado_definitivo'), 0) AS cerrados,"
        " COALESCE(SUM(estado = 'cerrado_temporal'), 0) AS temporales,"
        " COALESCE(SUM(empresa_id IS NOT NULL), 0) AS en_radar,"
        " COALESCE(SUM(empresa_id IS NULL AND estado != 'cerrado_definitivo'), 0) AS nuevos,"
        " COALESCE(SUM(web IS NOT NULL), 0) AS con_web FROM maps_negocios").fetchone())
    return {"busquedas": busquedas, "base": base}


COLUMNAS_CSV = ("Business", "Category", "Phone", "Website", "Address", "Municipio", "Codigo postal",
                "Google Maps URL", "Estado en Maps")


def negocios_nuevos(con: sqlite3.Connection, consulta: str | None = None, ciudad: str | None = None) -> list[dict]:
    """Los negocios abiertos de la base que aún no están en Radar (de una búsqueda, si se da), como filas de CSV
    con las mismas columnas que el de Google Maps: se importan igual."""
    vincular(con)
    filtro, parametros = "", []
    if consulta or ciudad:
        filtro = (" AND id IN (SELECT n.id FROM maps_negocios n JOIN maps_busquedas b ON b.id = n.busqueda_id"
                  " WHERE (? IS NULL OR b.consulta = ?) AND (? IS NULL OR b.ciudad = ?))")
        parametros = [consulta, consulta, ciudad, ciudad]
    negocios = con.execute("SELECT * FROM maps_negocios WHERE empresa_id IS NULL AND estado != 'cerrado_definitivo'"
                           + filtro + " ORDER BY id", parametros).fetchall()
    # Dos fichas de Maps con el mismo teléfono son el mismo negocio: entra una sola (la que tiene web; si ninguna,
    # la primera). La otra se enlaza después con esa empresa por el teléfono (empresa_de).
    con_web = {_digitos(n["telefono"]) for n in negocios if n["web"] and len(_digitos(n["telefono"])) == 9}
    vistos: set[str] = set()
    filas = []
    for n in negocios:
        telefono = _digitos(n["telefono"])
        if len(telefono) == 9:
            if telefono in vistos or (telefono in con_web and not n["web"]):
                continue
            vistos.add(telefono)
        d = _direccion(dict(n))
        filas.append({"Business": limpiar_nombre(n["nombre"]), "Category": n["tipo"] or "", "Phone": n["telefono"] or "",
                      "Website": n["web"] or "", "Address": n["direccion"] or "",
                      "Municipio": (d.municipio if d else None) or "", "Codigo postal": (d.codigo_postal if d else None) or "",
                      "Google Maps URL": n["url"],
                      "Estado en Maps": {"abierto": "", "cerrado_temporal": "cerrado temporalmente"}.get(n["estado"], "")})
    return filas


def csv_de(filas: list[dict]) -> str:
    salida = io.StringIO()
    escritor = csv.DictWriter(salida, fieldnames=COLUMNAS_CSV, quoting=csv.QUOTE_ALL, lineterminator="\n")
    escritor.writeheader()
    escritor.writerows(filas)
    return salida.getvalue()


def crear_lote(con: sqlite3.Connection, nombre: str, cliente: str, consulta: str | None = None,
               ciudad: str | None = None):
    """Crea (o amplía, si ya existe con ese nombre) un lote con los negocios nuevos de la base, importando el CSV
    que se guarda en exportaciones/maps/. Devuelve (resumen de la importación, ruta del CSV)."""
    from radar.config import cargar_ficha
    from radar.exportar import carpeta_exportaciones
    from radar.importar import importar_csv

    nombre = " ".join((nombre or "").split())
    if not nombre or len(nombre) > 60:
        raise ErrorRadar("Pon un nombre al lote (como mucho 60 letras)")
    if cargar_ficha(cliente) is None:
        raise ErrorRadar(f"No existe la ficha del cliente «{cliente}» en clientes/")
    filas = negocios_nuevos(con, consulta, ciudad)
    if not filas:
        raise ErrorRadar("No hay negocios nuevos: todos los abiertos de la base ya están en Radar")
    carpeta = carpeta_exportaciones() / "maps"
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = re.sub(r"[^a-z0-9]+", "-", nombre.lower()).strip("-") or "lote"
    ruta = carpeta / f"{archivo}_{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
    ruta.write_text(csv_de(filas), encoding="utf-8-sig")
    resumen_importacion = importar_csv(con, ruta, cliente.strip().lower(), nombre)
    vincular(con)
    return resumen_importacion, ruta
