"""Señales de redes y contenido (docs/02_senales.md). Las redes no se visitan: solo se leen los enlaces."""

from urllib.parse import parse_qs, urlsplit

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto, enlace_dice, patrones
from radar.senales.presencia import categoria_de, confianza_ausencia, tecnologias


def _red_de(host: str) -> str | None:
    host = host.lower()
    for red, dominios in patrones("patrones_senales")["redes"].items():
        if any(host == d or host.endswith("." + d) for d in dominios):
            return red
    return None


def _usuario(red: str, url: str) -> str | None:
    """Cuenta enlazada, o None si el enlace no es a una cuenta (compartir, una publicación...)."""
    tramos = [t for t in urlsplit(url).path.split("/") if t]
    if not tramos or tramos[0].lower() in patrones("patrones_senales")["no_son_cuentas"]:
        return None
    primero = tramos[0]
    if red == "linkedin":
        if primero == "in":
            return "perfil personal"  # el nombre de una persona no se guarda
        if primero in ("company", "school", "showcase") and len(tramos) > 1:
            return f"{primero}/{tramos[1]}"
        return None
    if red == "youtube":
        if primero.startswith("@"):
            return primero
        if primero in ("channel", "c", "user") and len(tramos) > 1:
            return tramos[1]
        return None
    if red == "facebook":
        if primero == "profile.php":
            ids = parse_qs(urlsplit(url).query).get("id")
            return f"profile.php?id={ids[0]}" if ids else None
        if primero in ("pages", "pg") and len(tramos) > 1:
            return tramos[1]
        return primero
    if red == "tiktok":
        return primero if primero.startswith("@") else None
    return primero.lstrip("@") if red == "instagram" else primero


def redes_enlazadas(ctx: Contexto) -> list[dict]:
    if "redes" in ctx.memo:
        return ctx.memo["redes"]
    vistas, redes = set(), []
    for url, _texto in ctx.enlaces:
        partes = urlsplit(url)
        red = _red_de(partes.hostname or "") if partes.scheme in ("http", "https") else None
        if red is None:
            continue
        usuario = _usuario(red, url)
        if usuario and (red, usuario.lower()) not in vistas:
            vistas.add((red, usuario.lower()))
            redes.append({"red": red, "usuario": usuario})
    ctx.memo["redes"] = redes
    return redes


@senal("REDES_ENLAZADAS", "Redes enlazadas", "Instagram, Facebook, TikTok, YouTube, LinkedIn y X enlazadas desde la portada.")
def redes(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    encontradas = redes_enlazadas(ctx)
    evidencia = ", ".join(f"{r['red']} {r['usuario']}" for r in encontradas) or "ningún enlace a redes"
    return Observacion(encontradas, evidencia, ctx.portada.url,
                       "alta" if encontradas else confianza_ausencia(ctx))


@senal("SIN_INSTAGRAM", "Sin Instagram", "La portada no enlaza ninguna cuenta de Instagram.")
def sin_instagram(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    cuentas = [r["usuario"] for r in redes_enlazadas(ctx) if r["red"] == "instagram"]
    if cuentas:
        return Observacion(False, "enlaza " + ", ".join(f"@{c}" for c in cuentas), ctx.portada.url, "alta")
    if "instagram.com" in ctx.html_min:
        return Observacion(False, "menciona instagram.com, sin enlace claro a una cuenta", ctx.portada.url, "media")
    return Observacion(True, "ningún enlace a Instagram", ctx.portada.url, confianza_ausencia(ctx))


@senal("SIN_VIDEO", "Web sin vídeo", "Ni <video> ni reproductores de YouTube o Vimeo ni tours virtuales en la portada.")
def sin_video(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    if ctx.sopa.find("video") is not None:
        return Observacion(False, "etiqueta <video> en la portada", ctx.portada.url, "alta")
    for patron in patrones("patrones_senales")["video"]:
        if patron in ctx.html_min:
            return Observacion(False, f"reproductor incrustado ({patron})", ctx.portada.url, "alta")
    for patron in patrones("patrones_senales")["tour_virtual"]:
        if patron in ctx.html_min:
            return Observacion(False, f"tour virtual incrustado ({patron})", ctx.portada.url, "alta")
    return Observacion(True, "ningún vídeo en la portada", ctx.portada.url, confianza_ausencia(ctx))


@senal("NO_ONLINE_BOOKING", "Sin reserva online", "Ninguna herramienta de reservas ni enlace a una.")
def no_online_booking(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    herramientas = [n for n in tecnologias(ctx) if categoria_de(n) == "reservas"]
    if herramientas:
        return Observacion(False, "usa " + ", ".join(herramientas), ctx.portada.url, "alta")
    textos = patrones("patrones_senales")["reserva_textos"]
    for url, texto in ctx.enlaces:
        if enlace_dice(texto, textos):
            if ctx.es_externo(url):
                host = urlsplit(url).hostname
                return Observacion(False, f"enlace «{texto}» a {host}", url, "media")
            return Observacion(True, f"enlace «{texto}» a una página propia (puede ser un formulario)", url, "media")
    return Observacion(True, "sin herramienta ni enlace de reservas", ctx.portada.url, confianza_ausencia(ctx))


@senal("WHATSAPP_CONTACTO", "Atiende por WhatsApp", "Enlaces a wa.me o api.whatsapp.com.")
def whatsapp_contacto(ctx: Contexto) -> Observacion:
    if motivo := ctx.falta_web():
        return desconocido(motivo)
    for url, _texto in ctx.enlaces:
        partes = urlsplit(url)
        host = (partes.hostname or "").lower()
        if partes.scheme == "whatsapp" or host in ("wa.me", "api.whatsapp.com", "web.whatsapp.com"):
            # El enlace lleva el teléfono: no se guarda como evidencia.
            return Observacion(True, f"enlace a {host or 'whatsapp:'} (número omitido)", ctx.portada.url, "alta")
    if "WhatsApp" in tecnologias(ctx):
        return Observacion(True, "botón de WhatsApp en el código de la portada", ctx.portada.url, "media")
    return Observacion(False, "ningún enlace a WhatsApp", ctx.portada.url, confianza_ausencia(ctx))
