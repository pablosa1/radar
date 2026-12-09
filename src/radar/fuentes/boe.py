"""Índice propio del BORME, gratis, con los datos abiertos del BOE (docs/03_decisores_y_emails.md, apartado 1b).

La sección A del BORME (actos inscritos) publica cada día laborable, por provincia, los nombramientos,
ceses, cambios de socio único, disoluciones y extinciones de las sociedades mercantiles. Radar lo usa así:

1. `radar indexar-borme`: recorre los sumarios diarios (API de datos abiertos del BOE) y, de cada
   documento de las provincias pedidas (versión HTML: no hace falta leer el PDF), guarda solo qué
   sociedades salen: hoja registral, razón social (y las anteriores, si cambió) y qué anuncios traen
   cargos. Ningún nombre de persona: el índice es de sociedades. Empieza por los días más recientes y
   se puede cortar y reanudar.
2. `radar borme --lote X`: para cada empresa sin persona busca su razón social en el índice, vuelve a
   leer solo los anuncios con cargos de esa sociedad y aplica los actos por orden: nombramientos y
   reelecciones suman; ceses, revocaciones y cancelaciones restan; el socio único se sustituye; la
   disolución y la extinción dejan sin nadie. Quien dirige hoy va a la tabla candidatos, con el
   documento del BOE como evidencia.

Límites: los sumarios en datos abiertos empiezan en 2009 (quien fue nombrado antes y no ha cambiado
desde entonces no sale); solo sociedades mercantiles; el BORME no publica el CIF, así que la sociedad
se reconoce por la razón social y la provincia. Se respeta robots.txt del BOE (la versión HTML y la PDF
de cada documento) y el ritmo de RadarBot (1 petición por segundo).
"""

import json
import re
import sqlite3
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from radar.db import ahora
from radar.descarga.cliente import Aplazado, ClienteDescarga, ErrorDescarga
from radar.descarga.robots import Robots, interpretar
from radar.errores import ErrorRadar
from radar.fuentes.borme import MAX_PERSONAS_BORME, cargo_de, clave_razon
from radar.nombres import nombre_borme_en_orden, orden_de_nombres, sin_tildes
from radar.zonas import provincia_por_codigo

SITIO = "boe.es"
URL_ROBOTS = "https://www.boe.es/robots.txt"
URL_SUMARIO = "https://www.boe.es/datosabiertos/api/borme/sumario/{:%Y%m%d}"
PRIMER_DIA = date(2009, 1, 1)  # primer sumario del BORME en datos abiertos
MAX_ANUNCIOS = 40  # anuncios con cargos que se leen por sociedad (los más recientes)
MAX_ERRORES_SEGUIDOS = 5
MAX_DOCUMENTOS_EN_MEMORIA = 30
MAX_BYTES = 20_000_000  # el documento de un día de una provincia grande pasa de los 5 MB de una web
_JSON = {"Accept": "application/json"}


class ErrorBoe(ErrorRadar):
    """Respuesta del BOE que no se puede usar (estado HTTP, formato que no se entiende, robots.txt)."""


# --- Sumarios y documentos --------------------------------------------------------------------------

@dataclass(frozen=True)
class Documento:
    id: str  # BORME-A-2025-229-30 (el final es el código de provincia del INE)
    fecha: str
    provincia: str
    url_html: str
    url_pdf: str | None = None


def _lista(valor) -> list:
    """La API devuelve un objeto suelto cuando solo hay uno, y una lista cuando hay varios."""
    if valor is None:
        return []
    return valor if isinstance(valor, list) else [valor]


def _url_boe(valor) -> str | None:
    url = valor.get("texto") if isinstance(valor, dict) else valor
    if not isinstance(url, str):
        return None
    partes = urlsplit(url.strip())
    return url.strip() if partes.scheme == "https" and partes.hostname in ("www.boe.es", "boe.es") else None


def documentos_del_sumario(datos: dict, dia: date) -> list[Documento]:
    """Documentos de la sección A (actos inscritos) del sumario de un día, cada uno con su provincia."""
    try:
        diarios = _lista(datos["data"]["sumario"]["diario"])
    except (KeyError, TypeError):
        raise ErrorBoe(f"el sumario del {dia} no tiene el formato esperado") from None
    salida = []
    for diario in diarios:
        for seccion in _lista(diario.get("seccion") if isinstance(diario, dict) else None):
            if not isinstance(seccion, dict) or seccion.get("codigo") != "A":
                continue
            for item in _lista(seccion.get("item")):
                if not isinstance(item, dict):
                    continue
                ident = str(item.get("identificador") or "")
                provincia = provincia_por_codigo(ident.rsplit("-", 1)[-1]) if ident.startswith("BORME-A-") else None
                url_html = _url_boe(item.get("url_html"))
                if provincia and url_html:
                    salida.append(Documento(ident, dia.isoformat(), provincia, url_html, _url_boe(item.get("url_pdf"))))
    return salida


@dataclass
class Anuncio:
    numero: int
    sociedad: str  # razón social en la cabecera del anuncio (la de ese día)
    texto: str = ""  # los actos


_CABECERA = re.compile(r"^(\d+)\s*-\s*(.+)$")


def leer_documento(html: str) -> list[Anuncio]:
    """Anuncios de un documento HTML del BORME: <h5 class="articulo">NÚMERO - SOCIEDAD.</h5> y después
    los párrafos <p class="parrafo"> con los actos."""
    sopa = BeautifulSoup(html, "html.parser")
    raiz = sopa.find(id="textoxslt") or sopa
    anuncios: list[Anuncio] = []
    actual = None
    for nodo in raiz.find_all(["h5", "p"]):
        clases = nodo.get("class") or []
        texto = " ".join(nodo.get_text().split())
        if nodo.name == "h5" and "articulo" in clases:
            m = _CABECERA.match(texto)
            actual = Anuncio(int(m.group(1)), re.sub(r"\.$", "", m.group(2).strip())) if m else None
            if actual is not None:
                anuncios.append(actual)
        elif nodo.name == "p" and "parrafo" in clases and actual is not None:
            actual.texto = f"{actual.texto} {texto}".strip()
    return anuncios


_HOJA = re.compile(r"\bH\s+([A-Z]{1,3})\s*-?\s*(\d{1,8})\b")
_NUEVO_NOMBRE = re.compile(r"Cambio de denominaci[oó]n social\.\s*([^a-záéíóúñüç]+?)\.(?=\s+[A-ZÁÉÍÓÚ][a-záéíóúñü]|\s*$)")


def hoja_de(anuncio: Anuncio, provincia: str) -> str:
    """Hoja registral ("Datos registrales. S 8 , H MU112795" → "MU-112795"): identifica a la sociedad aunque
    cambie de nombre. Sin datos registrales, la provincia y la razón social."""
    inicio = max(anuncio.texto.rfind("Datos registrales"), 0)
    m = _HOJA.search(anuncio.texto, inicio)
    return f"{m.group(1)}-{int(m.group(2))}" if m else f"{provincia}:{clave_razon(anuncio.sociedad)}"


def nuevo_nombre(texto: str) -> str | None:
    """La razón social nueva si el anuncio trae un cambio de denominación."""
    m = _NUEVO_NOMBRE.search(texto)
    return m.group(1).strip() if m else None


# --- Actos con cargos -------------------------------------------------------------------------------

_ACTO = re.compile(
    r"(?:^|(?<=\.)|(?<=\.\s))("
    r"Nombramientos|Reelecciones|Ceses/Dimisiones|Revocaciones|Cancelaciones de oficio de nombramientos"
    r"|Declaraci[oó]n de unipersonalidad|Cambio de identidad del socio [uú]nico"
    r"|P[eé]rdida del car[aá]cter de unipersonalidad|Disoluci[oó]n|Extinci[oó]n|Reactivaci[oó]n de la sociedad"
    r")(?:\.|(?=\s\())")
# "Adm. Unico: NOMBRE;NOMBRE." Los cargos son abreviaturas con mayúscula inicial ("Adm. Solid.", "Con.Delegado",
# "Co.De.Ma.So", "Socio único"); los nombres van en mayúsculas y acaban en un punto seguido del siguiente
# cargo o acto, que empieza por mayúscula y minúscula.
_ENTRADA = re.compile(r"\s*(?P<rol>[A-ZÁÉÍÓÚ][\wºª]*(?:(?:\.\s?|\s)[\wºª]+){0,3}\.?)\s*:\s*"
                      r"(?P<nombres>[^a-záéíóúñüç:]+?)\.(?=\s+[A-ZÁÉÍÓÚ][a-záéíóúñü.]|\s*$)")


def _efecto(acto: str) -> str:
    a = sin_tildes(acto)
    if a.startswith(("nombramientos", "reelecciones")):
        return "alta"
    if a.startswith(("ceses", "revocaciones", "cancelaciones")):
        return "baja"
    if a.startswith(("declaracion", "cambio de identidad")):
        return "socio"
    if a.startswith("perdida"):
        return "sin_socio"
    if a.startswith("disolucion"):
        return "disuelta"
    if a.startswith("extincion"):
        return "extinguida"
    return "reactivada"


def actos(texto: str) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    """Actos con cargos de un anuncio, por orden: [(efecto, [(cargo, [nombres])])]. Efectos: alta, baja,
    socio, sin_socio, disuelta, extinguida, reactivada."""
    fin_texto = texto.rfind("Datos registrales")
    fin_texto = fin_texto if fin_texto >= 0 else len(texto)
    marcas = list(_ACTO.finditer(texto, 0, fin_texto))
    salida = []
    for i, m in enumerate(marcas):
        fin = marcas[i + 1].start() if i + 1 < len(marcas) else fin_texto
        entradas, pos = [], m.end()
        while e := _ENTRADA.match(texto, pos, fin):
            nombres = [n.strip(" .") for n in e["nombres"].split(";")]
            entradas.append((" ".join(e["rol"].split()), [n for n in nombres if n]))
            pos = e.end()
        salida.append((_efecto(m.group(1)), entradas))
    return salida


@dataclass
class Cargo:
    texto: str  # el nombre tal como lo escribe el BORME
    rol: str
    cargo: str
    orden: int
    documento: Documento
    orden_nombres: str | None  # cómo escribe los nombres ese documento


def cargos_vigentes(anuncios: list[tuple[Documento, Anuncio, str | None]]) -> tuple[str | None, list[Cargo]]:
    """Aplica los actos de los anuncios, del más antiguo al más reciente. (estado, cargos que dirigen hoy):
    estado "disuelta" o "extinguida" (y entonces nadie), o None."""
    estado = None
    vigentes: dict[tuple[str, str], Cargo] = {}
    for doc, anuncio, orden in anuncios:
        for efecto, entradas in actos(anuncio.texto):
            if efecto in ("disuelta", "extinguida"):
                estado = efecto
                vigentes.clear()  # los liquidadores que se nombren después no dirigen la empresa
                continue
            if efecto == "reactivada":
                estado = None
                continue
            if efecto in ("socio", "sin_socio"):
                vigentes = {k: v for k, v in vigentes.items() if v.cargo != "socio único"}
                if efecto == "sin_socio":
                    continue
            for rol, nombres in entradas:
                if efecto == "socio":
                    cargo = ("socio único", 1) if "socio" in sin_tildes(rol) else None
                else:
                    cargo = cargo_de(rol)
                if cargo is None:
                    continue
                for texto in nombres:
                    clave = (" ".join(sin_tildes(texto).split()), cargo[0])
                    if efecto == "baja":
                        vigentes.pop(clave, None)
                    else:
                        vigentes[clave] = Cargo(texto, rol, cargo[0], cargo[1], doc, orden)
    return estado, list(vigentes.values())


def candidatos_de_cargos(cargos: list[Cargo], sociedad: str) -> list[dict]:
    """Como mucho 2 personas (no sociedades), del cargo que más dirige al que menos y, a igual cargo, la
    nombrada más tarde: {nombre, cargo, detalle, url}."""
    elegidas: dict[str, tuple] = {}
    for c in sorted(cargos, key=lambda c: (c.orden, _invertir(c.documento.fecha))):
        nombre = nombre_borme_en_orden(c.texto, c.orden_nombres)
        if nombre is not None:
            elegidas.setdefault(nombre.clave, (nombre, c))  # el primero: menor orden y más reciente
    salida = []
    for nombre, c in elegidas.values():
        detalle = f"«{c.rol}» en el BORME del {c.documento.fecha} ({c.documento.id}), {sociedad}"
        salida.append({"nombre": nombre, "cargo": c.cargo, "detalle": detalle, "url": c.documento.url_html})
    return salida[:MAX_PERSONAS_BORME]


def _invertir(fecha: str) -> int:
    return -int(fecha.replace("-", ""))


# --- Índice -----------------------------------------------------------------------------------------

def provincias_indexadas(con: sqlite3.Connection) -> set[str]:
    return {f[0] for f in con.execute("SELECT DISTINCT provincia FROM borme_revisados")}


def cobertura(con: sqlite3.Connection, provincia: str) -> tuple[str, str, int] | None:
    """(primer día, último día, días revisados) de una provincia, o None si no está indexada."""
    f = con.execute("SELECT min(fecha), max(fecha), count(*) FROM borme_revisados WHERE provincia = ?",
                    (provincia,)).fetchone()
    return (f[0], f[1], f[2]) if f and f[2] else None


def plan_al_dia(con: sqlite3.Connection, provincias: list[str], hoy: date) -> "PlanIndice | None":
    """Los días que faltan desde el último revisado, solo de las provincias ya indexadas (no empieza un índice
    nuevo, que son horas: eso es `radar indexar-borme`). None si ninguna está indexada (docs/06, ampliación 4)."""
    ultimos = {p: c[1] for p in provincias if (c := cobertura(con, p))}
    if not ultimos:
        return None
    desde = date.fromisoformat(min(ultimos.values())) + timedelta(days=1)
    return planear_indice(con, sorted(ultimos), desde, hoy)


@dataclass
class PlanIndice:
    provincias: list[str]
    desde: date
    hasta: date
    pendientes: list[tuple[date, list[str]]] = field(default_factory=list)  # del más reciente al más antiguo
    ya_revisados: int = 0  # días × provincias ya hechos en el periodo

    def peticiones(self) -> int:
        """Estimación: un sumario por día y, como mucho, un documento por provincia y día."""
        return len(self.pendientes) + sum(len(p) for _d, p in self.pendientes)


def planear_indice(con: sqlite3.Connection, provincias: list[str], desde: date, hasta: date) -> PlanIndice:
    """Días laborables del periodo que faltan por revisar en alguna de las provincias."""
    hechos = {(f[0], f[1]) for f in con.execute(
        "SELECT fecha, provincia FROM borme_revisados WHERE fecha BETWEEN ? AND ?",
        (desde.isoformat(), hasta.isoformat()))}
    plan = PlanIndice(provincias, desde, hasta)
    dia = hasta
    while dia >= desde:
        if dia.weekday() < 5:  # el BORME sale de lunes a viernes
            faltan = [p for p in provincias if (dia.isoformat(), p) not in hechos]
            plan.ya_revisados += len(provincias) - len(faltan)
            if faltan:
                plan.pendientes.append((dia, faltan))
        dia -= timedelta(days=1)
    return plan


@dataclass
class ResumenIndice:
    dias: int = 0  # sumarios leídos
    sin_boletin: int = 0  # días laborables sin BORME (festivos)
    documentos: int = 0
    anuncios: int = 0
    bloqueados: int = 0  # documentos que robots.txt no deja leer (no se leen nunca)
    errores: int = 0
    parada: str | None = None
    sin_hacer: int = 0  # días que quedan


async def leer_robots(cliente: ClienteDescarga) -> Robots:
    """robots.txt del BOE. Sin respuesta, o si pide esperar (429/503), no se puede leer nada."""
    try:
        r = await cliente.obtener(URL_ROBOTS, sitio=SITIO, intervalo=cliente.intervalo(None))
    except (ErrorDescarga, Aplazado):
        return interpretar(None, "", URL_ROBOTS)
    return interpretar(r.estado_http, r.texto, URL_ROBOTS)


def _permitido(robots: Robots, doc: Documento) -> bool:
    return robots.permite(doc.url_html) and (doc.url_pdf is None or robots.permite(doc.url_pdf))


def _marcar(con: sqlite3.Connection, dia: date, provincias: list[str]) -> None:
    with con:
        con.executemany("INSERT OR REPLACE INTO borme_revisados (fecha, provincia, revisado_en) VALUES (?, ?, ?)",
                        [(dia.isoformat(), p, ahora()) for p in provincias])


def _guardar_anuncio(con: sqlite3.Connection, doc: Documento, anuncio: Anuncio) -> None:
    hoja = hoja_de(anuncio, doc.provincia)
    nuevo = nuevo_nombre(anuncio.texto)
    efectos = [e for e, _ in actos(anuncio.texto)]
    # Gana lo del anuncio más reciente: el índice se puede llenar en cualquier orden de fechas.
    con.execute(
        "INSERT INTO borme_sociedades (hoja, provincia, nombre, extinguida, ultima_fecha) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(hoja) DO UPDATE SET"
        " nombre = CASE WHEN excluded.ultima_fecha >= ultima_fecha THEN excluded.nombre ELSE nombre END,"
        " extinguida = CASE WHEN excluded.ultima_fecha >= ultima_fecha THEN excluded.extinguida ELSE extinguida END,"
        " ultima_fecha = max(ultima_fecha, excluded.ultima_fecha)",
        (hoja, doc.provincia, nuevo or anuncio.sociedad, int("extinguida" in efectos), doc.fecha))
    for nombre in (anuncio.sociedad, nuevo):
        if nombre and (clave := clave_razon(nombre)):
            con.execute("INSERT OR IGNORE INTO borme_nombres (clave, hoja) VALUES (?, ?)", (clave, hoja))
    con.execute("INSERT OR REPLACE INTO borme_apariciones (documento, numero, hoja, cargos) VALUES (?, ?, ?, ?)",
                (doc.id, anuncio.numero, hoja, int(bool(efectos))))


async def _indexar_documento(con: sqlite3.Connection, cliente: ClienteDescarga, robots: Robots, intervalo: float,
                             doc: Documento, resumen: ResumenIndice) -> None:
    if con.execute("SELECT 1 FROM borme_documentos WHERE id = ?", (doc.id,)).fetchone():
        return  # ya está (de una ejecución cortada a medio día)
    if not _permitido(robots, doc):
        with con:
            con.execute("INSERT INTO borme_documentos (id, fecha, provincia, url_html, url_pdf, estado, indexado_en)"
                        " VALUES (?, ?, ?, ?, ?, 'robots', ?)",
                        (doc.id, doc.fecha, doc.provincia, doc.url_html, doc.url_pdf, ahora()))
        resumen.bloqueados += 1
        return
    r = await cliente.obtener(doc.url_html, sitio=SITIO, intervalo=intervalo)
    if r.estado_http != 200 or r.truncada:
        raise ErrorBoe(f"{doc.id}: " + ("demasiado grande" if r.truncada else f"HTTP {r.estado_http}"))
    anuncios = leer_documento(r.texto)
    if not anuncios:
        raise ErrorBoe(f"{doc.id}: no se encuentra ningún anuncio (¿ha cambiado el formato del BOE?)")
    with con:
        con.execute("INSERT INTO borme_documentos (id, fecha, provincia, url_html, url_pdf, estado, indexado_en)"
                    " VALUES (?, ?, ?, ?, ?, 'indexado', ?)",
                    (doc.id, doc.fecha, doc.provincia, doc.url_html, doc.url_pdf, ahora()))
        for anuncio in anuncios:
            _guardar_anuncio(con, doc, anuncio)
    resumen.documentos += 1
    resumen.anuncios += len(anuncios)


async def indexar(con: sqlite3.Connection, plan: PlanIndice, cliente: ClienteDescarga, *, hoy: date | None = None,
                  avisar: Callable[[str], None] = lambda _m: None,
                  parar: Callable[[], bool] = lambda: False) -> ResumenIndice:
    """Recorre los días pendientes del plan. Cada documento y cada día revisado se guardan en cuanto se
    terminan: si se corta (o `parar()` dice que sí, desde el panel), la siguiente ejecución sigue donde se quedó."""
    hoy = hoy or date.today()
    resumen = ResumenIndice()
    robots = await leer_robots(cliente)
    if robots.bloquea_todo:
        resumen.parada = "no se puede leer robots.txt del BOE (no responde o pide esperar); prueba más tarde"
        resumen.sin_hacer = len(plan.pendientes)
        return resumen
    intervalo = cliente.intervalo(robots.crawl_delay())
    seguidos = 0
    mes, cuenta = None, [0, 0]  # documentos y anuncios del mes en curso, para ir informando
    for i, (dia, faltan) in enumerate(plan.pendientes):
        if parar():
            resumen.parada = "parado a mano; lo indexado queda guardado"
            resumen.sin_hacer = len(plan.pendientes) - i
            break
        if mes is not None and mes != dia.strftime("%Y-%m"):
            avisar(f"{mes}: {cuenta[0]} documentos, {cuenta[1]} anuncios")
            cuenta = [0, 0]
        mes = dia.strftime("%Y-%m")
        url = URL_SUMARIO.format(dia)
        if not robots.permite(url):
            resumen.parada = "robots.txt del BOE no deja leer los sumarios"
            resumen.sin_hacer = len(plan.pendientes) - i
            break
        antes = (resumen.documentos, resumen.anuncios)
        try:
            r = await cliente.obtener(url, sitio=SITIO, intervalo=intervalo, cabeceras=_JSON)
            if r.estado_http == 404:  # sin boletín (festivo), o el de hoy aún no ha salido
                if dia < hoy:
                    _marcar(con, dia, faltan)
                    resumen.sin_boletin += 1
            elif r.estado_http != 200:
                raise ErrorBoe(f"HTTP {r.estado_http} en el sumario del {dia}")
            else:
                try:
                    datos = json.loads(r.texto)
                except ValueError:
                    raise ErrorBoe(f"el sumario del {dia} no es JSON") from None
                documentos = documentos_del_sumario(datos, dia)
                if not documentos:  # un día con boletín siempre trae actos inscritos: el formato ha cambiado
                    raise ErrorBoe(f"el sumario del {dia} no trae documentos de la sección A")
                for provincia in faltan:
                    for doc in documentos:
                        if doc.provincia == provincia:
                            await _indexar_documento(con, cliente, robots, intervalo, doc, resumen)
                    _marcar(con, dia, [provincia])  # también si ese día no salió nada de la provincia
            resumen.dias += 1
            seguidos = 0
        except Aplazado as error:
            resumen.parada = f"el BOE pidió esperar ({error}); vuelve a lanzarlo más tarde: sigue donde lo dejó"
            resumen.sin_hacer = len(plan.pendientes) - i
            break
        except (ErrorDescarga, ErrorBoe) as error:
            resumen.errores += 1
            seguidos += 1
            avisar(f"{dia}: {error}")
            if seguidos >= MAX_ERRORES_SEGUIDOS:
                resumen.parada = f"{seguidos} errores seguidos (el último: {error})"
                resumen.sin_hacer = len(plan.pendientes) - i - 1
                break
        cuenta[0] += resumen.documentos - antes[0]
        cuenta[1] += resumen.anuncios - antes[1]
    if mes is not None and not resumen.parada:
        avisar(f"{mes}: {cuenta[0]} documentos, {cuenta[1]} anuncios")
    return resumen


# --- Consulta ---------------------------------------------------------------------------------------

def buscar_sociedad(con: sqlite3.Connection, razon_social: str, provincia: str | None) -> tuple[str | None, str]:
    """(hoja, motivo): la única sociedad del índice con esa razón social (actual o anterior). La razón social
    es única en toda España, así que vale una de otra provincia (el domicilio social puede no ser donde está
    el negocio). Si hay varias: las no extinguidas, la de la provincia de la empresa y la que la tiene como
    razón social actual; si sigue habiendo varias, ninguna."""
    clave = clave_razon(razon_social)
    if not clave:
        return None, "razón social vacía"
    filas = con.execute("SELECT s.hoja, s.provincia, s.nombre, s.extinguida FROM borme_nombres n"
                        " JOIN borme_sociedades s ON s.hoja = n.hoja WHERE n.clave = ?", (clave,)).fetchall()
    elegibles = [f for f in filas if not f["extinguida"]] or filas
    if len(elegibles) > 1 and provincia:
        elegibles = [f for f in elegibles if f["provincia"] == provincia] or elegibles
    if len(elegibles) > 1:
        elegibles = [f for f in elegibles if clave_razon(f["nombre"]) == clave] or elegibles
    if len(elegibles) == 1:
        hoja, donde = elegibles[0]["hoja"], elegibles[0]["provincia"]
        otra = f", domicilio social en {donde}" if provincia and donde != provincia else ""
        return hoja, f"encontrada por la razón social (hoja {hoja}{otra})"
    if not elegibles:
        return None, "ninguna sociedad con esa razón social en el BORME indexado"
    return None, f"{len(elegibles)} sociedades con esa razón social: no se elige ninguna"


@dataclass
class DocumentoLeido:
    anuncios: dict[int, Anuncio]
    orden_nombres: str | None


class LectorBorme:
    """Lee los anuncios con cargos de las sociedades del índice, con robots.txt y una pequeña caché en
    memoria (un mismo documento sirve para varias empresas de la misma provincia y día)."""

    def __init__(self, cliente: ClienteDescarga):
        self.cliente = cliente
        self.robots: Robots | None = None
        self.intervalo = cliente.intervalo_minimo
        self._documentos: OrderedDict[str, DocumentoLeido] = OrderedDict()

    async def abrir(self) -> None:
        self.robots = await leer_robots(self.cliente)
        if self.robots.bloquea_todo:
            raise ErrorBoe("no se puede leer robots.txt del BOE (no responde o pide esperar): no se consulta nada")
        self.intervalo = self.cliente.intervalo(self.robots.crawl_delay())

    async def documento(self, doc: Documento) -> DocumentoLeido | None:
        """El documento leído, o None si robots.txt ya no deja leerlo."""
        if doc.id in self._documentos:
            self._documentos.move_to_end(doc.id)
            return self._documentos[doc.id]
        if not _permitido(self.robots, doc):
            return None
        r = await self.cliente.obtener(doc.url_html, sitio=SITIO, intervalo=self.intervalo)
        if r.estado_http != 200 or r.truncada:
            raise ErrorBoe(f"{doc.id}: " + ("demasiado grande" if r.truncada else f"HTTP {r.estado_http}"))
        anuncios = leer_documento(r.texto)
        nombres = [n for a in anuncios for _efecto, entradas in actos(a.texto) for _rol, ns in entradas for n in ns]
        leido = DocumentoLeido({a.numero: a for a in anuncios}, orden_de_nombres(nombres))
        self._documentos[doc.id] = leido
        if len(self._documentos) > MAX_DOCUMENTOS_EN_MEMORIA:
            self._documentos.popitem(last=False)
        return leido

    async def personas(self, con: sqlite3.Connection, razon_social: str,
                       provincia: str | None) -> tuple[str, str | None, list[dict]]:
        """(resultado, detalle, candidatos), como las consultas de pago."""
        hoja, motivo = buscar_sociedad(con, razon_social, provincia)
        if hoja is None:
            return "no_encontrada", motivo, []
        sociedad = con.execute("SELECT nombre, extinguida FROM borme_sociedades WHERE hoja = ?", (hoja,)).fetchone()
        if sociedad["extinguida"]:
            return "sin_personas", f"sociedad extinguida según el BORME (hoja {hoja})", []
        filas = con.execute(
            "SELECT d.id, d.fecha, d.provincia, d.url_html, d.url_pdf, a.numero FROM borme_apariciones a"
            " JOIN borme_documentos d ON d.id = a.documento"
            " WHERE a.hoja = ? AND a.cargos = 1 AND d.estado = 'indexado'"
            " ORDER BY d.fecha DESC, a.numero DESC LIMIT ?", (hoja, MAX_ANUNCIOS)).fetchall()
        anuncios = []
        for f in reversed(filas):  # del más antiguo al más reciente
            doc = Documento(f["id"], f["fecha"], f["provincia"], f["url_html"], f["url_pdf"])
            leido = await self.documento(doc)
            if leido is not None and f["numero"] in leido.anuncios:
                anuncios.append((doc, leido.anuncios[f["numero"]], leido.orden_nombres))
        estado, cargos = cargos_vigentes(anuncios)
        if estado:
            return "sin_personas", f"sociedad {estado} según el BORME (hoja {hoja})", []
        candidatos = candidatos_de_cargos(cargos, sociedad["nombre"])
        if not candidatos:
            return "sin_personas", f"ningún cargo vigente que dirija en el BORME indexado (hoja {hoja})", []
        return "con_personas", motivo, candidatos
