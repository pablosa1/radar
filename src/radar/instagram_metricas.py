"""Métricas de Instagram de una empresa, a partir de lo que leyó la extensión de Instagram (extension-instagram/).

Todo se calcula con los datos de la última lectura de la cuenta (instagram_lecturas.datos_json): las cifras de la
cuenta y sus últimas publicaciones. Las fechas relativas ("hace 40 días") son respecto al día de la lectura.
La comparación es con las demás cuentas del mismo lote consultadas con la API (la mediana), no con cifras de
fuera: Radar no se inventa referencias del sector.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
NOMBRES_TIPO = {"reel": "Reels", "video": "Vídeos", "carrusel": "Carruseles", "imagen": "Imágenes"}
ULTIMAS = 12  # publicaciones con las que se mide la interacción media
MIN_POR_FORMATO = 2  # publicaciones de un formato para comparar su interacción


@dataclass
class Publicacion:
    fecha: date
    tipo: str
    likes: int | None
    comentarios: int | None
    vistas: int | None
    enlace: str | None
    hashtags: int = 0

    @property
    def interaccion(self) -> int | None:
        """"Me gusta" + comentarios; None si el dueño oculta los "me gusta"."""
        return None if self.likes is None else self.likes + (self.comentarios or 0)


@dataclass
class Formato:
    tipo: str
    nombre: str
    publicaciones: int
    interaccion_media: float | None


@dataclass
class MetricasInstagram:
    usuario: str
    url: str
    leida_en: date
    seguidores: int | None
    publicaciones_total: int | None
    biografia: str | None
    web: str | None
    analizadas: int
    desde: date | None
    ultima: date | None
    dias_sin_publicar: int | None
    publicaciones_30d: int
    publicaciones_90d: int
    por_semana_90d: float
    reels_90d: int
    pct_reels_90d: int | None
    hueco_maximo_90d: int | None  # días seguidos sin publicar dentro de los últimos 90
    tendencia: tuple[int, int]  # (publicaciones en los últimos 45 días, en los 45 anteriores)
    likes_ocultos: bool
    privada: bool  # cuenta privada: solo se ven seguidores y publicaciones
    parcial: bool  # solo las primeras publicaciones que carga el perfil: "o más" en 30 y 90 días
    interaccion_media: float | None  # "me gusta" + comentarios por publicación, en las últimas 12
    tasa_interaccion: float | None  # la anterior sobre los seguidores, en %
    comentarios_medios: float | None
    vistas_medias_reels: float | None
    hashtags_medios: float | None
    formatos: list[Formato] = field(default_factory=list)
    meses: list[tuple[str, int]] = field(default_factory=list)  # publicaciones por mes, los 6 últimos
    destacadas: list[Publicacion] = field(default_factory=list)  # las 3 con más interacción
    lecturas: list[str] = field(default_factory=list)


def _media(valores: list[float]) -> float | None:
    return sum(valores) / len(valores) if valores else None


def _publicaciones(datos: dict) -> list[Publicacion]:
    salida = []
    for m in datos.get("medios") or []:
        try:
            dia = date.fromisoformat(str(m["fecha"])[:10])
        except (KeyError, ValueError):
            continue
        salida.append(Publicacion(dia, m.get("tipo") or "imagen", m.get("likes"), m.get("comentarios"),
                                  m.get("vistas"), m.get("enlace"), int(m.get("hashtags") or 0)))
    return sorted(salida, key=lambda p: p.fecha, reverse=True)


def _hueco_maximo(fechas: list[date], hoy: date, dias: int = 90) -> int | None:
    """Los días seguidos más largos sin publicar en la ventana [hoy - dias, hoy]."""
    inicio = hoy - timedelta(days=dias)
    dentro = sorted(f for f in fechas if inicio <= f <= hoy)
    if not dentro:
        return None
    puntos = [inicio, *dentro, hoy]
    return max((b - a).days for a, b in zip(puntos, puntos[1:]))


def _meses(fechas: list[date], hoy: date, n: int = 6) -> list[tuple[str, int]]:
    salida = []
    anio, mes = hoy.year, hoy.month
    for _ in range(n):
        salida.append((f"{MESES[mes - 1]} {str(anio)[2:]}", sum(f.year == anio and f.month == mes for f in fechas)))
        anio, mes = (anio, mes - 1) if mes > 1 else (anio - 1, 12)
    return list(reversed(salida))


def _num(valor: float, decimales: int = 1) -> str:
    texto = f"{valor:,.{decimales}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return texto[:-(decimales + 1)] if decimales and texto.endswith("," + "0" * decimales) else texto


def analizar(datos: dict, leida_en: date) -> MetricasInstagram:
    hoy = leida_en
    pubs = _publicaciones(datos)
    fechas = [p.fecha for p in pubs]
    en = lambda dias: [p for p in pubs if (hoy - p.fecha).days <= dias]  # noqa: E731
    p90 = en(90)
    reels90 = sum(p.tipo in ("reel", "video") for p in p90)
    recientes = pubs[:ULTIMAS]
    con_likes = [p for p in recientes if p.interaccion is not None]
    seguidores = datos.get("seguidores")
    interaccion = _media([p.interaccion for p in con_likes])
    tasa = interaccion / seguidores * 100 if interaccion is not None and seguidores else None
    formatos = []
    for tipo, nombre in NOMBRES_TIPO.items():
        del_tipo = [p for p in pubs if p.tipo == tipo]
        if del_tipo:
            medibles = [p.interaccion for p in del_tipo if p.interaccion is not None]
            formatos.append(Formato(tipo, nombre, len(del_tipo),
                                    _media(medibles) if len(medibles) >= MIN_POR_FORMATO else None))
    ultima = fechas[0] if fechas else None
    m = MetricasInstagram(
        usuario=str(datos.get("usuario") or ""), url=f"https://www.instagram.com/{datos.get('usuario') or ''}/",
        leida_en=hoy, seguidores=seguidores, publicaciones_total=datos.get("publicaciones"),
        biografia=datos.get("biografia"), web=datos.get("web"), analizadas=len(pubs),
        desde=fechas[-1] if fechas else None, ultima=ultima,
        dias_sin_publicar=(hoy - ultima).days if ultima else None,
        publicaciones_30d=len(en(30)), publicaciones_90d=len(p90), por_semana_90d=len(p90) / (90 / 7),
        reels_90d=reels90, pct_reels_90d=round(reels90 / len(p90) * 100) if p90 else None,
        hueco_maximo_90d=_hueco_maximo(fechas, hoy),
        tendencia=(len(en(45)), len([p for p in p90 if (hoy - p.fecha).days > 45])),
        likes_ocultos=bool(recientes) and not con_likes, privada=datos.get("privada") is True,
        parcial=datos.get("parcial") is True and bool(pubs) and (hoy - pubs[-1].fecha).days <= 90,
        interaccion_media=interaccion, tasa_interaccion=tasa,
        comentarios_medios=_media([p.comentarios for p in recientes if p.comentarios is not None]),
        vistas_medias_reels=_media([p.vistas for p in pubs if p.tipo == "reel" and p.vistas is not None]),
        hashtags_medios=_media([p.hashtags for p in recientes]) if recientes else None,
        formatos=formatos, meses=_meses(fechas, hoy),
        destacadas=sorted([p for p in pubs if p.interaccion is not None], key=lambda p: -p.interaccion)[:3],
    )
    m.lecturas = lecturas(m)
    return m


def lecturas(m: MetricasInstagram, lote: "MedianasLote | None" = None) -> list[str]:
    """Conclusiones en frases, solo con lo que dicen las cifras."""
    salida = []
    if m.privada:
        salida.append("Cuenta privada: solo se ven sus seguidores y cuántas publicaciones tiene.")
        return salida
    if m.ultima is None:
        salida.append("No tiene ninguna publicación.")
        return salida
    if m.dias_sin_publicar > 90:
        salida.append(f"Cuenta parada: la última publicación es de hace {m.dias_sin_publicar} días.")
    elif m.dias_sin_publicar > 30:
        salida.append(f"Lleva {m.dias_sin_publicar} días sin publicar.")
    if m.parcial:
        salida.append(f"Solo se han leído sus {m.analizadas} últimas publicaciones, todas de los últimos 90 días:"
                      " publica al menos eso.")
    if m.publicaciones_90d:
        salida.append(f"Publica {_num(m.por_semana_90d)}{' o más' if m.parcial else ''} veces por semana de media"
                      " (últimos 90 días).")
        if m.hueco_maximo_90d and m.hueco_maximo_90d >= 21:
            salida.append(f"Publica a rachas: en los últimos 90 días estuvo {m.hueco_maximo_90d} días seguidos sin"
                          " publicar.")
        recientes, anteriores = m.tendencia
        if anteriores >= 3 and recientes <= anteriores / 2:
            salida.append(f"Publica menos que antes: {recientes} publicaciones en los últimos 45 días frente a"
                          f" {anteriores} en los 45 anteriores.")
        elif recientes >= 3 and recientes >= anteriores * 2:
            salida.append(f"Publica más que antes: {recientes} publicaciones en los últimos 45 días frente a"
                          f" {anteriores} en los 45 anteriores.")
        if m.reels_90d == 0:
            salida.append("Ningún reel ni vídeo en los últimos 90 días.")
    if m.likes_ocultos:
        salida.append("Oculta los \"me gusta\": la interacción no se puede medir.")
    medibles = [f for f in m.formatos if f.interaccion_media]
    if len(medibles) >= 2:
        mejor, peor = max(medibles, key=lambda f: f.interaccion_media), min(medibles, key=lambda f: f.interaccion_media)
        if mejor.interaccion_media >= 1.5 * peor.interaccion_media:
            salida.append(f"{mejor.nombre}: {_num(mejor.interaccion_media / peor.interaccion_media)} veces más"
                          f" interacción que {peor.nombre.lower()}.")
    if lote is not None and lote.cuentas >= 3:
        if m.tasa_interaccion is not None and lote.tasa_interaccion:
            proporcion = m.tasa_interaccion / lote.tasa_interaccion
            relacion = "por encima de" if proporcion >= 1.1 else "por debajo de" if proporcion <= 0.9 else "en"
            salida.append(f"Interacción {relacion} la mediana del lote ({_num(m.tasa_interaccion, 2)} % frente a"
                          f" {_num(lote.tasa_interaccion, 2)} %, {lote.cuentas} cuentas).")
        if m.publicaciones_90d is not None and lote.publicaciones_90d is not None:
            if m.publicaciones_90d < lote.publicaciones_90d:
                salida.append(f"Publica menos que la mediana del lote ({m.publicaciones_90d} frente a"
                              f" {_num(lote.publicaciones_90d, 0)} en 90 días).")
    return salida


# --- Lo guardado -----------------------------------------------------------------------------------

@dataclass
class MedianasLote:
    cuentas: int
    seguidores: float | None
    publicaciones_90d: float | None
    tasa_interaccion: float | None


def _mediana(valores: list) -> float | None:
    valores = [v for v in valores if v is not None]
    return median(valores) if valores else None


def ultima_lectura(con: sqlite3.Connection, empresa_id: int) -> sqlite3.Row | None:
    """La última lectura de la extensión de esta empresa (sin las de cuentas descartadas: no eran suyas)."""
    return con.execute("SELECT il.* FROM instagram_lecturas il WHERE il.empresa_id = ?"
                       " AND NOT EXISTS (SELECT 1 FROM instagram_candidatos c WHERE c.empresa_id = il.empresa_id"
                       " AND LOWER(c.usuario) = LOWER(il.usuario) AND c.resultado = 'descartada')"
                       " ORDER BY il.leida_en DESC, il.id DESC LIMIT 1", (empresa_id,)).fetchone()


def metricas_de(fila: sqlite3.Row) -> MetricasInstagram | None:
    if fila is None or fila["resultado"] not in ("leida", "privada") or not fila["datos_json"]:
        return None
    try:
        datos = json.loads(fila["datos_json"])
    except ValueError:
        return None
    return analizar(datos, date.fromisoformat(fila["leida_en"][:10])) if isinstance(datos, dict) else None


def metricas_lote(con: sqlite3.Connection, lote_id: int) -> dict[int, MetricasInstagram]:
    """Métricas de la última lectura de cada empresa del lote (empresa → métricas). Sin las cuentas propuestas por
    la búsqueda por el nombre que nadie ha confirmado: puede que no sean suyas."""
    filas = con.execute(
        "SELECT il.* FROM instagram_lecturas il JOIN lote_empresas le ON le.empresa_id = il.empresa_id"
        " WHERE le.lote_id = ? AND NOT EXISTS (SELECT 1 FROM instagram_candidatos c WHERE c.empresa_id = il.empresa_id"
        " AND LOWER(c.usuario) = LOWER(il.usuario) AND c.resultado != 'confirmada')"
        " ORDER BY il.leida_en, il.id", (lote_id,)).fetchall()
    ultima = {f["empresa_id"]: f for f in filas}
    return {empresa_id: m for empresa_id, f in ultima.items() if (m := metricas_de(f)) is not None}


def medianas(metricas: list[MetricasInstagram]) -> MedianasLote:
    return MedianasLote(len(metricas), _mediana([m.seguidores for m in metricas]),
                        _mediana([m.publicaciones_90d for m in metricas]),
                        _mediana([m.tasa_interaccion for m in metricas]))


def medianas_lote(con: sqlite3.Connection, lote_id: int) -> MedianasLote:
    """Medianas de las cuentas del lote leídas por la extensión (la última lectura de cada empresa)."""
    return medianas(list(metricas_lote(con, lote_id).values()))
