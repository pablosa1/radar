"""Estudio de redes (docs/01, paso 7b; docs/02, apartado "Estudio de redes"): cola, formulario y señales.

Radar no visita redes sociales ni busca en Google. Prepara una cola con las empresas que pueden salir en
una campaña y, para cada red, el enlace que pone su web o una búsqueda ya preparada que abre una persona.
La persona mira el perfil en su navegador y anota cifras de la cuenta del negocio; al guardar se calculan
las señales de src/radar/senales/estudio.py.

Cuenta la última revisión de cada empresa y red. Una revisión vale `validez_dias` (patrones_senales.yaml):
pasado ese tiempo la empresa vuelve a la cola como "caducada", pero sus señales siguen contando.
"""

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING
from urllib.parse import quote, quote_plus, urlsplit, urlunsplit

from radar.db import ahora
from radar.errores import ErrorRadar
from radar.senales.catalogo import Observacion, catalogo
from radar.senales.ejecucion import guardar_observacion
from radar.senales.estudio import (CALIDADES, FASE, NOMBRES_RED, REDES, EstudioRedes, RevisionRed, como_se_reviso,
                                   resumen, umbrales)

if TYPE_CHECKING:
    from radar.puntuacion import Empresa

MAX_NOTA = 300
MAX_URL = 300
DOMINIO_RED = {"instagram": "instagram.com", "facebook": "facebook.com", "tiktok": "tiktok.com"}
PRIMERA_FECHA = date(2004, 1, 1)  # ninguna de estas redes existía antes
ESTADOS_COLA = ("pendiente", "caducada", "revisada")


def _dia(iso: str | None) -> date | None:
    return date.fromisoformat(iso[:10]) if iso else None


def _de_fila(f: sqlite3.Row) -> RevisionRed:
    return RevisionRed(f["red"], bool(f["tiene_perfil"]), f["perfil_url"], _dia(f["ultima_publicacion"]),
                       f["publicaciones_90d"], f["videos_90d"], f["seguidores"], f["calidad"], f["nota"],
                       _dia(f["revisada_en"]), f["autor"])


def cargar_revisiones(con: sqlite3.Connection, empresa_ids: list[int]) -> dict[int, dict[str, RevisionRed]]:
    """La última revisión de cada red, por empresa (en el orden de REDES)."""
    if not empresa_ids:
        return {}
    ultimas: dict[int, dict[str, RevisionRed]] = {}
    marcas = ",".join("?" * len(empresa_ids))
    for f in con.execute(f"SELECT * FROM redes_revisadas WHERE empresa_id IN ({marcas}) ORDER BY revisada_en, id",
                         list(empresa_ids)):
        ultimas.setdefault(f["empresa_id"], {})[f["red"]] = _de_fila(f)
    return {k: {red: v[red] for red in REDES if red in v} for k, v in ultimas.items()}


def estudio_de(con: sqlite3.Connection, empresa_id: int) -> EstudioRedes:
    return EstudioRedes(cargar_revisiones(con, [empresa_id]).get(empresa_id, {}))


def sin_instagram_revisado(ig: RevisionRed) -> Observacion:
    """SIN_INSTAGRAM según lo que vio la persona: manda sobre los enlaces de la web (que pueden no
    enlazar un Instagram que sí existe)."""
    cuando = como_se_reviso([ig.autor], ig.revisada_en)
    if ig.tiene_perfil:
        return Observacion(False, f"tiene {ig.cuenta()}" + cuando, ig.perfil_url, "alta")
    return Observacion(True, "no tiene Instagram" + cuando, None, "alta")


def resumen_redes(revisiones: dict[str, RevisionRed]) -> str:
    return resumen(EstudioRedes(revisiones))


# --- Formulario ------------------------------------------------------------------------------------

def _entero(texto: str, campo: str) -> int | None:
    """"1.240", "1240", "12,5 mil", "12.5k" o "1,2 M" (como lo enseñan las redes)."""
    t = texto.strip().lower().replace(" ", "").replace(" ", "")
    if not t:
        return None
    for sufijo, multiplicador in (("mill", 1_000_000), ("mil", 1000), ("k", 1000), ("m", 1_000_000)):
        if t.endswith(sufijo) and re.fullmatch(r"\d+([.,]\d+)?", t[:-len(sufijo)]):
            return round(float(t[:-len(sufijo)].replace(",", ".")) * multiplicador)
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+|\d+", t):
        return int(re.sub(r"[.,]", "", t))
    raise ErrorRadar(f"{campo}: escribe un número (por ejemplo 1.240 o 12,5 mil)")


def _perfil(red: str, texto: str) -> str:
    """Enlace al perfil, de esa red: una URL o, en Instagram y TikTok, @usuario."""
    from radar.senales.redes import _red_de, _usuario

    nombre = NOMBRES_RED[red]
    t = texto.strip()
    if not t:
        raise ErrorRadar(f"{nombre}: pega el enlace al perfil (o marca que no tiene)")
    if t.startswith("@") and red in ("instagram", "tiktok"):
        usuario = t[1:]
        if not re.fullmatch(r"[\w.]{1,30}", usuario):
            raise ErrorRadar(f"{nombre}: «{t}» no es un nombre de usuario válido")
        return f"https://www.instagram.com/{usuario}/" if red == "instagram" else f"https://www.tiktok.com/@{usuario}"
    if len(t) > MAX_URL or re.search(r"\s", t):
        raise ErrorRadar(f"{nombre}: el enlace no es válido")
    if not re.match(r"[a-z]+://", t, re.I):
        t = "https://" + t
    partes = urlsplit(t)
    if partes.scheme.lower() not in ("http", "https") or _red_de(partes.hostname or "") != red:
        raise ErrorRadar(f"{nombre}: el enlace tiene que ser de {DOMINIO_RED[red]}")
    if not _usuario(red, t):
        raise ErrorRadar(f"{nombre}: ese enlace no es un perfil (¿una publicación?); abre la cuenta y copia su enlace")
    # Sin el rastro de "compartir" (?igsh=...); Facebook sí necesita ?id= en profile.php.
    consulta = partes.query if red == "facebook" and partes.path.endswith("profile.php") else ""
    return urlunsplit(("https", partes.netloc.lower(), partes.path, consulta, ""))


def _fecha(texto: str, campo: str, hoy: date) -> date | None:
    t = texto.strip()
    if not t:
        return None
    try:
        if m := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", t):
            dia = date(int(m[3]), int(m[2]), int(m[1]))
        else:
            dia = date.fromisoformat(t)  # el selector de fecha del navegador da AAAA-MM-DD
    except ValueError:
        raise ErrorRadar(f"{campo}: fecha no válida (AAAA-MM-DD o DD/MM/AAAA)") from None
    if dia > hoy:
        raise ErrorRadar(f"{campo}: la fecha no puede ser futura")
    if dia < PRIMERA_FECHA:
        raise ErrorRadar(f"{campo}: la fecha es demasiado antigua")
    return dia


def leer_formulario(campos: dict[str, str], hoy: date | None = None) -> list[RevisionRed]:
    """Las revisiones del formulario (`<red>_perfil` = si / no / vacío si no se revisó). Instagram siempre."""
    hoy = hoy or date.today()
    revisiones = []
    for red in REDES:
        nombre = NOMBRES_RED[red]
        perfil = campos.get(f"{red}_perfil", "").strip()
        if not perfil:
            if red == "instagram":
                raise ErrorRadar("Indica si tiene Instagram: es la red que se revisa siempre")
            continue
        if perfil == "no":
            revisiones.append(RevisionRed(red, False))
            continue
        if perfil != "si":
            raise ErrorRadar(f"{nombre}: indica si tiene perfil o no")
        calidad = campos.get(f"{red}_calidad", "").strip() or None
        if calidad is not None and calidad not in CALIDADES:
            raise ErrorRadar(f"{nombre}: la calidad tiene que ser {', '.join(CALIDADES)}")
        ultima = _fecha(campos.get(f"{red}_ultima", ""), f"{nombre}, última publicación", hoy)
        publicaciones = _entero(campos.get(f"{red}_publicaciones", ""), f"{nombre}, publicaciones en 90 días")
        videos = _entero(campos.get(f"{red}_videos", ""), f"{nombre}, reels o vídeos en 90 días")
        seguidores = _entero(campos.get(f"{red}_seguidores", ""), f"{nombre}, seguidores")
        if publicaciones is not None and videos is not None and videos > publicaciones:
            raise ErrorRadar(f"{nombre}: no puede haber más reels o vídeos ({videos}) que publicaciones ({publicaciones})")
        if ultima is not None and (hoy - ultima).days > 90 and (publicaciones or videos):
            raise ErrorRadar(f"{nombre}: la última publicación tiene más de 90 días, así que en los últimos 90 no"
                             " puede haber publicaciones")
        nota = " ".join(campos.get(f"{red}_nota", "").split())[:MAX_NOTA] or None
        revisiones.append(RevisionRed(red, True, _perfil(red, campos.get(f"{red}_url", "")), ultima, publicaciones,
                                      videos, seguidores, calidad, nota))
    return revisiones


def guardar(con: sqlite3.Connection, empresa_id: int, revisiones: list[RevisionRed], autor: str = "panel") -> EstudioRedes:
    """Guarda la revisión y calcula las señales del estudio de la empresa."""
    if not revisiones:
        raise ErrorRadar("No hay ninguna red que guardar")
    if con.execute("SELECT 1 FROM empresas WHERE id = ?", (empresa_id,)).fetchone() is None:
        raise ErrorRadar("No existe esa empresa")
    momento = ahora()
    with con:
        con.executemany(
            "INSERT INTO redes_revisadas (empresa_id, red, perfil_url, tiene_perfil, ultima_publicacion,"
            " publicaciones_90d, videos_90d, seguidores, calidad, nota, autor, revisada_en)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(empresa_id, r.red, r.perfil_url if r.tiene_perfil else None, int(r.tiene_perfil),
              r.ultima_publicacion.isoformat() if r.ultima_publicacion else None, r.publicaciones_90d, r.videos_90d,
              r.seguidores, r.calidad, r.nota, autor, momento) for r in revisiones])
        return calcular_senales(con, empresa_id)


def calcular_senales(con: sqlite3.Connection, empresa_id: int) -> EstudioRedes:
    """Señales del estudio con la última revisión de cada red (solo se guardan si cambian)."""
    estudio = estudio_de(con, empresa_id)
    for id_senal, definicion in catalogo().items():
        if definicion.fase == FASE:
            guardar_observacion(con, empresa_id, id_senal, definicion.funcion(estudio), False)
    return estudio


# --- Cola ------------------------------------------------------------------------------------------

@dataclass
class EnlaceRed:
    red: str
    nombre: str
    url: str
    origen: str  # "revisión" (el perfil anotado), "web" (lo enlaza su web) o "búsqueda" (la abre una persona)


@dataclass
class ElementoCola:
    empresa_id: int
    nombre: str
    dominio: str | None
    municipio: str
    grupo: str
    puntos: int
    servicio: str
    estado: str  # pendiente, caducada o revisada
    revisada_en: date | None
    enlaces: list[EnlaceRed] = field(default_factory=list)
    resumen: str = ""
    instagram_no_existe: bool = False  # la extensión no encontró la cuenta que enlaza su web: buscarla a mano


def url_de_cuenta(red: str, usuario: str) -> str:
    """El perfil a partir de la cuenta que guarda REDES_ENLAZADAS."""
    if red == "instagram":
        return f"https://www.instagram.com/{quote(usuario.lstrip('@'), safe='._')}/"
    if red == "tiktok":
        return f"https://www.tiktok.com/{quote(usuario, safe='@._')}"
    return f"https://www.facebook.com/{quote(usuario, safe='._-?=')}"


def busqueda(red: str, nombre: str, municipio: str = "") -> str:
    """Búsqueda ya preparada que abre una persona (Radar no busca en Google: docs/05)."""
    consulta = f'site:{DOMINIO_RED[red]} "{nombre.replace(chr(34), "").strip()}"'
    if municipio.strip():
        consulta += f" {municipio.strip()}"
    return "https://www.google.com/search?q=" + quote_plus(consulta)


def enlaces(empresa: "Empresa") -> list[EnlaceRed]:
    """Para cada red: el perfil ya anotado, el que enlaza su web o una búsqueda preparada."""
    enlazadas: dict[str, str] = {}
    s = empresa.senales.get("REDES_ENLAZADAS")
    for r in (s.valor if s is not None and isinstance(s.valor, list) else []):
        if isinstance(r, dict) and r.get("red") in REDES and r.get("usuario"):
            enlazadas.setdefault(r["red"], r["usuario"])
    nombre = empresa.fila.get("nombre") or empresa.fila.get("dominio") or ""
    municipio = empresa.fila.get("municipio") or ""
    salida = []
    for red in REDES:
        revision = empresa.redes.get(red)
        if revision is not None and revision.perfil_url:
            salida.append(EnlaceRed(red, NOMBRES_RED[red], revision.perfil_url, "revisión"))
        elif red in enlazadas:
            salida.append(EnlaceRed(red, NOMBRES_RED[red], url_de_cuenta(red, enlazadas[red]), "web"))
        else:
            salida.append(EnlaceRed(red, NOMBRES_RED[red], busqueda(red, nombre, municipio), "búsqueda"))
    return salida


def cola(con: sqlite3.Connection, lote_id: int, ficha: dict, hoy: date | None = None) -> list[ElementoCola]:
    """Empresas del lote que pueden salir en una campaña (no descartadas, con quien decide y con algún email posible,
    aunque esté por verificar): primero las
    pendientes y caducadas (antes aquellas cuyo Instagram enlazado no existe), por grupo y encaje; al final las
    revisadas."""
    from radar.instagram_extension import no_existen
    from radar.puntuacion import ORDEN_GRUPOS, cargar_empresas, persona_principal, puntuar_empresa

    hoy = hoy or date.today()
    validez = int(umbrales()["validez_dias"])
    elementos = []
    for e in cargar_empresas(con, lote_id):
        p = puntuar_empresa(e, ficha)
        if p.grupo == "descartada" or p.contacto == "sin_email" or persona_principal(e) is None:
            continue
        cuando = EstudioRedes(e.redes).revisada_en
        estado = "pendiente" if cuando is None else "caducada" if (hoy - cuando).days > validez else "revisada"
        elementos.append(ElementoCola(e.id, e.fila.get("nombre") or "", e.fila["dominio"], e.fila.get("municipio") or "",
                                      p.grupo, p.puntos, p.servicio, estado, cuando, enlaces(e), resumen_redes(e.redes)))
    inexistentes = no_existen(con, [x.empresa_id for x in elementos])
    for x in elementos:
        x.instagram_no_existe = x.empresa_id in inexistentes and x.estado != "revisada"
    elementos.sort(key=lambda x: (x.estado == "revisada", not x.instagram_no_existe, ORDEN_GRUPOS.get(x.grupo, 9),
                                  -x.puntos, x.dominio or ""))
    return elementos


def siguiente(elementos: list[ElementoCola], empresa_id: int) -> ElementoCola | None:
    """La siguiente por revisar, sin contar `empresa_id`."""
    return next((x for x in elementos if x.estado != "revisada" and x.empresa_id != empresa_id), None)
