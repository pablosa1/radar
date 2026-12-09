"""Señales de la Biblioteca de anuncios de Meta (src/radar/meta_metricas.py; docs/02_senales.md).

Como las de Instagram, no se guardan: se calculan al puntuar con los anuncios guardados y las medianas del lote,
así cambian solas cuando se buscan más empresas. Una empresa que aún no se ha buscado no tiene ninguna (queda
como desconocida). La señal de la web (RUNNING_META_ADS, el píxel) sigue aparte: dice que la web está preparada,
estas dicen lo que se ve en la Biblioteca.
"""

from dataclasses import dataclass

from radar.instagram_metricas import _num
from radar.meta_metricas import CAMPANA_CORTA, MedianasMeta, MetricasMeta
from radar.senales.catalogo import Observacion, desconocido, senal

FASE = "meta"
MIN_ANUNCIANTES = 10  # empresas del lote con anuncios para comparar con su mediana
ALCANCE_BAJO = 0.5  # por debajo de la mitad de la mediana del lote
LO_DEJO_DIAS = 30  # sin ningún anuncio activo desde hace al menos estos días
MIN_TERMINADOS = 3  # anuncios terminados para hablar de campañas cortas
BIBLIOTECA = "https://www.facebook.com/ads/library/"


@dataclass
class DatosMeta:
    metricas: MetricasMeta
    lote: MedianasMeta


def _buscada(m: MetricasMeta) -> str:
    return f"Biblioteca de anuncios de Meta, buscada el {m.buscada_en.isoformat()}"


@senal("META_ANUNCIA_AHORA", "Anuncia ahora en Meta",
       "Biblioteca de anuncios de Meta: al menos un anuncio suyo activo.", fase=FASE)
def anuncia_ahora(d: DatosMeta) -> Observacion:
    m = d.metricas
    if not m.total:
        return Observacion(False, f"ningún anuncio · {_buscada(m)}", BIBLIOTECA, "alta")
    texto = f"{m.activos} activos de {m.total} anuncios · {_buscada(m)}"
    return Observacion(m.activos > 0, texto, BIBLIOTECA, "alta")


@senal("META_LO_DEJO", "Anunció en Meta y lo dejó",
       f"Biblioteca de anuncios de Meta: tuvo anuncios, ninguno activo y el último terminó hace {LO_DEJO_DIAS} días"
       " o más.", fase=FASE)
def lo_dejo(d: DatosMeta) -> Observacion:
    m = d.metricas
    if not m.total:
        return Observacion(False, f"nunca ha anunciado · {_buscada(m)}", BIBLIOTECA, "alta")
    if m.activos:
        return Observacion(False, f"{m.activos} anuncios activos · {_buscada(m)}", BIBLIOTECA, "alta")
    if m.dias_sin_anunciar is None:
        return desconocido("sus anuncios no tienen fecha de fin")
    texto = (f"{m.dias_sin_anunciar} días sin anunciar; último anuncio hasta el {m.ultimo.isoformat()}, "
             f"{m.total} anuncios en total · {_buscada(m)}")
    return Observacion(m.dias_sin_anunciar >= LO_DEJO_DIAS, texto, BIBLIOTECA, "alta")


@senal("META_CAMPANAS_CORTAS", "Campañas cortas en Meta",
       f"Biblioteca de anuncios de Meta: más de la mitad de sus anuncios terminados duraron menos de {CAMPANA_CORTA}"
       f" días ({MIN_TERMINADOS} terminados o más): prueba y lo quita.", fase=FASE)
def campanas_cortas(d: DatosMeta) -> Observacion:
    m = d.metricas
    if m.terminados < MIN_TERMINADOS:
        return desconocido(f"{m.terminados} anuncios terminados (hacen falta {MIN_TERMINADOS})")
    texto = (f"{m.cortos} de {m.terminados} anuncios duraron menos de {CAMPANA_CORTA} días; duración media "
             f"{_num(m.duracion_media, 0)} días · {_buscada(m)}")
    return Observacion(m.cortos * 2 > m.terminados, texto, BIBLIOTECA, "alta")


@senal("META_ALCANCE_BAJO", "Sus anuncios llegan a poca gente",
       "Biblioteca de anuncios de Meta: alcance medio en la UE por anuncio por debajo de la mitad de la mediana del"
       " lote.", fase=FASE)
def alcance_bajo(d: DatosMeta) -> Observacion:
    m, lote = d.metricas, d.lote
    if lote.anunciantes < MIN_ANUNCIANTES:
        return desconocido(f"solo {lote.anunciantes} empresas con anuncios en el lote (hacen falta {MIN_ANUNCIANTES})")
    if m.alcance_medio is None or not lote.alcance_medio:
        return desconocido("sus anuncios no tienen cifras de alcance en la UE")
    texto = (f"{_num(m.alcance_medio, 0)} personas por anuncio frente a {_num(lote.alcance_medio, 0)} de mediana"
             f" en el lote · {_buscada(m)}")
    return Observacion(m.alcance_medio < ALCANCE_BAJO * lote.alcance_medio, texto, BIBLIOTECA, "alta")
