"""Llenar el índice propio del BORME desde el panel: lo mismo que `radar indexar-borme`, en un hilo, con sus avisos
y un botón para pararlo. Gratis (datos abiertos del BOE), con el identificador y el ritmo de RadarBot (docs/05).
Lo indexado se guarda día a día: si se para o se cierra el panel, la siguiente vez sigue donde lo dejó."""

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import date

from radar.config import contacto, ruta_bd
from radar.db import ahora, conectar
from radar.errores import ErrorRadar

log = logging.getLogger(__name__)
MAX_AVISOS = 300
MAX_POR_SEGUNDO = 4.0  # como en la línea de comandos: 4 peticiones por segundo como mucho


@dataclass
class TareaIndice:
    provincias: list[str]
    desde: date
    hasta: date
    por_segundo: float
    dias: int  # días laborables por revisar al empezar
    peticiones: int  # estimación
    estado: str = "en_curso"  # en_curso | terminado | parado | error
    resumen: str = ""
    inicio: str = field(default_factory=ahora)
    fin: str | None = None
    avisos: list[str] = field(default_factory=list)
    parar: threading.Event = field(default_factory=threading.Event)

    def avisar(self, texto: str) -> None:
        self.avisos.append(f"{time.strftime('%H:%M:%S')} {texto}")
        del self.avisos[:-MAX_AVISOS]

    def duracion(self) -> str:
        segundos = self.peticiones / self.por_segundo
        if segundos >= 3600:
            return f"unas {segundos / 3600:.1f} horas"
        return f"unos {max(1, round(segundos / 60))} minutos"


_actual: TareaIndice | None = None
_candado = threading.Lock()


def actual() -> TareaIndice | None:
    return _actual


def provincias_de(con, texto: str, lote_id: int | None) -> list[str]:
    """Las provincias escritas (Murcia, Alicante) o, si no hay, las de las empresas del lote."""
    from radar.zonas import mismas_provincias

    nombres = [p.strip() for p in texto.replace(";", ",").replace("\n", ",").split(",") if p.strip()]
    if nombres:
        try:
            return sorted(mismas_provincias(nombres))
        except ValueError as error:
            raise ErrorRadar(f"{error}. Escríbela como en la ficha: Murcia, Alicante, Valencia...") from None
    if lote_id is None:
        raise ErrorRadar("Escribe las provincias o elige un lote")
    from radar.puntuacion import cargar_empresas, provincia_empresa

    elegidas = sorted({p for e in cargar_empresas(con, lote_id) if (p := provincia_empresa(e))})
    if not elegidas:
        raise ErrorRadar("Las empresas del lote no tienen provincia conocida: escribe las provincias")
    return elegidas


def empezar(con, provincias: list[str], desde: date, hasta: date | None, por_segundo: float,
            ejecutar_en_hilo: bool = True) -> TareaIndice:
    """Prepara el plan y lo lanza en un hilo. ErrorRadar si ya hay uno en marcha, si falta RADAR_CONTACTO o si no hay
    nada que indexar."""
    global _actual
    from radar.fuentes.boe import PRIMER_DIA, planear_indice

    if not contacto():
        raise ErrorRadar("Falta RADAR_CONTACTO en .env (el email o la URL que identifica a RadarBot): sin él no se"
                         " descarga nada.")
    if not (0.1 <= por_segundo <= MAX_POR_SEGUNDO):
        raise ErrorRadar(f"Las peticiones por segundo van de 0,1 a {MAX_POR_SEGUNDO:g}")
    hoy = date.today()
    inicio, fin = max(desde, PRIMER_DIA), min(hasta or hoy, hoy)
    if inicio > fin:
        raise ErrorRadar(f"La fecha de inicio ({inicio}) es posterior a la de fin ({fin})")
    plan = planear_indice(con, provincias, inicio, fin)
    if not plan.pendientes:
        raise ErrorRadar("Nada que indexar: esos días ya están revisados en esas provincias")
    with _candado:
        if _actual is not None and _actual.estado == "en_curso":
            raise ErrorRadar("Ya se está indexando el BORME: espera a que termine o páralo")
        tarea = TareaIndice(provincias, inicio, fin, por_segundo, len(plan.pendientes), plan.peticiones())
        _actual = tarea
    tarea.avisar(f"Empieza: {', '.join(provincias)} · del {inicio} al {fin} · {tarea.dias} días laborables por revisar"
                 f" ({tarea.duracion()} a {por_segundo:g} por segundo).")
    if ejecutar_en_hilo:
        threading.Thread(target=_ejecutar, args=(tarea, plan, hoy), name="indexar-borme", daemon=True).start()
    else:
        _ejecutar(tarea, plan, hoy)
    return tarea


def _ejecutar(tarea: TareaIndice, plan, hoy: date) -> None:
    """Nunca lanza: los errores quedan en la tarea."""
    from radar.descarga.cliente import ClienteDescarga
    from radar.fuentes.boe import MAX_BYTES, indexar

    con = None
    try:
        con = conectar(ruta_bd())
        cliente = ClienteDescarga(contacto(), max_bytes=MAX_BYTES, intervalo_minimo=1 / tarea.por_segundo)

        async def correr():
            async with cliente:
                return await indexar(con, plan, cliente, hoy=hoy, avisar=tarea.avisar, parar=tarea.parar.is_set)

        r = asyncio.run(correr())
        tarea.resumen = (f"{r.dias} días ({r.sin_boletin} sin boletín) · {r.documentos} documentos · {r.anuncios}"
                         f" anuncios · {cliente.peticiones} peticiones al BOE"
                         + (f" · {r.errores} días con error (se reintentan la próxima vez)" if r.errores else "")
                         + (f" · {r.bloqueados} documentos que robots.txt no deja leer" if r.bloqueados else ""))
        if r.parada:
            tarea.resumen += f". Parada: {r.parada}. Quedan {r.sin_hacer} días."
        tarea.estado = "parado" if tarea.parar.is_set() else ("error" if r.parada else "terminado")
    except Exception as error:  # noqa: BLE001  (el hilo no tiene a quién avisar más que a la tarea)
        log.exception("Error al indexar el BORME")
        tarea.estado, tarea.resumen = "error", f"Error interno de Radar: {error}"
    finally:
        tarea.fin = ahora()
        tarea.avisar(f"Fin ({tarea.estado}): {tarea.resumen}")
        if con is not None:
            con.close()
