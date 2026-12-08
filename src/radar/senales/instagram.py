"""Señales de las métricas de Instagram que leyó la extensión (src/radar/instagram_metricas.py).

No se guardan: se calculan al puntuar con la última lectura de la cuenta y las medianas del lote, así cambian
solas cuando la extensión lee más cuentas. Solo cuentan las cuentas de la empresa (enlazadas en su web o
confirmadas), no las propuestas por la búsqueda por el nombre sin confirmar. Las de "parada", "poca actividad" y
"sin reels" ya las da el estudio de redes (REDES_ABANDONADAS, POCA_ACTIVIDAD_REDES y SIN_REELS).
"""

from dataclasses import dataclass

from radar.instagram_metricas import MedianasLote, MetricasInstagram, _num
from radar.senales.catalogo import Observacion, desconocido, senal

FASE = "instagram"
MIN_CUENTAS = 10  # cuentas leídas en el lote para comparar con su mediana
INTERACCION_BAJA = 0.5  # por debajo de la mitad de la mediana del lote
HUECO_RACHAS = 21  # días seguidos sin publicar dentro de los últimos 90


@dataclass
class DatosInstagram:
    metricas: MetricasInstagram
    lote: MedianasLote


def _comparable(d: DatosInstagram) -> Observacion | None:
    if d.metricas.privada:
        return desconocido("cuenta privada: solo se ven seguidores y publicaciones")
    if d.lote.cuentas < MIN_CUENTAS:
        return desconocido(f"solo {d.lote.cuentas} cuentas leídas en el lote (hacen falta {MIN_CUENTAS})")
    return None


def _cuenta(d: DatosInstagram) -> str:
    return f"@{d.metricas.usuario} (leída el {d.metricas.leida_en.isoformat()})"


@senal("IG_INTERACCION_BAJA", "Interacción baja en Instagram",
       "Extensión de Instagram: \"me gusta\" + comentarios por seguidor por debajo de la mitad de la mediana del lote.",
       fase=FASE)
def interaccion_baja(d: DatosInstagram) -> Observacion:
    if obs := _comparable(d):
        return obs
    m, lote = d.metricas, d.lote
    if m.tasa_interaccion is None or not lote.tasa_interaccion:
        return desconocido("oculta los \"me gusta\" o no tiene publicaciones")
    texto = (f"{_num(m.tasa_interaccion, 2)} % frente a {_num(lote.tasa_interaccion, 2)} % de mediana en el lote"
             f" · {_cuenta(d)}")
    return Observacion(m.tasa_interaccion < INTERACCION_BAJA * lote.tasa_interaccion, texto, m.url, "alta")


@senal("IG_PUBLICA_MENOS", "Publica menos que antes en Instagram",
       "Extensión de Instagram: en los últimos 45 días, la mitad o menos de publicaciones que en los 45 anteriores.",
       fase=FASE)
def publica_menos(d: DatosInstagram) -> Observacion:
    m = d.metricas
    if m.privada:
        return desconocido("cuenta privada")
    recientes, anteriores = m.tendencia
    texto = f"{recientes} publicaciones en los últimos 45 días frente a {anteriores} en los 45 anteriores · {_cuenta(d)}"
    return Observacion(anteriores >= 3 and recientes <= anteriores / 2, texto, m.url, "alta")


@senal("IG_A_RACHAS", "Publica a rachas en Instagram",
       f"Extensión de Instagram: {HUECO_RACHAS} días seguidos o más sin publicar dentro de los últimos 90.", fase=FASE)
def a_rachas(d: DatosInstagram) -> Observacion:
    m = d.metricas
    if m.privada:
        return desconocido("cuenta privada")
    if not m.publicaciones_90d:
        return Observacion(False, f"no publicó en los últimos 90 días (eso es REDES_ABANDONADAS) · {_cuenta(d)}",
                           m.url, "alta")
    hueco = m.hueco_maximo_90d or 0
    return Observacion(hueco >= HUECO_RACHAS, f"{hueco} días seguidos sin publicar en los últimos 90 · {_cuenta(d)}",
                       m.url, "alta")


@senal("IG_AUDIENCIA", "Más seguidores que la mediana del lote",
       "Extensión de Instagram: tiene una audiencia por encima de la mediana de las cuentas del lote.", fase=FASE)
def audiencia(d: DatosInstagram) -> Observacion:
    if d.lote.cuentas < MIN_CUENTAS:
        return desconocido(f"solo {d.lote.cuentas} cuentas leídas en el lote (hacen falta {MIN_CUENTAS})")
    m, lote = d.metricas, d.lote
    if m.seguidores is None or not lote.seguidores:
        return desconocido("no se leyeron sus seguidores")
    texto = f"{_num(m.seguidores, 0)} seguidores frente a {_num(lote.seguidores, 0)} de mediana · {_cuenta(d)}"
    return Observacion(m.seguidores > lote.seguidores, texto, m.url, "alta")
