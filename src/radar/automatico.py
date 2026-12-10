"""Modo automático (decidido por el usuario el 2026-12-09): Radar trabaja solo mientras el panel está abierto.

- **Meta**: un hilo recorre el lote principal en la Biblioteca de anuncios de Meta, empresa a empresa (10 s),
  mientras queden empresas sin buscar. Si algo falla, espera y vuelve a empezar, cada vez un poco más tarde. Si
  Facebook pide iniciar sesión, para 6 horas y lo vuelve a intentar (no lo esquiva).
- **Instagram y Google Maps**: son extensiones del navegador. Cada minuto preguntan al panel si hay modo automático
  (`orden()`); si lo hay, arrancan solas con el lote principal y, tras una parada, se reanudan solas pasado un rato.
- **Barrido de Maps**: al activarlo se preparan las búsquedas del tipo de negocio en los municipios grandes de la
  zona del cliente (provincias de sus servicios, desde `min_poblacion` habitantes). Las búsquedas con error se
  repiten hasta 3 veces. Cuando ya no queda ninguna, el barrido ha terminado.
- **Lote principal** (decisión del usuario): cada `cada` negocios nuevos de Maps (o con los que haya, cuando el
  barrido termina) entran directamente en el lote principal y después se enriquece el lote, solo con los pasos
  gratis (web, perfil, señales, decisores, direcciones). Lo que ya estaba en Radar (misma web, teléfono o enlace
  de Maps) no entra otra vez. Meta e Instagram cogen las nuevas solos.

El estado de cada parte vive en memoria (se ve en la página «Automático»); la configuración, en la tabla
`automatico`, así que al volver a abrir el panel el modo automático sigue donde estaba.
"""

import asyncio
import csv
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cache
from importlib import resources

from radar import enriquecimiento, geo
from radar.config import cargar_ficha, contacto, ruta_bd
from radar.db import ahora, conectar
from radar.errores import ErrorRadar
from radar.zonas import codigo_provincia

log = logging.getLogger(__name__)

TICK = 60  # segundos entre dos vueltas del supervisor
META_EN_VACIO = 300  # sin nada que buscar en Meta: vuelve a mirar pasados estos segundos
META_POR_NAVEGADOR = 50  # empresas antes de reiniciar el navegador (memoria)
META_ERRORES_SEGUIDOS = 5  # errores seguidos de Meta: probablemente sin internet; se reinicia más tarde
ESPERAS = (60, 300, 900, 1800)  # reintentos tras un fallo: 1, 5, 15 y 30 minutos
PIDE_CUENTA_HORAS = 6
META_BLOQUEO_HORAS = 4  # Facebook no enseña anuncios ni al testigo (anuncios_meta.Bloqueo): se para estas horas
MAPS_REINTENTOS = 3
MAPS_REINTENTO_HORAS = 2
ENRIQUECER_REINTENTOS = 2  # si el enriquecimiento tras una tanda de Maps falla, se repite; después se da por hecho
MAX_AVISOS = 200


# --- Municipios grandes -------------------------------------------------------------------------------

@cache
def poblaciones() -> dict[str, int]:
    """Código INE → última población (src/radar/datos/poblacion_municipios.csv)."""
    archivo = resources.files("radar") / "datos" / "poblacion_municipios.csv"
    lineas = [l for l in archivo.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    return {f["ine"]: int(f["poblacion"]) for f in csv.DictReader(lineas, delimiter=";")}


def provincias_del_cliente(ficha: dict) -> list[str]:
    """Las provincias de trabajo del cliente: las de sus servicios con zona (Mafix: las de grabación)."""
    salida = []
    for servicio in ficha.get("servicios") or []:
        for p in servicio.get("provincias") or []:
            if p not in salida:
                salida.append(p)
    return salida


def municipios_grandes(provincias: list[str], min_poblacion: int) -> list[tuple[geo.Municipio, int]]:
    """Los municipios de esas provincias con al menos `min_poblacion` habitantes, de más a menos."""
    codigos = set()
    for p in provincias:
        codigo = codigo_provincia(p)
        if codigo is None:
            raise ErrorRadar(f"Provincia desconocida en la ficha: {p}")
        codigos.add(f"{codigo:02d}")
    poblacion = poblaciones()
    salida = [(m, poblacion[ine]) for ine, m in geo._tablas()[0].items()
              if ine[:2] in codigos and poblacion.get(ine, 0) >= min_poblacion]
    return sorted(salida, key=lambda x: -x[1])


def radio_de(poblacion: int) -> tuple[float, float]:
    """(radio, separación) en km de la rejilla de búsquedas: más puntos en las ciudades más grandes, porque Maps
    solo enseña unos 120 resultados por búsqueda."""
    if poblacion >= 400_000:
        return 8.0, 3.0  # 21 puntos
    if poblacion >= 150_000:
        return 6.0, 3.0  # 13 puntos
    if poblacion >= 50_000:
        return 3.0, 2.5  # 5 puntos
    return 1.0, 2.0  # solo el centro


# --- Configuración ------------------------------------------------------------------------------------

def config(con: sqlite3.Connection) -> dict:
    return dict(con.execute("SELECT * FROM automatico WHERE id = 1").fetchone())


SUFIJO_BARRIDO = "-barrido"  # lotes de barrido de antes del 2026-12-09: no valen como lote principal


def preparar_busquedas(con: sqlite3.Connection, ficha: dict, consulta: str, min_poblacion: int) -> tuple[int, int]:
    """Crea (sin repetir) las búsquedas del barrido. Devuelve (municipios, búsquedas nuevas)."""
    from radar.maps import crear_busquedas

    provincias = provincias_del_cliente(ficha)
    if not provincias:
        raise ErrorRadar("La ficha del cliente no tiene provincias en sus servicios: no sé por dónde buscar")
    lista = municipios_grandes(provincias, min_poblacion)
    nuevas = 0
    for m, poblacion in lista:
        radio, paso = radio_de(poblacion)
        n, _ya, _nombre = crear_busquedas(con, [consulta], m.nombre, m.provincia, radio, paso)
        nuevas += n
    return len(lista), nuevas


def activar(con: sqlite3.Connection, lote_id: int, consulta: str = "inmobiliaria", min_poblacion: int = 20_000,
            cada: int = 200) -> str:
    """Enciende el modo automático con ese lote principal y prepara el barrido de Maps. Devuelve el resumen."""
    lote = con.execute("SELECT * FROM lotes WHERE id = ?", (lote_id,)).fetchone()
    if lote is None:
        raise ErrorRadar("No existe ese lote")
    if lote["nombre"].endswith(SUFIJO_BARRIDO) or lote_id == config(con)["barrido_id"]:
        raise ErrorRadar("Ese es un lote de barrido de Maps: elige el lote principal")
    ficha = cargar_ficha(lote["cliente"])
    if ficha is None:
        raise ErrorRadar(f"No existe la ficha del cliente «{lote['cliente']}» en clientes/")
    if not contacto():
        raise ErrorRadar("Falta RADAR_CONTACTO en .env (el email o la URL que identifica a RadarBot): sin él no se"
                         " visita ninguna web")
    consulta = " ".join((consulta or "").split()).lower()
    if not consulta or len(consulta) > 60:
        raise ErrorRadar("Escribe el tipo de negocio que se busca en Maps (como mucho 60 letras)")
    if not 1_000 <= min_poblacion <= 1_000_000 or not 20 <= cada <= 2_000:
        raise ErrorRadar("La población mínima va de 1.000 a 1.000.000 y las tandas, de 20 a 2.000 negocios")
    municipios, nuevas = preparar_busquedas(con, ficha, consulta, min_poblacion)
    with con:
        con.execute("UPDATE automatico SET activo = 1, lote_id = ?, consulta = ?, min_poblacion = ?, cada = ?,"
                    " cambiado_en = ? WHERE id = 1", (lote_id, consulta, min_poblacion, cada, ahora()))
    motor().despertar()
    return (f"Modo automático encendido con el lote {lote['nombre']}: {municipios} municipios de"
            f" {min_poblacion:,} habitantes o más, {nuevas} búsquedas nuevas de «{consulta}» en Maps.").replace(",", ".")


def desactivar(con: sqlite3.Connection) -> None:
    with con:
        con.execute("UPDATE automatico SET activo = 0, cambiado_en = ? WHERE id = 1", (ahora(),))
    motor().despertar()


def orden(con: sqlite3.Connection) -> dict:
    """Lo que preguntan las extensiones cada minuto: si deben trabajar solas y con qué lote."""
    c = config(con)
    activo = bool(c["activo"]) and c["lote_id"] is not None
    return {"automatico": activo, "lote": c["lote_id"] if activo else None}


# --- Google Maps ----------------------------------------------------------------------------------------

def reintentar_maps(con: sqlite3.Connection, ahora_utc: datetime | None = None) -> int:
    """Vuelve a poner en cola las búsquedas con error de hace más de 2 horas (hasta 3 veces)."""
    limite = ((ahora_utc or datetime.now(timezone.utc)) - timedelta(hours=MAPS_REINTENTO_HORAS)).isoformat(
        timespec="seconds")
    with con:
        return con.execute("UPDATE maps_busquedas SET estado = 'pendiente', intentos = intentos + 1, detalle = NULL"
                           " WHERE estado = 'error' AND intentos < ? AND hecha_en <= ?",
                           (MAPS_REINTENTOS, limite)).rowcount


def estado_maps(con: sqlite3.Connection, consulta: str) -> dict:
    f = con.execute("SELECT COUNT(*) AS total, COALESCE(SUM(estado = 'hecha'), 0) AS hechas,"
                    " COALESCE(SUM(estado = 'pendiente'), 0) AS pendientes,"
                    " COALESCE(SUM(estado = 'error' AND intentos < ?), 0) AS por_reintentar,"
                    " COALESCE(SUM(estado = 'error' AND intentos >= ?), 0) AS fallidas"
                    " FROM maps_busquedas WHERE consulta = ?",
                    (MAPS_REINTENTOS, MAPS_REINTENTOS, consulta)).fetchone()
    d = dict(f)
    d["terminado"] = d["total"] > 0 and d["pendientes"] == 0 and d["por_reintentar"] == 0
    return d


# --- Motor (hilos) --------------------------------------------------------------------------------------

@dataclass
class Parte:
    estado: str = "parado"  # parado | trabajando | esperando | al_dia | terminado | error
    detalle: str = ""
    hora: str = ""
    hechas: int = 0

    def poner(self, estado: str, detalle: str = "") -> None:
        self.estado, self.detalle, self.hora = estado, detalle, time.strftime("%H:%M:%S")


@dataclass
class Motor:
    meta: Parte = field(default_factory=Parte)
    barrido: Parte = field(default_factory=Parte)
    avisos: list[dict] = field(default_factory=list)
    _despertar: threading.Event = field(default_factory=threading.Event)
    _cerrar: threading.Event = field(default_factory=threading.Event)
    _hilos: list[threading.Thread] = field(default_factory=list)
    _candado: threading.Lock = field(default_factory=threading.Lock)
    _enriquecer_intentos: int = 0
    _sin_enlazar: set[str] = field(default_factory=set)  # negocios importados que no se enlazaron: no se repiten
    # Meta: «sin anuncios» seguidos desde la última comprobación con el testigo (sobrevive al cambio de navegador)
    _meta_racha: list[int] = field(default_factory=list)

    def avisar(self, parte: str, texto: str) -> None:
        with self._candado:
            self.avisos.insert(0, {"parte": parte, "texto": texto, "hora": time.strftime("%d/%m %H:%M:%S")})
            del self.avisos[MAX_AVISOS:]
        log.info("automático · %s: %s", parte, texto)

    def pausar(self, parte: Parte, nombre: str, motivo: str, segundos: float) -> None:
        """Para una parte un rato: enseña a qué hora sigue, lo anota en «Qué ha pasado» y espera. Al seguir, lo
        avisa también (la página «Automático» lo enseña y, si se permite, lo notifica en el escritorio)."""
        hasta = (datetime.now() + timedelta(seconds=segundos)).strftime("%H:%M")
        parte.poner("esperando", f"{motivo}; sigue sola a las {hasta}")
        self.avisar(nombre, f"Parada: {motivo}. Sigue sola a las {hasta}; mientras, las demás partes siguen.")
        fin = time.monotonic() + segundos
        # La espera se cumple entera: que otra parte despierte al motor no la acorta (Facebook, 6 horas).
        while not self._cerrar.is_set() and (queda := fin - time.monotonic()) > 0:
            self.dormir(queda)
        if not self._cerrar.is_set():
            self.avisar(nombre, "Sigue: ha pasado la espera.")

    def despertar(self) -> None:
        self._despertar.set()

    def dormir(self, segundos: float) -> None:
        """Espera, pero se despierta antes si cambia la configuración o se cierra el panel."""
        self._despertar.wait(segundos)
        self._despertar.clear()

    def arrancar(self, abrir=None) -> None:
        if self._hilos:
            return
        self._abrir = abrir or (lambda: conectar(ruta_bd()))
        for nombre, objetivo in (("automatico-supervisor", self._supervisor), ("automatico-meta", self._hilo_meta)):
            hilo = threading.Thread(target=objetivo, name=nombre, daemon=True)
            hilo.start()
            self._hilos.append(hilo)

    def cerrar(self) -> None:
        self._cerrar.set()
        self.despertar()

    # --- Supervisor: barrido de Maps y fusiones ---

    def _supervisor(self) -> None:
        espera = 0
        while not self._cerrar.is_set():
            try:
                con = self._abrir()
                try:
                    self.vuelta(con)
                finally:
                    con.close()
                espera = 0
                self.dormir(TICK)
            except Exception as error:  # noqa: BLE001  (nunca se cae: espera y lo vuelve a intentar)
                log.exception("Error en el supervisor del modo automático")
                pausa = ESPERAS[min(espera, len(ESPERAS) - 1)]
                espera += 1
                self.pausar(self.barrido, "barrido", f"error ({error})", pausa)

    def vuelta(self, con: sqlite3.Connection) -> None:
        """Una vuelta del supervisor: reintentos de Maps, meter lo nuevo de Maps en el lote principal (cada `cada`
        negocios) y enriquecer el lote después de cada tanda."""
        from radar.fusion import fusionar
        from radar.maps import crear_lote, negocios_nuevos, podar, refinar

        c = config(con)
        if not c["activo"] or c["lote_id"] is None:
            self.barrido.poner("parado")
            return
        if (n := reintentar_maps(con)):
            self.avisar("maps", f"{n} búsquedas de Maps con error vuelven a la cola.")
        if (n := podar(con)):
            self.avisar("maps", f"Rejilla: {n} búsquedas pendientes fuera de la cola (donde Maps ya no traía nada nuevo).")
        if (n := refinar(con)):
            self.avisar("maps", f"Rejilla más fina: {n} búsquedas nuevas donde la lista de Maps no llegó al final.")
        lote_id = c["lote_id"]
        lote = con.execute("SELECT * FROM lotes WHERE id = ?", (lote_id,)).fetchone()
        if c["barrido_id"]:  # lote de barrido de antes (hasta el 2026-12-09): lo que quede pasa al principal
            nuevas, _ya = fusionar(con, c["barrido_id"], lote_id) if c["barrido_id"] != lote_id else (0, 0)
            with con:
                con.execute("UPDATE automatico SET barrido_id = NULL, por_enriquecer = por_enriquecer OR ?"
                            " WHERE id = 1", (nuevas > 0,))
            if nuevas:
                self.avisar("barrido", f"{nuevas} empresas que esperaban en el lote de barrido pasan a {lote['nombre']}.")
            return
        if c["por_enriquecer"]:
            self._enriquecer(con, lote_id, lote["nombre"])
            return
        maps = estado_maps(con, c["consulta"])
        pendientes = {f["Google Maps URL"] for f in negocios_nuevos(con, c["consulta"])}
        nuevos = len(pendientes - self._sin_enlazar)
        if nuevos >= c["cada"] or (maps["terminado"] and nuevos):
            if enriquecimiento.en_curso() is not None:
                self.barrido.poner("esperando", f"{nuevos} negocios nuevos; espera a que acabe otro enriquecimiento")
                return
            # Directamente al lote principal. Lo que ya está en Radar (misma web, teléfono o enlace de Maps) no es
            # «nuevo» y no entra; dos negocios con la misma web son una sola empresa.
            resumen, _ruta = crear_lote(con, lote["nombre"], lote["cliente"], consulta=c["consulta"])
            # Lo que sigue sin empresa tras importarlo (no debería pasar) no se vuelve a importar en cada vuelta.
            self._sin_enlazar |= {f["Google Maps URL"] for f in negocios_nuevos(con, c["consulta"])} & pendientes
            with con:
                con.execute("UPDATE automatico SET por_enriquecer = 1 WHERE id = 1")
            enriquecimiento._trabajos.pop(lote_id, None)  # el trabajo anterior era de otra tanda
            self._enriquecer_intentos = 0
            self.barrido.hechas += resumen.empresas_nuevas
            repetidas = resumen.empresas_reutilizadas + resumen.duplicadas_en_archivo + resumen.ya_en_lote
            self.avisar("barrido", f"{nuevos} negocios nuevos de Maps entran en {lote['nombre']}:"
                                   f" {resumen.empresas_nuevas} empresas nuevas"
                                   + (f", {repetidas} repetidas que no se duplican" if repetidas else "") + ".")
            self.despertar()
            return
        if maps["terminado"]:
            self.barrido.poner("terminado", f"barrido de Maps terminado: {maps['hechas']} búsquedas hechas"
                                            + (f", {maps['fallidas']} fallidas" if maps["fallidas"] else ""))
        else:
            self.barrido.poner("esperando", f"{nuevos} de {c['cada']} negocios nuevos para la siguiente tanda;"
                                            f" {maps['pendientes']} búsquedas de Maps pendientes")

    def _enriquecer(self, con: sqlite3.Connection, lote_id: int, nombre: str) -> None:
        """Enriquece el lote principal tras una tanda de Maps (solo pasos gratis y sin exportar; lo ya hecho se
        reutiliza: perfiles de menos de 90 días y páginas en caché). Si falla, se repite; después se da por hecho."""
        trabajo = enriquecimiento.trabajo_de(lote_id)
        if trabajo is not None and trabajo.estado == "en_curso":
            self.barrido.poner("trabajando", f"enriqueciendo {nombre} con las empresas nuevas de Maps")
            return
        if trabajo is None or (trabajo.estado == "error" and self._enriquecer_intentos < ENRIQUECER_REINTENTOS):
            if enriquecimiento.en_curso() is not None:
                self.barrido.poner("esperando", "hay otro enriquecimiento en marcha; espera su turno")
                return
            if trabajo is not None:
                self._enriquecer_intentos += 1
                self.avisar("barrido", f"El enriquecimiento falló ({trabajo.error or 'ver avisos'}): se repite.")
            enriquecimiento.empezar(lote_id, con_red=True, exportar=False)
            self.barrido.poner("trabajando", f"enriqueciendo {nombre} con las empresas nuevas de Maps")
            self.avisar("barrido", f"Empieza el enriquecimiento de {nombre} (las empresas nuevas de Maps; lo ya hecho"
                                   " se reutiliza).")
            return
        with con:
            con.execute("UPDATE automatico SET por_enriquecer = 0 WHERE id = 1")
        self._enriquecer_intentos = 0
        self.avisar("barrido", f"Enriquecimiento de {nombre} terminado"
                               + (" con errores (ver «Enriquecimiento de datos» del lote)." if trabajo.estado == "error"
                                  else "."))

    # --- Meta ---

    def _hilo_meta(self) -> None:
        from radar import meta_extension
        from radar.anuncios_meta import Bloqueo, PideCuenta

        fallos = 0
        while not self._cerrar.is_set():
            try:
                con = self._abrir()
                try:
                    c = config(con)
                    if not c["activo"] or c["lote_id"] is None:
                        self.meta.poner("parado")
                        con.close()
                        self.dormir(TICK)
                        continue
                    if meta_extension.activa():  # la extensión de Meta lo busca en el navegador: no van dos a la vez
                        self.meta.poner("trabajando", "lo busca la extensión de Meta en tu navegador")
                        con.close()
                        self.dormir(TICK)
                        continue
                    hechas = asyncio.run(self._meta_tanda(con, c["lote_id"]))
                finally:
                    con.close()
                fallos = 0
                if hechas == 0:
                    self.dormir(META_EN_VACIO)
            except PideCuenta as error:
                fallos = 0
                self.pausar(self.meta, "meta", f"Facebook pide iniciar sesión o verificar ({error}); no se esquiva",
                            PIDE_CUENTA_HORAS * 3600)
            except Bloqueo as error:
                fallos = 0
                self.pausar(self.meta, "meta", f"Facebook no enseña resultados: {error}", META_BLOQUEO_HORAS * 3600)
            except ImportError:
                self.pausar(self.meta, "meta", "falta Playwright en este equipo (README, «Webs con JavaScript»)", 3600)
            except Exception as error:  # noqa: BLE001  (se recupera solo: espera y vuelve a empezar)
                log.exception("Error en Meta (modo automático)")
                pausa = ESPERAS[min(fallos, len(ESPERAS) - 1)]
                fallos += 1
                texto = str(error).splitlines()[0][:200] if str(error) else type(error).__name__
                self.pausar(self.meta, "meta", f"error ({texto})", pausa)

    async def _meta_tanda(self, con: sqlite3.Connection, lote_id: int) -> int:
        """Busca en la Biblioteca hasta META_POR_NAVEGADOR empresas pendientes del lote. Devuelve cuántas."""
        from playwright.async_api import async_playwright

        from radar import meta_extension
        from radar.anuncios_meta import (TESTIGO_CADA, Bloqueo, PideCuenta, comprobar_testigo, pausa, pendientes,
                                         recoger_empresa)
        from radar.descarga.cliente import user_agent

        lista = pendientes(con, lote_id)
        if not lista:
            self.meta.poner("al_dia", "todas las empresas del lote principal están buscadas")
            return 0
        identificador = user_agent(contacto())
        hechas = seguidos = 0
        self.meta.poner("trabajando", f"{len(lista)} empresas por buscar")
        async with async_playwright() as p:
            navegador = await p.chromium.launch(headless=True)
            try:
                contexto = await navegador.new_context(user_agent=identificador, locale="es-ES")
                for i, (empresa_id, nombre, dominio) in enumerate(lista[:META_POR_NAVEGADOR]):
                    if self._cerrar.is_set() or not config(con)["activo"] or meta_extension.activa():
                        break
                    if i:
                        await asyncio.sleep(pausa())
                    self.meta.poner("trabajando", f"{nombre} · quedan {len(lista) - i}")
                    try:
                        n = await recoger_empresa(con, contexto, empresa_id, nombre, dominio, avisar=lambda _t: None)
                        self.meta.hechas += 1
                        hechas += 1
                        seguidos = 0
                        self.avisar("meta", f"{nombre}: " + (f"{n} anuncios suyos" if n else "sin anuncios suyos"))
                        self._meta_racha = self._meta_racha + [empresa_id] if n == 0 else []
                        if len(self._meta_racha) >= TESTIGO_CADA:
                            await asyncio.sleep(pausa())
                            self.meta.poner("trabajando", f"{len(self._meta_racha)} seguidas sin anuncios: compruebo"
                                                          " con una que sí anuncia")
                            racha, self._meta_racha = self._meta_racha, []
                            await comprobar_testigo(con, contexto, racha, avisar=lambda _t: None)
                    except (PideCuenta, Bloqueo):
                        raise
                    except Exception as error:  # una empresa que falla queda anotada y se reintenta más tarde
                        seguidos += 1
                        hechas += 1
                        texto = str(error).splitlines()[0][:150] if str(error) else type(error).__name__
                        self.avisar("meta", f"{nombre}: error ({texto}); se reintentará más tarde.")
                        if seguidos >= META_ERRORES_SEGUIDOS:
                            raise RuntimeError(f"{seguidos} errores seguidos en Meta (¿sin internet?)") from error
            finally:
                await navegador.close()
        return hechas


def esperando(con: sqlite3.Connection) -> list[dict]:
    """Los negocios nuevos de Maps que esperan a la siguiente tanda del lote principal (los mismos que cuenta el
    barrido), los más recientes primero: nombre, tipo, municipio, web, teléfono y enlace a su ficha."""
    from radar.maps import negocios_nuevos

    sin_enlazar = motor()._sin_enlazar
    return [f for f in reversed(negocios_nuevos(con, config(con)["consulta"]))
            if f["Google Maps URL"] not in sin_enlazar]


_motor: Motor | None = None
_candado_motor = threading.Lock()


def motor() -> Motor:
    global _motor
    with _candado_motor:
        if _motor is None:
            _motor = Motor()
        return _motor
