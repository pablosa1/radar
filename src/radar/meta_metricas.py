"""Métricas de la Biblioteca de anuncios de Meta de una empresa, a partir de lo que guardó `anuncios_meta.py`.

Como con Instagram (instagram_metricas.py): todo sale de los anuncios guardados y de la búsqueda anotada en
`anuncios_meta_busquedas`, y la comparación es con las demás empresas del mismo lote (la mediana), no con cifras
de fuera. Las fechas se cuentan respecto al día en que se buscó la empresa.
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from radar.instagram_metricas import _num

MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
CAMPANA_CORTA = 14  # días: un anuncio que dura menos se probó y se quitó
MESES_GRAFICO = 12
# Cuando Meta inhabilita al anunciante, la tarjeta no enseña el anuncio sino este aviso suyo.
AVISO_INHABILITADO = "posteriormente inhabilitamos"


def inhabilitado(texto: str | None) -> bool:
    return AVISO_INHABILITADO in (texto or "")


@dataclass
class AnuncioMeta:
    biblioteca_id: str
    estado: str
    inicio: date | None
    fin: date | None
    alcance: int | None  # alcance en la UE si Meta da un número (no un rango)
    texto: str | None

    def dias(self, hoy: date) -> int | None:
        """Días que estuvo (o lleva) en circulación, contando el primero."""
        if self.inicio is None:
            return None
        return ((self.fin or hoy) - self.inicio).days + 1


@dataclass
class MetricasMeta:
    empresa_id: int
    buscada_en: date
    resultado: str  # con_anuncios | sin_anuncios
    activos: int = 0
    inactivos: int = 0
    primero: date | None = None  # inicio del anuncio más antiguo
    ultimo: date | None = None  # el día que se vio un anuncio por última vez (hoy si hay activos)
    dias_sin_anunciar: int | None = None  # desde que terminó el último anuncio (0 con activos)
    anuncios_90d: int = 0  # anuncios que empezaron en los últimos 90 días
    duracion_media: float | None = None  # días, de los anuncios ya terminados
    cortos: int = 0  # anuncios terminados que duraron menos de CAMPANA_CORTA días
    terminados: int = 0
    creatividades: int = 0  # textos distintos (sin el aviso de anunciante inhabilitado)
    inhabilitados: int = 0  # anuncios de una cuenta que Meta inhabilitó
    con_cifras: int = 0  # anuncios con alcance en la UE
    alcance_total: int | None = None  # suma del alcance en la UE (solo números exactos)
    alcance_medio: float | None = None  # por anuncio con cifras
    edad_principal: str | None = None  # el rango de edad con más alcance
    pct_mujeres: int | None = None  # del alcance con sexo conocido
    ubicacion_principal: str | None = None
    meses: list[tuple[str, int]] = field(default_factory=list)  # anuncios que empezaron cada mes, los 12 últimos
    lecturas: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.activos + self.inactivos


@dataclass
class MedianasMeta:
    anunciantes: int  # empresas del lote con algún anuncio
    alcance_medio: float | None
    anuncios: float | None


def _fecha(texto: str | None) -> date | None:
    try:
        return date.fromisoformat(texto[:10]) if texto else None
    except ValueError:
        return None


def _meses(fechas: list[date], hoy: date, n: int = MESES_GRAFICO) -> list[tuple[str, int]]:
    salida, anio, mes = [], hoy.year, hoy.month
    for _ in range(n):
        salida.append((f"{MESES[mes - 1]} {str(anio)[2:]}", sum(f.year == anio and f.month == mes for f in fechas)))
        anio, mes = (anio, mes - 1) if mes > 1 else (anio - 1, 12)
    return salida


def analizar(empresa_id: int, resultado: str, buscada_en: date, anuncios: list[AnuncioMeta],
             segmentos: list[tuple[str, str, str, int | None]] | None = None) -> MetricasMeta:
    """Métricas de una empresa. `segmentos`: (ubicación, rango de edad, sexo, alcance) de todos sus anuncios."""
    hoy = buscada_en
    m = MetricasMeta(empresa_id, buscada_en, resultado)
    if not anuncios:
        m.lecturas = lecturas(m)
        return m
    m.activos = sum(a.estado == "activo" for a in anuncios)
    m.inactivos = len(anuncios) - m.activos
    inicios = [a.inicio for a in anuncios if a.inicio]
    m.primero = min(inicios) if inicios else None
    finales = [a.fin for a in anuncios if a.estado == "inactivo" and a.fin]
    m.ultimo = hoy if m.activos else (max(finales) if finales else None)
    m.dias_sin_anunciar = 0 if m.activos else ((hoy - m.ultimo).days if m.ultimo else None)
    m.anuncios_90d = sum((hoy - i).days <= 90 for i in inicios)
    terminados = [d for a in anuncios if a.estado == "inactivo" and a.fin and (d := a.dias(hoy)) is not None]
    m.terminados = len(terminados)
    m.duracion_media = sum(terminados) / len(terminados) if terminados else None
    m.cortos = sum(d < CAMPANA_CORTA for d in terminados)
    m.inhabilitados = sum(inhabilitado(a.texto) for a in anuncios)
    m.creatividades = len({" ".join(a.texto.split()).lower() for a in anuncios
                           if a.texto and not inhabilitado(a.texto)})
    alcances = [a.alcance for a in anuncios if a.alcance is not None]
    m.con_cifras = len(alcances)
    m.alcance_total = sum(alcances) if alcances else None
    m.alcance_medio = sum(alcances) / len(alcances) if alcances else None
    por_edad: dict[str, int] = {}
    por_sexo: dict[str, int] = {}
    por_lugar: dict[str, int] = {}
    for ubicacion, edad, sexo, alcance in segmentos or []:
        if alcance is None:
            continue
        por_edad[edad] = por_edad.get(edad, 0) + alcance
        por_sexo[sexo] = por_sexo.get(sexo, 0) + alcance
        por_lugar[ubicacion] = por_lugar.get(ubicacion, 0) + alcance
    if por_edad:
        m.edad_principal = max(por_edad, key=por_edad.get)
    conocido = por_sexo.get("Mujer", 0) + por_sexo.get("Hombre", 0)
    if conocido:
        m.pct_mujeres = round(por_sexo.get("Mujer", 0) / conocido * 100)
    if por_lugar:
        m.ubicacion_principal = max(por_lugar, key=por_lugar.get)
    m.meses = _meses(inicios, hoy)
    m.lecturas = lecturas(m)
    return m


def lecturas(m: MetricasMeta, lote: MedianasMeta | None = None) -> list[str]:
    """Conclusiones en frases, solo con lo que dicen las cifras."""
    if m.resultado == "sin_anuncios":
        return [f"No tiene anuncios suyos en la Biblioteca de Meta (buscada el {m.buscada_en.isoformat()})."]
    salida = []
    if m.activos:
        salida.append(f"Anuncia ahora: {m.activos} anuncio{'s' if m.activos > 1 else ''} activo"
                      f"{'s' if m.activos > 1 else ''}.")
    elif m.dias_sin_anunciar is not None:
        salida.append(f"Anunció y lo dejó: su último anuncio terminó hace {m.dias_sin_anunciar} días.")
    if m.primero:
        salida.append(f"Anuncia desde {MESES[m.primero.month - 1]} {m.primero.year}: {m.total} anuncios en total,"
                      f" {m.anuncios_90d} en los últimos 90 días.")
    if m.terminados >= 3 and m.cortos * 2 > m.terminados:
        salida.append(f"Campañas cortas: {m.cortos} de {m.terminados} anuncios duraron menos de {CAMPANA_CORTA} días"
                      " (prueba y lo quita).")
    if m.inhabilitados:
        salida.append(f"Meta inhabilitó la cuenta que puso {m.inhabilitados} de sus anuncios por no cumplir sus normas"
                      " de publicidad.")
    if m.total - m.inhabilitados >= 3 and m.creatividades == 1:
        salida.append("Repite siempre el mismo texto en sus anuncios.")
    if m.alcance_medio is not None:
        texto = f"Alcance medio en la UE de {_num(m.alcance_medio, 0)} personas por anuncio"
        if lote and lote.alcance_medio:
            texto += f" (mediana del lote: {_num(lote.alcance_medio, 0)})"
        salida.append(texto + ".")
    if m.edad_principal:
        publico = f"Llega sobre todo a {m.edad_principal} años"
        if m.pct_mujeres is not None:
            publico += f", {m.pct_mujeres} % mujeres"
        salida.append(publico + ".")
    return salida


def _mediana(valores: list) -> float | None:
    valores = [v for v in valores if v is not None]
    return median(valores) if valores else None


def medianas(metricas: list[MetricasMeta]) -> MedianasMeta:
    con_anuncios = [m for m in metricas if m.total]
    return MedianasMeta(len(con_anuncios), _mediana([m.alcance_medio for m in con_anuncios]),
                        _mediana([m.total for m in con_anuncios]))


def _alcance(texto: str | None) -> int | None:
    from radar.anuncios_meta import valor_entero

    return valor_entero(texto)


def metricas_de_empresas(con: sqlite3.Connection, ids: list[int]) -> dict[int, MetricasMeta]:
    """Métricas de las empresas ya buscadas en la Biblioteca (las que dieron error no cuentan como buscadas)."""
    if not ids:
        return {}
    salida = {}
    for inicio in range(0, len(ids), 500):
        trozo = ids[inicio:inicio + 500]
        marcas = ",".join("?" * len(trozo))
        busquedas = {f["empresa_id"]: f for f in con.execute(
            f"SELECT * FROM anuncios_meta_busquedas WHERE resultado != 'error' AND empresa_id IN ({marcas})", trozo)}
        anuncios: dict[int, list[AnuncioMeta]] = {}
        por_anuncio: dict[int, int] = {}
        for f in con.execute(f"SELECT * FROM anuncios_meta WHERE empresa_id IN ({marcas}) ORDER BY id", trozo):
            anuncios.setdefault(f["empresa_id"], []).append(AnuncioMeta(
                f["biblioteca_id"], f["estado"], _fecha(f["inicio"]), _fecha(f["fin"]), _alcance(f["alcance_ue"]),
                f["texto"]))
            por_anuncio[f["id"]] = f["empresa_id"]
        segmentos: dict[int, list] = {}
        if por_anuncio:
            for f in con.execute("SELECT s.* FROM anuncios_meta_segmentos s JOIN anuncios_meta a ON a.id = s.anuncio_id"
                                 f" WHERE a.empresa_id IN ({marcas})", trozo):
                segmentos.setdefault(por_anuncio[f["anuncio_id"]], []).append(
                    (f["ubicacion"], f["rango_edad"], f["sexo"], f["alcance"]))
        for empresa_id, b in busquedas.items():
            salida[empresa_id] = analizar(empresa_id, b["resultado"], _fecha(b["buscada_en"]) or date.today(),
                                          anuncios.get(empresa_id, []), segmentos.get(empresa_id, []))
    return salida


def metricas_lote(con: sqlite3.Connection, lote_id: int) -> dict[int, MetricasMeta]:
    ids = [f[0] for f in con.execute("SELECT empresa_id FROM lote_empresas WHERE lote_id = ?", (lote_id,))]
    return metricas_de_empresas(con, ids)


def metricas_empresa(con: sqlite3.Connection, empresa_id: int) -> MetricasMeta | None:
    return metricas_de_empresas(con, [empresa_id]).get(empresa_id)
