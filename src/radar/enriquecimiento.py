"""Enriquecimiento desde el panel: pasa las fases gratuitas del pipeline una a una sobre un lote y anota qué cambia en
cada empresa, para enseñarlo en pantalla (docs/04, "Panel local", Enriquecimiento).

Pasos, en el orden de `radar todo`: perfil de la web → señales → decisores y emails (y otra vez las señales, que
HIRING_ROLE lee la página de empleo) → direcciones → puntuación. Son las mismas funciones que los comandos.

Fuera, a propósito: la verificación de emails, el BORME de LibreBOR y Hunter. Gastan créditos y se lanzan desde la
línea de comandos, con su tope (`--max-creditos`) y su confirmación.

El trabajo corre en un hilo con su propia conexión a la base de datos. El panel solo lee su estado en memoria
(`Trabajo.estado_desde`): pasos, avisos y cambios. Uno a la vez, en todo el panel: las descargas van a su ritmo
(docs/05) y SQLite prefiere un solo escritor.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from radar.config import cargar_ficha, carpeta_datos, contacto, ruta_bd
from radar.db import ahora, conectar
from radar.errores import ErrorRadar

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Paso:
    id: str
    nombre: str
    descripcion: str
    red: bool  # True si descarga páginas de las webs de las empresas


PASOS: tuple[Paso, ...] = (
    Paso("perfil", "Perfil de la web",
         "Descarga la portada, robots.txt, el sitemap y el GTM de cada web. Las que tienen perfil reciente se"
         " reutilizan.", True),
    Paso("senales", "Señales",
         "Busca en lo descargado píxeles de anuncios, vídeo, redes, tienda, sector… Sin peticiones.", False),
    Paso("decisores", "Decisores y emails",
         "Lee hasta 6 páginas internas (equipo, contacto, aviso legal, empleo) para encontrar quién decide y"
         " deducir su email. Después vuelve a mirar las señales con esas páginas.", True),
    Paso("direcciones", "Direcciones",
         "Saca la dirección física de las páginas ya descargadas (schema.org, mapas, texto). Sin peticiones.",
         False),
    Paso("puntuar", "Puntuación",
         "Asigna grupo A, B, C o descartada según la ficha del cliente y lo guarda.", False),
)
PASOS_POR_ID = {p.id: p for p in PASOS}

# Columnas de la tabla de enriquecimiento: lo que se compara antes y después de cada paso.
CAMPOS: tuple[tuple[str, str], ...] = (
    ("web", "Web"), ("senales", "Señales"), ("persona", "Persona"), ("email", "Email"),
    ("direccion", "Dirección"), ("grupo", "Grupo"),
)
MAX_AVISOS = 2000  # los más antiguos se descartan: es para ver qué pasa, no un registro


# --- Instantánea de un lote ---------------------------------------------------------------------------

def instantanea(con: sqlite3.Connection, lote_id: int, ids: list[int] | None = None) -> dict[int, dict]:
    """Lo que la tabla enseña de cada empresa: id → {nombre, dominio, web, senales, persona, email, direccion, grupo}.

    El grupo es el guardado (tabla puntuaciones), no el calculado al vuelo: así se ve qué cambia al puntuar.
    """
    from radar.panel.datos import estado_email, mejor_email, texto_direccion
    from radar.puntuacion import cargar_empresas, presente

    guardados = {f["empresa_id"]: f["grupo"] for f in con.execute(
        "SELECT empresa_id, grupo FROM puntuaciones WHERE lote_id = ?", (lote_id,))}
    filas: dict[int, dict] = {}
    for e in cargar_empresas(con, lote_id, ids):
        f = e.fila
        m = mejor_email(e)
        persona = e.personas.get(m.persona_id) if m and m.persona_id else None
        if persona is None and e.personas:
            persona = min(e.personas.values(), key=lambda p: (p["prioridad_cargo"] or 99, p["id"]))
        if not f["dominio"]:
            web = "sin web"
        elif e.excluida:
            web = "excluida"
        else:
            web = f.get("estado_perfil") or "pendiente"
        filas[e.id] = {
            "id": e.id,
            "nombre": f.get("nombre") or f["dominio"] or "(sin nombre)",
            "dominio": f["dominio"] or "",
            "web": web,
            "senales": sorted({s.nombre for s in e.senales.values() if presente(s.valor)}, key=str.lower),
            "persona": (persona["nombre_completo"] + (f" · {persona['cargo']}" if persona["cargo"] else ""))
            if persona else "",
            "email": f"{m.email} ({estado_email(m).replace('_', ' ')})" if m else "",
            "direccion": texto_direccion(e.direccion),
            "grupo": guardados.get(e.id, ""),
        }
    return filas


def comparar(antes: dict[int, dict], despues: dict[int, dict], paso: str) -> list[dict]:
    """Cambios de cada campo entre dos instantáneas, en el orden de la tabla."""
    cambios = []
    for empresa_id, nueva in despues.items():
        vieja = antes.get(empresa_id, {})
        for campo, _titulo in CAMPOS:
            if vieja.get(campo, "" if campo != "senales" else []) != nueva[campo]:
                cambios.append({"paso": paso, "empresa": empresa_id, "campo": campo,
                                "antes": vieja.get(campo, [] if campo == "senales" else ""),
                                "despues": nueva[campo]})
    return cambios


# --- Trabajo ------------------------------------------------------------------------------------------

@dataclass
class EstadoPaso:
    id: str
    nombre: str
    descripcion: str
    red: bool
    estado: str = "pendiente"  # pendiente | en_curso | hecho | saltado | error
    resumen: str = ""
    cambios: int = 0
    empresas: int = 0  # empresas con algún cambio en este paso
    inicio: str | None = None
    fin: str | None = None


@dataclass
class Trabajo:
    lote_id: int
    pasos: list[EstadoPaso]
    limite: int | None = None
    estado: str = "en_curso"  # en_curso | terminado | parado | error
    error: str = ""
    inicio: str = field(default_factory=ahora)
    fin: str | None = None
    avisos: list[dict] = field(default_factory=list)
    descartados: int = 0  # avisos antiguos que ya no se guardan
    cambios: list[dict] = field(default_factory=list)
    filas: dict[int, dict] = field(default_factory=dict)
    parar: threading.Event = field(default_factory=threading.Event)
    candado: threading.Lock = field(default_factory=threading.Lock)

    # --- Lo que escribe el hilo ---
    def avisar(self, paso: str, texto: str) -> None:
        with self.candado:
            self.avisos.append({"paso": paso, "texto": texto, "hora": time.strftime("%H:%M:%S")})
            if len(self.avisos) > MAX_AVISOS:
                del self.avisos[:500]
                self.descartados += 500

    def anotar(self, cambios: list[dict], nuevas: dict[int, dict]) -> None:
        with self.candado:
            self.cambios.extend(cambios)
            self.filas.update(nuevas)

    # --- Lo que lee el panel ---
    def estado_desde(self, avisos: int = 0, cambios: int = 0) -> dict:
        """Estado para el navegador: pasos, y los avisos y cambios nuevos desde esas posiciones."""
        with self.candado:
            desde = max(avisos - self.descartados, 0)
            nuevos = self.cambios[cambios:]
            return {
                "estado": self.estado, "error": self.error, "inicio": self.inicio, "fin": self.fin,
                "limite": self.limite,
                "pasos": [asdict(p) for p in self.pasos],
                "avisos": self.avisos[desde:], "n_avisos": self.descartados + len(self.avisos),
                "cambios": nuevos, "n_cambios": len(self.cambios),
            }


_trabajos: dict[int, Trabajo] = {}  # lote → último trabajo (en curso o terminado)
_candado = threading.Lock()


def trabajo_de(lote_id: int) -> Trabajo | None:
    return _trabajos.get(lote_id)


def en_curso() -> Trabajo | None:
    return next((t for t in _trabajos.values() if t.estado == "en_curso"), None)


def pasos_posibles(con_red: bool) -> list[Paso]:
    return [p for p in PASOS if con_red or not p.red]


def empezar(lote_id: int, *, con_red: bool = True, limite: int | None = None,
            ejecutar_en_hilo: bool = True) -> Trabajo:
    """Crea el trabajo y lo lanza en un hilo. ErrorRadar si ya hay otro en marcha o falta RADAR_CONTACTO."""
    if con_red and not contacto():
        raise ErrorRadar("Falta RADAR_CONTACTO en .env (el email o la URL que identifica a RadarBot): sin él no se"
                         " descarga nada. Puedes hacer solo los pasos sin internet.")
    with _candado:
        otro = en_curso()
        if otro is not None:
            raise ErrorRadar("Ya hay un enriquecimiento en marcha"
                             + (" en este lote." if otro.lote_id == lote_id else f" (lote {otro.lote_id}).")
                             + " Espera a que termine o páralo.")
        trabajo = Trabajo(lote_id, [EstadoPaso(p.id, p.nombre, p.descripcion, p.red)
                                    for p in pasos_posibles(con_red)], limite=limite)
        _trabajos[lote_id] = trabajo
    if ejecutar_en_hilo:
        threading.Thread(target=ejecutar, args=(trabajo,), name=f"enriquecer-{lote_id}", daemon=True).start()
    else:
        ejecutar(trabajo)
    return trabajo


# --- Ejecución ----------------------------------------------------------------------------------------

def _dominio_a_id(filas: dict[int, dict]) -> dict[str, int]:
    return {f["dominio"]: i for i, f in filas.items() if f["dominio"]}


def ejecutar(trabajo: Trabajo, abrir: Callable[[], sqlite3.Connection] | None = None) -> None:
    """Pasa los pasos del trabajo uno a uno. Nunca lanza: los errores quedan en el trabajo."""
    con = None
    try:
        con = (abrir or (lambda: conectar(ruta_bd())))()
        trabajo.anotar([], instantanea(con, trabajo.lote_id))
        for paso in trabajo.pasos:
            if trabajo.parar.is_set():
                paso.estado, paso.resumen = "saltado", "parado antes de empezar"
                continue
            _ejecutar_paso(con, trabajo, paso)
            if paso.estado == "error":
                break
        for paso in trabajo.pasos:
            if paso.estado == "pendiente":
                paso.estado, paso.resumen = "saltado", "no se llegó por el error anterior"
        if any(p.estado == "error" for p in trabajo.pasos):
            trabajo.estado = "error"
        elif trabajo.parar.is_set():
            trabajo.estado = "parado"
        else:
            trabajo.estado = "terminado"
    except Exception as error:  # noqa: BLE001  (el hilo no tiene a quién avisar más que al trabajo)
        log.exception("Error en el enriquecimiento del lote %s", trabajo.lote_id)
        trabajo.estado, trabajo.error = "error", f"Error interno de Radar: {error}"
    finally:
        trabajo.fin = ahora()
        if con is not None:
            con.close()


def _ejecutar_paso(con: sqlite3.Connection, trabajo: Trabajo, paso: EstadoPaso) -> None:
    with trabajo.candado:
        paso.estado, paso.inicio = "en_curso", ahora()
    trabajo.avisar(paso.id, f"Empieza: {paso.nombre}")
    ids = _dominio_a_id(trabajo.filas)

    def avisar(dominio: str, mensaje) -> None:
        """Aviso de una empresa: se enseña y, si ya ha cambiado algo suyo, se anota en el momento."""
        if hasattr(mensaje, "estado"):  # perfil avisa con su resultado
            texto = mensaje.estado + (f" ({mensaje.detalle})" if getattr(mensaje, "detalle", None) else "")
        else:
            texto = str(mensaje)
        trabajo.avisar(paso.id, f"{dominio}: {texto}")
        empresa_id = ids.get(dominio)
        if empresa_id is None:
            return
        try:
            nueva = instantanea(con, trabajo.lote_id, [empresa_id])
            trabajo.anotar(comparar({empresa_id: trabajo.filas[empresa_id]}, nueva, paso.id), nueva)
        except Exception:  # noqa: BLE001  (enseñar el cambio no puede parar la fase)
            log.exception("No se pudo leer el cambio de %s", dominio)

    try:
        resumen, estado = FASES[paso.id](con, trabajo.lote_id, trabajo.limite, avisar), "hecho"
    except ErrorRadar as error:
        resumen, estado = str(error), "error"
        trabajo.error = f"{paso.nombre}: {error}"
    except Exception as error:  # noqa: BLE001
        log.exception("Error en el paso %s", paso.id)
        resumen, estado = f"error interno de Radar: {error}", "error"
        trabajo.error = f"{paso.nombre}: error interno de Radar ({error})"
    # Lo que no se anotó empresa a empresa (las fases sin avisos) sale al comparar con lo de antes del paso.
    nuevas = instantanea(con, trabajo.lote_id)
    trabajo.anotar(comparar(trabajo.filas, nuevas, paso.id), nuevas)
    with trabajo.candado:  # el panel lee el paso entero, nunca a medias
        con_cambios = [c for c in trabajo.cambios if c["paso"] == paso.id]
        paso.cambios = len(con_cambios)
        paso.empresas = len({c["empresa"] for c in con_cambios})
        paso.resumen, paso.estado, paso.fin = resumen, estado, ahora()


# --- Fases: las mismas funciones que los comandos ----------------------------------------------------

Avisar = Callable[[str, object], None]


def _cache():
    from radar.descarga.cache import Cache

    return Cache(carpeta_datos())


def _cliente_descarga():
    from radar.descarga.cliente import ClienteDescarga

    return ClienteDescarga(contacto())


def _fase_perfil(con: sqlite3.Connection, lote_id: int, limite: int | None, avisar: Avisar) -> str:
    from radar.perfil import ejecutar_perfil, empresas_pendientes

    pendientes = empresas_pendientes(con, lote_id, limite=limite)
    if not pendientes.empresas:
        return f"nada que descargar ({pendientes.recientes} con perfil reciente, {pendientes.excluidas} excluidas)"
    r = ejecutar_perfil(con, lote_id, pendientes.empresas, _cliente_descarga(), _cache(), avisar=avisar)
    partes = ", ".join(f"{estado} {n}" for estado, n in sorted(r.por_estado.items()))
    return (f"{r.procesadas} webs ({partes}) · {r.peticiones} peticiones"
            + (f" · {pendientes.recientes} reutilizadas" if pendientes.recientes else ""))


def _fase_senales(con: sqlite3.Connection, lote_id: int, limite: int | None, avisar: Avisar) -> str:
    from radar.senales.ejecucion import ejecutar_senales

    r = ejecutar_senales(con, lote_id, _cache(), limite=limite)
    return (f"{r.procesadas} empresas · {r.nuevas} observaciones nuevas o cambiadas"
            + (f" · {r.sin_perfil} sin perfil" if r.sin_perfil else ""))


def _fase_decisores(con: sqlite3.Connection, lote_id: int, limite: int | None, avisar: Avisar) -> str:
    from radar.decisores import ejecutar_decisores
    from radar.senales.ejecucion import ejecutar_senales

    cache = _cache()
    r = ejecutar_decisores(con, lote_id, _cliente_descarga(), cache, limite=limite, avisar=avisar)
    ejecutar_senales(con, lote_id, cache, limite=limite)  # HIRING_ROLE lee la página de empleo
    return (f"{r.personas} personas en {r.con_persona} empresas · {r.emails_publicados + r.deducidos} emails de"
            f" persona ({r.deducidos} deducidos) · {r.peticiones} peticiones")


def _fase_direcciones(con: sqlite3.Connection, lote_id: int, limite: int | None, avisar: Avisar) -> str:
    from radar.direcciones import ejecutar_direcciones

    r = ejecutar_direcciones(con, lote_id, _cache(), limite=limite, avisar=avisar)
    return f"{r.con_direccion} con dirección ({r.con_calle} con calle, {r.exactas} con coordenadas)"


def _fase_puntuar(con: sqlite3.Connection, lote_id: int, limite: int | None, avisar: Avisar) -> str:
    from radar.puntuacion import puntuar

    cliente = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = cargar_ficha(cliente)
    if ficha is None:
        raise ErrorRadar(f"el cliente {cliente} no tiene ficha en clientes/: no se puede puntuar")
    grupos: dict[str, int] = {}
    for r in puntuar(con, lote_id, ficha, cliente):
        grupos[r.grupo] = grupos.get(r.grupo, 0) + 1
    return " · ".join(f"{g} {grupos[g]}" for g in ("A", "B", "C", "descartada") if grupos.get(g)) or "sin empresas"


FASES: dict[str, Callable[[sqlite3.Connection, int, int | None, Avisar], str]] = {
    "perfil": _fase_perfil, "senales": _fase_senales, "decisores": _fase_decisores,
    "direcciones": _fase_direcciones, "puntuar": _fase_puntuar,
}
