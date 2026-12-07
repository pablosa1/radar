"""Señales del estudio de redes (docs/02_senales.md, apartado "Estudio de redes").

No salen de la web: las anota una persona que mira el perfil público del negocio en su navegador
(Radar no visita redes sociales). Por eso no las calcula `radar senales`, sino src/radar/estudio_redes.py
al guardar una revisión: cada función recibe un `EstudioRedes` en vez del contexto de la web.
Confianza alta, porque las ha visto una persona. Sin revisión no hay observación: no cuentan.
"""

from dataclasses import dataclass, field
from datetime import date

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import patrones

FASE = "estudio"
REDES = ("instagram", "facebook", "tiktok")
NOMBRES_RED = {"instagram": "Instagram", "facebook": "Facebook", "tiktok": "TikTok"}
CALIDADES = ("buena", "mejorable", "pobre")
AUTOR_EXTENSION = "extension-instagram"  # revisiones que guarda la extensión de Instagram, no una persona
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")


def umbrales() -> dict:
    """Días para "abandonadas", publicaciones mínimas en 90 días y días que vale una revisión."""
    return patrones("patrones_senales")["estudio_redes"]


def fecha_larga(dia: date) -> str:
    return f"{dia.day} de {MESES[dia.month - 1]} de {dia.year}"


def miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


@dataclass
class RevisionRed:
    """Lo que anotó una persona de una red de la empresa (o lo que leyó la extensión de Instagram: autor
    AUTOR_EXTENSION)."""

    red: str
    tiene_perfil: bool
    perfil_url: str | None = None
    ultima_publicacion: date | None = None
    publicaciones_90d: int | None = None
    videos_90d: int | None = None  # reels o vídeos
    seguidores: int | None = None
    calidad: str | None = None  # buena, mejorable o pobre
    nota: str | None = None
    revisada_en: date | None = None
    autor: str | None = None

    def cuenta(self) -> str:
        """"Instagram @clinica", o solo "Instagram" si no se sabe la cuenta."""
        from radar.senales.redes import _usuario

        nombre = NOMBRES_RED.get(self.red, self.red)
        usuario = _usuario(self.red, self.perfil_url) if self.perfil_url else None
        if not usuario or usuario.startswith("profile.php"):  # páginas sin nombre de usuario: solo la red
            return nombre
        return f"{nombre} {'@' if self.red == 'instagram' else ''}{usuario}"


def como_se_reviso(autores: list[str | None], cuando: date | None) -> str:
    """" (revisado a mano el …)", o " (leído por la extensión de Instagram el …)" si todo salió de ella."""
    if autores and all(a == AUTOR_EXTENSION for a in autores):
        texto = "leído por la extensión de Instagram"
        return f" ({texto} el {cuando.isoformat()})" if cuando else f" ({texto})"
    return f" (revisado a mano el {cuando.isoformat()})" if cuando else " (revisado a mano)"


@dataclass
class EstudioRedes:
    redes: dict[str, RevisionRed] = field(default_factory=dict)  # la última revisión de cada red

    @property
    def con_perfil(self) -> list[RevisionRed]:
        return [r for r in self.redes.values() if r.tiene_perfil]

    @property
    def revisada_en(self) -> date | None:
        return max((r.revisada_en for r in self.redes.values() if r.revisada_en), default=None)

    def sufijo(self) -> str:
        return como_se_reviso([r.autor for r in self.redes.values()], self.revisada_en)

    def sin_perfiles(self) -> Observacion:
        return Observacion(False, "no tiene perfil en las redes revisadas" + self.sufijo(), None, "alta")


def _sin_revisar(estudio: EstudioRedes) -> Observacion | None:
    if not estudio.redes:
        return desconocido("sin revisar: estudio de redes pendiente (radar redes)")
    return None


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{miles(n)} {singular if n == 1 else plural}"


@senal("SIN_REDES", "Sin redes sociales", "Estudio de redes: no tiene perfil en ninguna de las redes revisadas.",
       fase=FASE)
def sin_redes(estudio: EstudioRedes) -> Observacion:
    if obs := _sin_revisar(estudio):
        return obs
    con = estudio.con_perfil
    if con:
        return Observacion(False, "tiene " + ", ".join(r.cuenta() for r in con) + estudio.sufijo(),
                           con[0].perfil_url, "alta")
    revisadas = ", ".join(NOMBRES_RED.get(r, r) for r in estudio.redes)
    return Observacion(True, f"sin perfil en {revisadas}" + estudio.sufijo(), None, "alta")


@senal("REDES_ABANDONADAS", "Redes abandonadas",
       "Estudio de redes: su última publicación tiene más de 90 días (configurable).", fase=FASE)
def redes_abandonadas(estudio: EstudioRedes) -> Observacion:
    if obs := _sin_revisar(estudio):
        return obs
    con = estudio.con_perfil
    if not con:
        return estudio.sin_perfiles()
    # Una red sin fecha pero con publicaciones en 90 días está viva.
    viva = next((r for r in con if r.ultima_publicacion is None and (r.publicaciones_90d or 0) > 0), None)
    if viva is not None:
        return Observacion(False, f"{viva.cuenta()}: {_plural(viva.publicaciones_90d, 'publicación', 'publicaciones')}"
                                  " en 90 días" + estudio.sufijo(), viva.perfil_url, "alta")
    fechadas = [r for r in con if r.ultima_publicacion is not None]
    if fechadas:
        r = max(fechadas, key=lambda r: r.ultima_publicacion)
        desde = r.revisada_en or date.today()
        parada = (desde - r.ultima_publicacion).days > int(umbrales()["dias_abandonadas"])
        return Observacion(parada, f"{r.cuenta()}: última publicación el {fecha_larga(r.ultima_publicacion)}"
                           + estudio.sufijo(), r.perfil_url, "alta")
    if all(r.publicaciones_90d == 0 for r in con):
        return Observacion(True, ", ".join(r.cuenta() for r in con) + ": ninguna publicación en 90 días"
                           + estudio.sufijo(), con[0].perfil_url, "alta")
    return desconocido("falta la fecha de la última publicación")


@senal("POCA_ACTIVIDAD_REDES", "Publica poco en redes",
       "Estudio de redes: menos de 6 publicaciones en 90 días en su red más activa (configurable).", fase=FASE)
def poca_actividad(estudio: EstudioRedes) -> Observacion:
    if obs := _sin_revisar(estudio):
        return obs
    con = estudio.con_perfil
    if not con:
        return estudio.sin_perfiles()
    contadas = [r for r in con if r.publicaciones_90d is not None]
    if not contadas:
        return desconocido("no se anotaron las publicaciones de 90 días")
    r = max(contadas, key=lambda r: r.publicaciones_90d)
    poca = r.publicaciones_90d < int(umbrales()["minimo_publicaciones_90d"])
    return Observacion(poca, f"{r.cuenta()}: {_plural(r.publicaciones_90d, 'publicación', 'publicaciones')}"
                             " en 90 días" + estudio.sufijo(), r.perfil_url, "alta")


@senal("SIN_REELS", "Sin reels ni vídeos en redes", "Estudio de redes: ningún reel ni vídeo en 90 días.", fase=FASE)
def sin_reels(estudio: EstudioRedes) -> Observacion:
    if obs := _sin_revisar(estudio):
        return obs
    con = estudio.con_perfil
    if not con:
        return estudio.sin_perfiles()
    contadas = [r for r in con if r.videos_90d is not None]
    if not contadas:
        return desconocido("no se anotaron los reels o vídeos de 90 días")
    con_video = [r for r in contadas if r.videos_90d > 0]
    if con_video:
        r = max(con_video, key=lambda r: r.videos_90d)
        return Observacion(False, f"{r.cuenta()}: {_plural(r.videos_90d, 'reel o vídeo', 'reels o vídeos')}"
                                  " en 90 días" + estudio.sufijo(), r.perfil_url, "alta")
    return Observacion(True, "ningún reel ni vídeo en 90 días en " + ", ".join(r.cuenta() for r in contadas)
                       + estudio.sufijo(), contadas[0].perfil_url, "alta")


@senal("CONTENIDO_POBRE", "Contenido pobre en redes",
       "Estudio de redes: la persona que lo revisó marcó su contenido como pobre.", fase=FASE)
def contenido_pobre(estudio: EstudioRedes) -> Observacion:
    if obs := _sin_revisar(estudio):
        return obs
    con = estudio.con_perfil
    if not con:
        return estudio.sin_perfiles()
    calificadas = [r for r in con if r.calidad]
    if not calificadas:
        return desconocido("no se anotó la calidad del contenido")
    pobre = all(r.calidad == "pobre" for r in calificadas)
    texto = "; ".join(f"{r.cuenta()}: contenido {r.calidad}" + (f" ({r.nota})" if r.nota else "")
                      for r in calificadas)
    return Observacion(pobre, texto + estudio.sufijo(), calificadas[0].perfil_url, "alta")


@senal("SEGUIDORES_INSTAGRAM", "Seguidores en Instagram", "Estudio de redes: seguidores de su cuenta de Instagram.",
       fase=FASE)
def seguidores_instagram(estudio: EstudioRedes) -> Observacion:
    if obs := _sin_revisar(estudio):
        return obs
    ig = estudio.redes.get("instagram")
    if ig is None:
        return desconocido("Instagram sin revisar")
    if not ig.tiene_perfil:
        return Observacion(0, "no tiene Instagram" + estudio.sufijo(), None, "alta")
    if ig.seguidores is None:
        return desconocido("no se anotaron los seguidores")
    return Observacion(ig.seguidores, f"{ig.cuenta()}: {_plural(ig.seguidores, 'seguidor', 'seguidores')}"
                       + estudio.sufijo(), ig.perfil_url, "alta")


def resumen(estudio: EstudioRedes) -> str:
    """Una frase por red, lista para el email: "Instagram @x: última publicación el 12 de junio de 2026 ·
    2 publicaciones y ningún reel en 90 días · 1.240 seguidores · contenido pobre"."""
    if not estudio.redes:
        return ""
    con = estudio.con_perfil
    if not con:
        return "sin perfil en " + ", ".join(NOMBRES_RED.get(r, r) for r in estudio.redes)
    partes = []
    for r in con:
        datos = []
        if r.ultima_publicacion:
            datos.append(f"última publicación el {fecha_larga(r.ultima_publicacion)}")
        if r.publicaciones_90d is not None or r.videos_90d is not None:
            actividad = []
            if r.publicaciones_90d is not None:
                actividad.append(_plural(r.publicaciones_90d, "publicación", "publicaciones")
                                 if r.publicaciones_90d else "ninguna publicación")
            if r.videos_90d is not None:
                actividad.append(_plural(r.videos_90d, "reel o vídeo", "reels o vídeos")
                                 if r.videos_90d else "ningún reel")
            datos.append(" y ".join(actividad) + " en 90 días")
        if r.seguidores is not None:
            datos.append(_plural(r.seguidores, "seguidor", "seguidores"))
        if r.calidad:
            datos.append(f"contenido {r.calidad}")
        partes.append(r.cuenta() + (": " + " · ".join(datos) if datos else ""))
    return " | ".join(partes)
