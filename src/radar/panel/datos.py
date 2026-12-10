"""Consultas del panel (docs/04_arquitectura.md, "Panel local"). Solo leen, salvo `revisar`, `guardar_redes` y la
puntuación guardada del lote (src/radar/motor.py).

El grupo, el tipo de negocio y el contacto de cada empresa se calculan al abrir la página con la ficha del cliente,
así una revisión manual, una lectura de la extensión o una exclusión nueva se ven al momento. Si la puntuación
guardada del lote era de datos anteriores, la tabla la sustituye por la que enseña (todas las pantallas dicen lo mismo).
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from radar import geo
from radar.config import cargar_ficha
from radar.db import ahora
from radar.decisores import ETIQUETAS_FUENTE
from radar.errores import ErrorRadar
from radar.estado import avance_lote, hora_local
from radar.estudio_redes import (ElementoCola, cola, enlaces, estudio_de, guardar, leer_formulario,
                                 sin_instagram_revisado, siguiente)
from radar.exclusion import email_excluido, empresas_excluidas
from radar.ficha import PREFIJO_REVISION
from radar import motor
from radar.nombres import sin_tildes
from radar.puntuacion import (CONTACTOS, ORDEN_GRUPOS, Empresa, EmailEmpresa, Puntuacion, cargar_empresas, presente,
                              nombre_plantilla, puntuar_empresa, senal_presente)
from radar.senales.catalogo import catalogo
from radar.senales.estudio import CALIDADES, FASE, NOMBRES_RED, REDES, RevisionRed, umbrales
from radar.senales.informe import formatear_valor
from radar.zonas import nombre_provincia, provincia_por_codigo

# Campos de revisión manual de docs/04; la ficha puede añadir otros con `revision_manual:<campo>`.
# Las redes ya no van aquí: tienen su propio estudio (estudio de redes).
# anuncios_activos y anuncios_con_video: mirando la Biblioteca de anuncios de Meta (enlace en la ficha;
# docs/06, ampliación 7, primer paso a mano).
CAMPOS_REVISION = ("anuncios_activos", "anuncios_con_video", "apertura_reciente")
VALORES_REVISION = ("sí", "no")
ESTADOS_EMAIL = ("verificado", "arriesgado", "desconocido", "invalido", "sin_verificar", "sin_email")
_RANGO_ESTADO = {"verificado": 0, "arriesgado": 1, "desconocido": 2, None: 3, "invalido": 4}


def fecha(iso: str | None) -> str:
    return hora_local(iso) if iso else ""


def fecha_archivo(ruta: Path) -> str:
    return datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def enlace_seguro(url: str | None) -> str | None:
    """Solo enlaces http(s): una URL sacada de una web no puede ser `javascript:`."""
    if url and url.strip().lower().startswith(("http://", "https://")):
        return url.strip()
    return None


# --- Lotes -----------------------------------------------------------------------------------------

def lotes(con: sqlite3.Connection) -> list[dict]:
    filas = con.execute("SELECT * FROM lotes ORDER BY creado_en DESC, id DESC").fetchall()
    salida = []
    for f in filas:
        ultima = con.execute("SELECT fin FROM ejecuciones WHERE lote_id = ? AND fase = 'exportar'"
                             " ORDER BY id DESC LIMIT 1", (f["id"],)).fetchone()
        salida.append({"id": f["id"], "nombre": f["nombre"], "cliente": f["cliente"], "creado": fecha(f["creado_en"]),
                       "avance": avance_lote(con, f["id"]), "exportado": fecha(ultima["fin"]) if ultima else ""})
    return salida


def lote_por_id(con: sqlite3.Connection, lote_id: int) -> sqlite3.Row:
    fila = con.execute("SELECT * FROM lotes WHERE id = ?", (lote_id,)).fetchone()
    if fila is None:
        raise ErrorRadar("No existe ese lote")
    return fila


# --- Empresas de un lote ---------------------------------------------------------------------------

def mejor_email(empresa: Empresa) -> EmailEmpresa | None:
    """El email que mejor representa a la empresa: el de mejor estado; a igualdad, el de persona."""
    candidatos = [m for m in empresa.emails if not m.excluido]
    if not candidatos:
        return None
    return min(candidatos, key=lambda m: (_RANGO_ESTADO.get(m.estado, 3), m.tipo != "personal", m.id))


def estado_email(m: EmailEmpresa | None) -> str:
    if m is None:
        return "sin_email"
    return m.estado or "sin_verificar"


@dataclass
class FilaEmpresa:
    id: int
    nombre: str
    dominio: str | None
    municipio: str
    provincia: str
    grupo: str
    motivo: str
    claves: list[str] = field(default_factory=list)
    apoyo: list[str] = field(default_factory=list)
    persona: str = ""
    cargo: str = ""
    email: str = ""
    estado: str = "sin_email"
    excluida: bool = False
    servicio: str = ""
    plantilla: str = ""  # nombre de la plantilla de Smartlead
    tipo: str = ""  # tipo de negocio
    contacto: str = ""  # clave de CONTACTOS
    contacto_detalle: str = ""
    direccion: str = ""  # dirección de su web, en texto
    lat: float | None = None
    lon: float | None = None
    precision: str = ""  # exacta | municipio | "" (sin ubicar)
    ubicacion: str = ""  # cómo se ha situado en el mapa
    senales: list[str] = field(default_factory=list)  # ids de las señales presentes (para las métricas)


@dataclass
class TablaLote:
    lote: dict
    ficha: bool
    filas: list[FilaEmpresa]
    total: int
    grupos: dict[str, int]
    senales: list[tuple[str, str]]  # (id, nombre) que aparecen en el lote, para el filtro
    municipios: list[str]
    servicios: list[str]
    provincias: list[str] = field(default_factory=list)
    zona: tuple[float, float, float, float] | None = None  # sur, oeste, norte, este
    sin_ubicar: int = 0  # de las filas que se enseñan
    provincia: str = ""  # la del filtro si es solo una, con su nombre (aunque llegue el código del INE)
    tipos: list[tuple[str, int]] = field(default_factory=list)  # (tipo de negocio, empresas), para filtro y resumen
    contactos: dict[str, int] = field(default_factory=dict)  # contacto → empresas
    plantillas: list[tuple[str, str]] = field(default_factory=list)  # (id, "nombre (empresas)"), para el filtro


# --- Métricas del lote filtrado (pedidas por el usuario el 2026-12-10) ------------------------------------

ESTADOS_WEB = {"ok": "Analizada", "sin_web": "Sin web", "caida": "Caída", "no_encontrada": "No encontrada",
               "bloqueada_antibots": "Bloquea robots (antibots)", "bloqueada_robots": "No permite robots",
               "redirige_fuera": "Redirige a otra web", "aparcada": "Aparcada", None: "Sin analizar todavía"}
TRAMOS_SEGUIDORES = ((500, "menos de 500"), (2_000, "500 a 2.000"), (10_000, "2.000 a 10.000"),
                     (None, "10.000 o más"))
MAX_BARRAS = 10


@dataclass
class Barra:
    texto: str
    n: int
    parte: float = 0.0       # sobre las empresas filtradas (0–1)
    ancho: float = 0.0       # sobre la barra más larga de su gráfica (0–100)
    filtro: tuple[str, str] | None = None  # ("grupo", "A"): un clic añade ese filtro
    clase: str = ""          # color propio (los grupos llevan el suyo, como en el mapa)


@dataclass
class Grafica:
    titulo: str
    barras: list[Barra]
    nota: str = ""


def _grafica(titulo: str, cuentas: dict, total: int, *, nota: str = "", filtro: str = "", textos: dict | None = None,
             orden: list | None = None, clases: dict | None = None, maximo: int = MAX_BARRAS,
             otros: bool = True) -> Grafica:
    """Barras de más a menos (o en `orden`); lo que no cabe se junta en «Otros» (sin filtro), salvo con
    `otros=False` (las señales: una empresa tiene varias, y sumarlas no dice nada)."""
    claves = [k for k in orden if cuentas.get(k)] if orden else sorted(cuentas, key=lambda k: (-cuentas[k], str(k)))
    resto = 0
    if len(claves) > maximo:
        resto = sum(cuentas[k] for k in claves[maximo - 1:]) if otros else 0
        claves = claves[:maximo - 1 if otros else maximo]
    barras = [Barra((textos or {}).get(k, k if k is not None else "—"), cuentas[k],
                    filtro=(filtro, str(k)) if filtro and k is not None else None, clase=(clases or {}).get(k, ""))
              for k in claves]
    if resto:
        barras.append(Barra("Otros", resto))
    mayor = max((b.n for b in barras), default=0)
    for b in barras:
        b.parte = b.n / total if total else 0.0
        b.ancho = 100 * b.n / mayor if mayor else 0.0
    return Grafica(titulo, barras, nota)


def _contar(valores) -> dict:
    cuentas: dict = {}
    for v in valores:
        cuentas[v] = cuentas.get(v, 0) + 1
    return cuentas


def metricas_lote(con: sqlite3.Connection, tabla: "TablaLote") -> dict:
    """Cifras y gráficas de las empresas que deja el filtro (las mismas de la tabla y el mapa)."""
    filas = tabla.filas
    total = len(filas)
    ids = json.dumps([f.id for f in filas])
    web = {r[0]: r[1] for r in con.execute(
        "SELECT id, estado_perfil FROM empresas WHERE id IN (SELECT value FROM json_each(?))", (ids,))}
    meta = {r[0]: r[1] for r in con.execute(
        "SELECT empresa_id, resultado FROM anuncios_meta_busquedas WHERE empresa_id IN (SELECT value FROM json_each(?))",
        (ids,))}
    instagram = {r[0]: (r[1], r[2]) for r in con.execute(
        "SELECT empresa_id, resultado, json_extract(datos_json, '$.seguidores') FROM instagram_lecturas l"
        " WHERE empresa_id IN (SELECT value FROM json_each(?)) AND leida_en = (SELECT MAX(leida_en)"
        " FROM instagram_lecturas WHERE empresa_id = l.empresa_id)", (ids,))}
    nombres_senal = dict(tabla.senales)

    def tramo(seguidores):
        if seguidores is None:
            return None
        return next(texto for tope, texto in TRAMOS_SEGUIDORES if tope is None or seguidores < tope)

    meta_textos = {"con_anuncios": "Anuncia ahora", "sin_anuncios": "Sin anuncios", "error": "Error al buscar",
                   None: "Sin buscar todavía"}
    ig_textos = {"leida": "Perfil leído", "privada": "Cuenta privada", "no_existe": "La cuenta ya no existe",
                 None: "Sin leer todavía"}
    con_web = sum(f.dominio is not None for f in filas)
    anuncian = sum(meta.get(f.id) == "con_anuncios" for f in filas)
    listos = sum(f.contacto == "listo" for f in filas)
    cifras = [("Empresas", total, f"de {tabla.total} del lote" if total != tabla.total else "todo el lote"),
              ("Con web", con_web, f"{100 * con_web / total:.0f} %" if total else ""),
              ("Anuncian en Meta", anuncian, f"{100 * anuncian / total:.0f} %" if total else ""),
              ("Listas para escribir", listos, f"{100 * listos / total:.0f} %" if total else "")]
    senales = _contar(s for f in filas for s in f.senales)
    graficas = [
        _grafica("Grupo", _contar(f.grupo for f in filas), total, filtro="grupo",
                 orden=["A", "B", "C", "descartada", "sin ficha"],
                 clases={g: f"grupo-{g.split()[0]}" for g in ("A", "B", "C", "descartada", "sin ficha")}),
        _grafica("Señales más frecuentes", senales, total, filtro="senal", maximo=12, otros=False,
                 textos={k: nombres_senal.get(k, k) for k in senales},
                 nota="Las 12 más frecuentes. Cada empresa cuenta en todas las suyas: los porcentajes no suman 100."),
        _grafica("Provincia", _contar(f.provincia or None for f in filas), total, filtro="provincia",
                 textos={None: "Sin provincia"}),
        _grafica("Municipio", _contar(f.municipio or None for f in filas), total, filtro="municipio",
                 textos={None: "Sin municipio en la lista"},
                 nota="El municipio de la lista de entrada (el mismo del filtro); la provincia sale también de la dirección."),
        _grafica("Tipo de negocio", _contar(f.tipo or None for f in filas), total, filtro="tipo",
                 textos={None: "Sin tipo"}),
        _grafica("Análisis de la web", _contar(web.get(f.id) for f in filas), total,
                 textos=ESTADOS_WEB, orden=list(ESTADOS_WEB)),
        _grafica("Meta (Biblioteca de anuncios)", _contar(meta.get(f.id) for f in filas), total,
                 textos=meta_textos, orden=list(meta_textos)),
        _grafica("Instagram", _contar(instagram.get(f.id, (None, None))[0] for f in filas), total,
                 textos=ig_textos, orden=list(ig_textos)),
        _grafica("Seguidores en Instagram", _contar(tramo(instagram[f.id][1]) for f in filas
                                                    if f.id in instagram and instagram[f.id][1] is not None),
                 total, orden=[t for _tope, t in TRAMOS_SEGUIDORES],
                 nota="Solo las empresas con el perfil leído."),
        _grafica("Contacto", _contar(f.contacto for f in filas), total, filtro="contacto", textos=CONTACTOS,
                 orden=list(CONTACTOS)),
        _grafica("Estado del email", _contar(f.estado for f in filas), total, filtro="email",
                 textos={e: e.replace("_", " ") for e in ESTADOS_EMAIL}, orden=list(ESTADOS_EMAIL)),
    ]
    return {"cifras": cifras, "graficas": [g for g in graficas if g.barras]}


def leer_zona(texto: str) -> tuple[float, float, float, float] | None:
    """'sur,oeste,norte,este' (grados) → tupla ordenada; None si no es una zona válida."""
    try:
        sur, oeste, norte, este = (float(x) for x in texto.split(","))
    except ValueError:
        return None
    sur, norte = sorted((sur, norte))
    oeste, este = sorted((oeste, este))
    if not (-90 <= sur <= 90 and -90 <= norte <= 90 and -180 <= oeste <= 180 and -180 <= este <= 180):
        return None
    return sur, oeste, norte, este


def en_zona(lat: float | None, lon: float | None, zona: tuple[float, float, float, float]) -> bool:
    return lat is not None and lon is not None and zona[0] <= lat <= zona[2] and zona[1] <= lon <= zona[3]


def datos_mapa(tabla: "TablaLote") -> dict:
    """Lo que necesita el mapa del panel (va en la página como JSON, sin datos de personas)."""
    puntos = [{"id": f.id, "nombre": f.nombre or f.dominio or "(sin nombre)", "grupo": f.grupo.split()[0],
               "lat": f.lat, "lon": f.lon, "precision": f.precision, "ubicacion": f.ubicacion,
               "municipio": f.municipio, "provincia": f.provincia}
              for f in tabla.filas if f.lat is not None]
    return {"puntos": puntos, "lote": tabla.lote["id"], "zona": tabla.zona, "provincia": tabla.provincia,
            "provincias": {str(c).zfill(2): provincia_por_codigo(c) for c in range(1, 53)}}


def _puntuar(empresas: list[Empresa], ficha: dict | None) -> list[Puntuacion]:
    if ficha is None:
        return [Puntuacion(e, "sin ficha", "el cliente del lote no tiene ficha") for e in empresas]
    return [puntuar_empresa(e, ficha) for e in empresas]


SIN_TIPO = "sin reconocer"
SIN_PLANTILLA = "ninguna"
MODOS_SENAL = ("alguna", "todas")

Filtro = str | list[str] | tuple[str, ...] | None


def valores(filtro: Filtro) -> list[str]:
    """Los valores elegidos de un filtro (uno o varios; vacío = sin filtrar), sin repetir y en orden."""
    lista = [filtro] if isinstance(filtro, str) else list(filtro or [])
    return list(dict.fromkeys(v.strip() for v in lista if v and v.strip()))


def opciones_filtros(tabla: "TablaLote") -> dict[str, list[tuple[str, str]]]:
    """(valor, texto) de cada filtro de la tabla del lote."""
    def pares(xs):
        return [(x, x) for x in xs]
    return {"grupo": pares(ORDEN_GRUPOS), "senal": tabla.senales,
            "tipo": [(tp, f"{tp} ({n})") for tp, n in tabla.tipos],
            "contacto": [(c, f"{texto} ({tabla.contactos[c]})") for c, texto in CONTACTOS.items()
                         if tabla.contactos.get(c)],
            "email": [(e, e.replace("_", " ")) for e in ESTADOS_EMAIL], "municipio": pares(tabla.municipios),
            "provincia": pares(tabla.provincias), "servicio": pares(tabla.servicios),
            "plantilla": tabla.plantillas}


def _texto_busqueda(r: Puntuacion) -> str:
    e = r.empresa
    partes = [e.fila.get("nombre"), e.fila.get("dominio"), e.fila.get("municipio"), r.provincia,
              e.fila.get("codigo_postal"), texto_direccion(e.direccion)]
    return sin_tildes(" ".join(str(x) for x in partes if x))


def tabla_lote(con: sqlite3.Connection, lote_id: int, *, grupo: Filtro = None, senal: Filtro = None,
               email: Filtro = None, municipio: Filtro = None, servicio: Filtro = None, provincia: Filtro = None,
               zona: str = "", tipo: Filtro = None, contacto: Filtro = None, senal_modo: str = "alguna",
               buscar: str = "", plantilla: Filtro = None) -> TablaLote:
    """La tabla del lote. Cada filtro admite varios valores: dentro de un filtro basta con uno (grupo A o B); entre
    filtros, se cumplen todos (A o B, y además en Murcia). Las señales, con `senal_modo` "todas", piden todas las
    elegidas. `buscar` busca en el nombre, la web, el municipio, la provincia, el código postal y la dirección."""
    lote = lote_por_id(con, lote_id)
    ficha = cargar_ficha(lote["cliente"])
    nombres = {k: d.nombre for k, d in catalogo().items()}
    version = motor.version(con)
    resultados = _puntuar(cargar_empresas(con, lote["id"]), ficha)
    motor.guardar_si_vieja(con, lote["id"], ficha, lote["cliente"], resultados, version)

    presentes: set[str] = set()
    municipios: set[str] = set()
    provincias: set[str] = set()
    grupos: dict[str, int] = {}
    caja = leer_zona(zona) if zona else None
    grupos_f, senales_f, emails_f, servicios_f, tipos_f, contactos_f, plantillas_f = (
        set(valores(x)) for x in (grupo, senal, email, servicio, tipo, contacto, plantilla))
    municipios_f = {m.lower() for m in valores(municipio)}
    provincias_f = {nombre_provincia(p) or provincia_por_codigo(p) or p for p in valores(provincia)}
    todas = senal_modo == "todas"
    buscado = sin_tildes(buscar.strip()).split()
    tipos: dict[str, int] = {}
    contactos: dict[str, int] = {}
    por_plantilla: dict[str, int] = {}
    for r in resultados:
        if r.provincia:
            provincias.add(r.provincia)
        grupos[r.grupo] = grupos.get(r.grupo, 0) + 1
        tipos[r.tipo or SIN_TIPO] = tipos.get(r.tipo or SIN_TIPO, 0) + 1
        contactos[r.contacto] = contactos.get(r.contacto, 0) + 1
        por_plantilla[r.plantilla] = por_plantilla.get(r.plantilla, 0) + 1
        presentes |= {k for k, s in r.empresa.senales.items() if presente(s.valor) and k != "TIPO_NEGOCIO"}
        if (r.empresa.fila.get("municipio") or "").strip():
            municipios.add(r.empresa.fila["municipio"].strip())
    revisiones = [k for k in (ficha or {}).get("senales_clave", []) + (ficha or {}).get("senales_apoyo", [])
                  if k.startswith(PREFIJO_REVISION)]
    opciones = sorted(((k, nombres.get(k, k)) for k in presentes), key=lambda x: x[1].lower())
    opciones += [(k, "revisión manual: " + k[len(PREFIJO_REVISION):].replace("_", " ")) for k in revisiones]

    filas = []
    for r in sorted(resultados, key=lambda r: (ORDEN_GRUPOS.get(r.grupo, 9), -r.puntos,
                                                r.empresa.fila["dominio"] or "")):
        e = r.empresa
        m = mejor_email(e)
        if grupos_f and r.grupo not in grupos_f:
            continue
        if senales_f and not (all if todas else any)(senal_presente(e, s) is not None for s in senales_f):
            continue
        if emails_f and estado_email(m) not in emails_f:
            continue
        if municipios_f and (e.fila.get("municipio") or "").strip().lower() not in municipios_f:
            continue
        if servicios_f and r.servicio not in servicios_f:
            continue
        if tipos_f and (r.tipo or SIN_TIPO) not in tipos_f:
            continue
        if contactos_f and r.contacto not in contactos_f:
            continue
        if plantillas_f and (r.plantilla or SIN_PLANTILLA) not in plantillas_f:
            continue
        if provincias_f and r.provincia not in provincias_f:
            continue
        if buscado and not all(palabra in _texto_busqueda(r) for palabra in buscado):
            continue
        sitio = geo.ubicar(e.fila, e.direccion)
        if caja and not en_zona(sitio.lat if sitio else None, sitio.lon if sitio else None, caja):
            continue
        persona = e.personas.get(m.persona_id) if m and m.persona_id else None
        if persona is None and e.personas:
            persona = min(e.personas.values(), key=lambda p: (p["prioridad_cargo"] or 99, p["id"]))
        filas.append(FilaEmpresa(
            id=e.id, nombre=e.fila.get("nombre") or "", dominio=e.fila["dominio"],
            municipio=e.fila.get("municipio") or "", provincia=r.provincia or "", grupo=r.grupo, motivo=r.motivo,
            servicio=r.servicio, plantilla=nombre_plantilla(ficha, r.plantilla), tipo=r.tipo or "", contacto=r.contacto, contacto_detalle=r.contacto_detalle,
            claves=[s.nombre for s in (senal_presente(e, k) for k in r.claves) if s],
            apoyo=[s.nombre for s in (senal_presente(e, k) for k, p in r.encaje if p > 0) if s],
            persona=persona["nombre_completo"] if persona else "", cargo=(persona["cargo"] or "") if persona else "",
            email=m.email if m else "", estado=estado_email(m), excluida=e.excluida,
            direccion=texto_direccion(e.direccion), lat=sitio.lat if sitio else None,
            lon=sitio.lon if sitio else None, precision=sitio.precision if sitio else "",
            ubicacion=sitio.texto if sitio else "",
            senales=[k for k, s in e.senales.items() if presente(s.valor) and k != "TIPO_NEGOCIO"]))
    return TablaLote(lote=dict(lote), ficha=ficha is not None, filas=filas, total=len(resultados), grupos=grupos,
                     senales=opciones, municipios=sorted(municipios, key=str.lower),
                     servicios=[sv["nombre"] for sv in (ficha or {}).get("servicios") or []],
                     provincias=sorted(provincias, key=str.lower), zona=caja,
                     sin_ubicar=sum(f.lat is None for f in filas),
                     provincia=next(iter(provincias_f)) if len(provincias_f) == 1 else "",
                     tipos=sorted(tipos.items(), key=lambda x: (x[0] == SIN_TIPO, -x[1], x[0].lower())),
                     contactos=contactos,
                     plantillas=[(p["id"], f"{p['nombre']} ({por_plantilla[p['id']]})")
                                 for p in (ficha or {}).get("plantillas") or [] if por_plantilla.get(p["id"])]
                     + ([(SIN_PLANTILLA, f"sin plantilla ({por_plantilla['']})")] if por_plantilla.get("") and
                        (ficha or {}).get("plantillas") else []))


def texto_direccion(d: dict | None) -> str:
    """'Avda. Libertad 12, 30009 Murcia' a partir de la fila de direcciones."""
    if not d:
        return ""
    lugar = " ".join(p for p in (d.get("codigo_postal"), d.get("municipio")) if p)
    return ", ".join(p for p in (d.get("calle"), lugar) if p)


# --- Ficha de empresa ------------------------------------------------------------------------------

def campos_revision(ficha: dict | None) -> list[str]:
    campos = list(CAMPOS_REVISION)
    for k in (ficha or {}).get("senales_clave", []) + (ficha or {}).get("senales_apoyo", []):
        if k.startswith(PREFIJO_REVISION) and k[len(PREFIJO_REVISION):] not in campos:
            campos.append(k[len(PREFIJO_REVISION):])
    return campos


def ficha_empresa(con: sqlite3.Connection, empresa_id: int, lote_id: int | None = None) -> dict:
    empresa = con.execute("SELECT * FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if empresa is None:
        raise ErrorRadar("No existe esa empresa")
    lotes_empresa = con.execute(
        "SELECT l.* FROM lote_empresas le JOIN lotes l ON l.id = le.lote_id WHERE le.empresa_id = ?"
        " ORDER BY l.creado_en DESC, l.id DESC", (empresa_id,)).fetchall()
    lote = next((l for l in lotes_empresa if l["id"] == lote_id), lotes_empresa[0] if lotes_empresa else None)
    ficha = cargar_ficha(lote["cliente"]) if lote else None
    grupo = None
    e = None
    if lote is not None:
        e = next(iter(cargar_empresas(con, lote["id"], [empresa_id])), None)
        if e is not None:
            p = _puntuar([e], ficha)[0]
            grupo = {"grupo": p.grupo, "motivo": p.motivo, "excluida": e.excluida, "servicio": p.servicio,
                     "oferta": p.oferta_entrada, "provincia": p.provincia, "tipo": p.tipo,
                     "tipo_evidencia": p.tipo_evidencia, "contacto": CONTACTOS.get(p.contacto, p.contacto),
                     "contacto_detalle": p.contacto_detalle,
                     "plantilla": nombre_plantilla(ficha, p.plantilla), "plantilla_id": p.plantilla}
    excluida = lote is not None and empresa_id in set(empresas_excluidas(con, lote["id"]))

    definiciones = catalogo()
    senales = []
    for f in con.execute("SELECT * FROM senales_actuales WHERE empresa_id = ?", (empresa_id,)):
        d = definiciones.get(f["senal"])
        if d is None:  # se quitó del catálogo
            continue
        valor = json.loads(f["valor_json"]) if f["valor_json"] is not None else None
        senales.append({"id": f["senal"], "nombre": d.nombre,
                        "familia": d.familia, "valor": formatear_valor(valor),
                        "positiva": presente(valor), "evidencia": f["evidencia"] or "",
                        "url": enlace_seguro(f["url_origen"]), "url_texto": f["url_origen"] or "",
                        "confianza": f["confianza"] or "", "fecha": fecha(f["observada_en"])})
    ig = estudio_de(con, empresa_id).redes.get("instagram")
    if ig is not None:  # lo que vio la persona manda sobre los enlaces de la web (como al puntuar)
        obs = sin_instagram_revisado(ig)
        senales = [s for s in senales if s["id"] != "SIN_INSTAGRAM"]
        senales.append({"id": "SIN_INSTAGRAM", "nombre": definiciones["SIN_INSTAGRAM"].nombre, "familia": "redes",
                        "valor": formatear_valor(obs.valor), "positiva": presente(obs.valor),
                        "evidencia": obs.evidencia or "", "url": enlace_seguro(obs.url_origen),
                        "url_texto": obs.url_origen or "", "confianza": obs.confianza or "",
                        "fecha": fecha(con.execute(
                            "SELECT MAX(revisada_en) FROM redes_revisadas WHERE empresa_id = ? AND red = 'instagram'",
                            (empresa_id,)).fetchone()[0])})
    hoy = fecha(ahora())
    for s in (e.senales.values() if e is not None else []):  # las de Instagram y Meta no se guardan: salen al puntuar
        d = definiciones.get(s.id)
        if d is not None and d.fase in ("instagram", "meta"):
            senales.append({"id": s.id, "nombre": d.nombre, "familia": d.familia, "valor": formatear_valor(s.valor),
                            "positiva": presente(s.valor), "evidencia": s.evidencia or "", "url": enlace_seguro(s.url),
                            "url_texto": s.url or "", "confianza": s.confianza or "", "fecha": hoy})
    orden = list(definiciones)
    senales.sort(key=lambda s: (orden.index(s["id"]) if s["id"] in orden else len(orden), s["id"]))

    personas = [dict(f) | {"url": enlace_seguro(f["url_origen"]), "fecha": fecha(f["extraida_en"]),
                           "fuente_texto": ETIQUETAS_FUENTE.get(f["fuente"] or "web", f["fuente"])}
                for f in con.execute("SELECT * FROM personas WHERE empresa_id = ?"
                                     " ORDER BY COALESCE(prioridad_cargo, 99), id", (empresa_id,))]
    nombres_persona = {p["id"]: p["nombre_completo"] for p in personas}
    emails = [dict(f) | {"persona": nombres_persona.get(f["persona_id"], ""), "fecha": fecha(f["verificado_en"]),
                         "excluido": email_excluido(con, f["email"])}
              for f in con.execute("SELECT * FROM emails WHERE empresa_id = ? ORDER BY id", (empresa_id,))]
    historial = [{"nombre": definiciones[f["senal"]].nombre if f["senal"] in definiciones else f["senal"],
                  "valor": formatear_valor(json.loads(f["valor_json"]) if f["valor_json"] is not None else None),
                  "evidencia": f["evidencia"] or "", "fecha": fecha(f["observada_en"])}
                 for f in con.execute("SELECT * FROM observaciones WHERE empresa_id = ?"
                                      " ORDER BY observada_en DESC, id DESC LIMIT 200", (empresa_id,))]
    fila_dir = con.execute("SELECT * FROM direcciones WHERE empresa_id = ?", (empresa_id,)).fetchone()
    direccion = None
    if fila_dir is not None:
        direccion = dict(fila_dir) | {"texto": texto_direccion(dict(fila_dir)), "url": enlace_seguro(fila_dir["url_origen"]),
                                      "fecha": fecha(fila_dir["obtenida_en"])}
    sitio = geo.ubicar(dict(empresa), dict(fila_dir) if fila_dir else None)
    revisiones = [dict(f) | {"fecha": fecha(f["revisada_en"])}
                  for f in con.execute("SELECT * FROM revisiones_manuales WHERE empresa_id = ?"
                                       " ORDER BY revisada_en DESC, id DESC", (empresa_id,))]
    return {
        "empresa": dict(empresa) | {"web": enlace_seguro(f"https://{empresa['dominio']}") if empresa["dominio"] else None,
                                    "perfil_fecha": fecha(empresa["perfil_en"])},
        "lote": dict(lote) if lote else None, "lotes": [dict(l) for l in lotes_empresa], "grupo": grupo,
        "excluida": excluida, "senales": senales, "personas": personas, "emails": emails,
        "historial": historial, "revisiones": revisiones, "campos": campos_revision(ficha),
        "direccion": direccion, "ubicacion": sitio,
        "valores": VALORES_REVISION, "instagram": instagram_de(con, empresa_id, lote["id"] if lote else None),
        "meta": meta_de(con, empresa_id, lote["id"] if lote else None),
    }


def meta_de(con: sqlite3.Connection, empresa_id: int, lote_id: int | None) -> dict | None:
    """Lo que se sabe de la empresa en la Biblioteca de anuncios de Meta (None si aún no se ha buscado)."""
    from radar.meta_metricas import lecturas, medianas, metricas_empresa, metricas_lote

    b = con.execute("SELECT * FROM anuncios_meta_busquedas WHERE empresa_id = ?", (empresa_id,)).fetchone()
    if b is None:
        return None
    m = metricas_empresa(con, empresa_id)
    lote = medianas(list(metricas_lote(con, lote_id).values())) if lote_id is not None and m is not None else None
    if lote is not None and lote.anunciantes < 3:  # con una o dos empresas, la mediana no dice nada
        lote = None
    if m is not None:
        m.lecturas = lecturas(m, lote)
    anuncios = [dict(f) | {"url": enlace_seguro(f"https://www.facebook.com/ads/library/?id={f['biblioteca_id']}")}
                for f in con.execute("SELECT * FROM anuncios_meta WHERE empresa_id = ?"
                                     " ORDER BY estado = 'activo' DESC, inicio DESC LIMIT 30", (empresa_id,))]
    return {"resultado": b["resultado"], "detalle": b["detalle"] or "", "fecha": fecha(b["buscada_en"]),
            "intentos": b["intentos"], "m": m, "anuncios": anuncios,
            "lote": lote,
            "max_mes": max((n for _, n in m.meses), default=0) if m else 0}


def instagram_de(con: sqlite3.Connection, empresa_id: int, lote_id: int | None) -> dict | None:
    """Métricas de Instagram de la última lectura de la extensión (None si nunca se leyó)."""
    from radar.instagram_metricas import lecturas, medianas_lote, metricas_de, ultima_lectura

    fila = ultima_lectura(con, empresa_id)
    if fila is None:
        return None
    metricas = metricas_de(fila)
    lote = medianas_lote(con, lote_id) if lote_id is not None and metricas is not None else None
    if metricas is not None:
        metricas.lecturas = lecturas(metricas, lote)
        metricas.url = enlace_seguro(metricas.url)
        metricas.web = enlace_seguro(metricas.web) or metricas.web
        for p in metricas.destacadas:
            p.enlace = enlace_seguro(p.enlace)
    maximo = max((n for _, n in metricas.meses), default=0) if metricas else 0
    from radar.instagram_busqueda import estado_candidata

    return {"resultado": fila["resultado"], "usuario": fila["usuario"], "fecha": fecha(fila["leida_en"]),
            "propuesta": estado_candidata(con, empresa_id, fila["usuario"]) == "propuesta",
            "detalle": fila["detalle"] or "", "m": metricas, "lote": lote if lote and lote.cuentas >= 3 else None,
            "max_mes": maximo}


def revisar(con: sqlite3.Connection, empresa_id: int, campo: str, valor: str, nota: str, campos: list[str]) -> None:
    """Guarda una revisión manual. La última de cada campo es la que cuenta."""
    if campo not in campos:
        raise ErrorRadar(f"Campo de revisión no válido: {campo}")
    if valor not in VALORES_REVISION:
        raise ErrorRadar("El valor de la revisión tiene que ser sí o no")
    if con.execute("SELECT 1 FROM empresas WHERE id = ?", (empresa_id,)).fetchone() is None:
        raise ErrorRadar("No existe esa empresa")
    with con:
        con.execute("INSERT INTO revisiones_manuales (empresa_id, campo, valor, nota, autor, revisada_en)"
                    " VALUES (?, ?, ?, ?, 'panel', ?)", (empresa_id, campo, valor, nota.strip()[:500] or None, ahora()))


# --- Estudio de redes ------------------------------------------------------------------------------

CAMPOS_RED = ("perfil", "url", "ultima", "publicaciones", "videos", "seguidores", "calidad", "nota")


def _ficha_del_lote(lote: sqlite3.Row) -> dict:
    ficha = cargar_ficha(lote["cliente"])
    if ficha is None:
        raise ErrorRadar(f"El cliente {lote['cliente']} no tiene ficha en clientes/: sin ella no se sabe qué empresas"
                         " pueden salir en una campaña.")
    return ficha


def cola_redes(con: sqlite3.Connection, lote_id: int) -> dict:
    lote = lote_por_id(con, lote_id)
    elementos = cola(con, lote_id, _ficha_del_lote(lote))
    cuenta = {estado: sum(x.estado == estado for x in elementos) for estado in ("pendiente", "caducada", "revisada")}
    return {"lote": dict(lote), "elementos": elementos, "cuenta": cuenta, "primera": siguiente(elementos, 0),
            "validez": int(umbrales()["validez_dias"])}


def _numero(n: int | None) -> str:
    return "" if n is None else str(n)


def _valores_guardados(revisiones: dict[str, RevisionRed], links) -> dict[str, dict[str, str]]:
    """El formulario relleno con la última revisión; si no la hay, con el enlace de su web."""
    web = {l.red: l.url for l in links if l.origen == "web"}
    salida = {}
    for red in REDES:
        r = revisiones.get(red)
        if r is None:
            salida[red] = {c: "" for c in CAMPOS_RED} | {"url": web.get(red, "")}
            continue
        salida[red] = {"perfil": "si" if r.tiene_perfil else "no", "url": r.perfil_url or web.get(red, ""),
                       "ultima": r.ultima_publicacion.isoformat() if r.ultima_publicacion else "",
                       "publicaciones": _numero(r.publicaciones_90d), "videos": _numero(r.videos_90d),
                       "seguidores": _numero(r.seguidores), "calidad": r.calidad or "", "nota": r.nota or ""}
    return salida


def formulario_redes(con: sqlite3.Connection, lote_id: int, empresa_id: int,
                     campos: dict[str, str] | None = None) -> dict:
    """Lo que necesita la página de una empresa del estudio (con lo enviado, si hubo un error)."""
    lote = lote_por_id(con, lote_id)
    ficha = _ficha_del_lote(lote)
    e = next(iter(cargar_empresas(con, lote_id, [empresa_id])), None)
    if e is None:
        raise ErrorRadar("No existe esa empresa en el lote")
    elementos = cola(con, lote_id, ficha)
    por_revisar = [x for x in elementos if x.estado != "revisada"]
    links = enlaces(e)
    if campos is not None:
        valores = {red: {c: campos.get(f"{red}_{c}", "") for c in CAMPOS_RED} for red in REDES}
    else:
        valores = _valores_guardados(e.redes, links)
    definiciones = catalogo()
    senales = [{"nombre": d.nombre, "valor": formatear_valor(e.senales[k].valor), "evidencia": e.senales[k].evidencia or "",
                "positiva": presente(e.senales[k].valor)}
               for k, d in definiciones.items() if d.fase == FASE and k in e.senales]
    return {
        "lote": dict(lote),
        "empresa": e.fila | {"id": e.id, "web": enlace_seguro(f"https://{e.fila['dominio']}") if e.fila["dominio"] else None},
        "enlaces": links, "valores": valores, "senales": senales, "nombres_red": NOMBRES_RED, "calidades": CALIDADES,
        "posicion": next((i for i, x in enumerate(por_revisar, 1) if x.empresa_id == empresa_id), None),
        "por_revisar": len(por_revisar), "en_cola": any(x.empresa_id == empresa_id for x in elementos),
        "siguiente": siguiente(elementos, empresa_id), "hoy": date.today().isoformat(),
    }


def guardar_redes(con: sqlite3.Connection, lote_id: int, empresa_id: int, campos: dict[str, str]) -> ElementoCola | None:
    """Guarda el estudio de una empresa del lote y devuelve la siguiente por revisar."""
    lote = lote_por_id(con, lote_id)
    ficha = _ficha_del_lote(lote)
    if con.execute("SELECT 1 FROM lote_empresas WHERE lote_id = ? AND empresa_id = ?",
                   (lote_id, empresa_id)).fetchone() is None:
        raise ErrorRadar("No existe esa empresa en el lote")
    guardar(con, empresa_id, leer_formulario(campos), autor="panel")
    return siguiente(cola(con, lote_id, ficha), empresa_id)


# --- Exclusiones y créditos ------------------------------------------------------------------------

def exclusiones(con: sqlite3.Connection, buscar: str = "", limite: int = 200) -> tuple[list[dict], int]:
    total = con.execute("SELECT COUNT(*) FROM exclusiones").fetchone()[0]
    patron = f"%{buscar.strip().lower()}%"
    filas = con.execute(
        "SELECT * FROM exclusiones WHERE valor LIKE ? OR LOWER(COALESCE(motivo, '')) LIKE ?"
        " ORDER BY creada_en DESC, id DESC LIMIT ?", (patron, patron, limite)).fetchall()
    return [dict(f) | {"fecha": fecha(f["creada_en"])} for f in filas], total


def creditos(con: sqlite3.Connection) -> dict:
    por_verificador = [dict(f) for f in con.execute(
        "SELECT verificador, COUNT(*) AS llamadas, SUM(cantidad) AS creditos, MIN(gastado_en) AS desde,"
        " MAX(gastado_en) AS hasta FROM creditos GROUP BY verificador ORDER BY creditos DESC")]
    for f in por_verificador:
        f["desde"], f["hasta"] = fecha(f["desde"]), fecha(f["hasta"])
    por_lote = [dict(f) for f in con.execute(
        "SELECT COALESCE(l.nombre, '(lote borrado)') AS lote, c.verificador, COUNT(*) AS llamadas,"
        " SUM(c.cantidad) AS creditos FROM creditos c LEFT JOIN lotes l ON l.id = c.lote_id"
        " GROUP BY c.lote_id, c.verificador ORDER BY lote, c.verificador")]
    por_mes = [dict(f) for f in con.execute(
        "SELECT SUBSTR(gastado_en, 1, 7) AS mes, verificador, SUM(cantidad) AS creditos FROM creditos"
        " GROUP BY mes, verificador ORDER BY mes DESC, verificador")]
    total = con.execute("SELECT COALESCE(SUM(cantidad), 0) FROM creditos").fetchone()[0]
    return {"por_verificador": por_verificador, "por_lote": por_lote, "por_mes": por_mes, "total": total}


def cola_webs(con: sqlite3.Connection, lote_id: int) -> dict:
    """Empresas del lote que llegaron sin web (Google Maps): propuestas, por buscar y encontradas."""
    from radar.buscar_web import cola as cola_buscar

    lote = lote_por_id(con, lote_id)
    elementos = cola_buscar(con, lote_id)
    cuenta = {"propuestas": sum(bool(x.propuestas) and not x.resuelta for x in elementos),
              "instagram": sum(bool(x.instagram) for x in elementos),
              "sin_web": sum(not x.resuelta for x in elementos),
              "encontradas": sum(x.dominio is not None for x in elementos),
              "marca": sum(x.web_marca is not None and x.dominio is None for x in elementos)}
    return {"lote": dict(lote), "elementos": elementos, "cuenta": cuenta}


def _en_lote(con: sqlite3.Connection, lote_id: int, empresa_id: int) -> None:
    lote_por_id(con, lote_id)
    en_lote = con.execute("SELECT 1 FROM lote_empresas WHERE lote_id = ? AND empresa_id = ?",
                          (lote_id, empresa_id)).fetchone()
    if not en_lote:
        raise ErrorRadar("No existe esa empresa en el lote")


def guardar_web(con: sqlite3.Connection, lote_id: int, empresa_id: int, web: str, marca: bool = False) -> str:
    """La web que pega una persona (o la propuesta que confirma): la suya o, con `marca`, la de su marca
    (franquicia o cadena). Devuelve el dominio o la URL de la web de su marca."""
    from radar.buscar_web import asignar_marca, asignar_web

    _en_lote(con, lote_id, empresa_id)
    if not web.strip():
        raise ErrorRadar("Escribe la web de la empresa.")
    if marca:
        return asignar_marca(con, empresa_id, web.strip(), "manual")
    return asignar_web(con, empresa_id, web.strip(), "manual")


def decidir_instagram(con: sqlite3.Connection, lote_id: int, empresa_id: int, usuario: str, es_suya: bool) -> str:
    """Una persona confirma o descarta la cuenta de Instagram que propuso la búsqueda por el nombre."""
    from radar.instagram_busqueda import confirmar, descartar

    _en_lote(con, lote_id, empresa_id)
    return confirmar(con, empresa_id, usuario) if es_suya else descartar(con, empresa_id, usuario)
