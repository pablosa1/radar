"""La extensión de Instagram (extension-instagram/): qué perfiles recorrer y cómo se guarda lo que lee.

Decidido por el usuario el 2026-12-07 (docs/05, pendiente del abogado): una extensión de Chrome, en el
navegador y con la sesión de Instagram de quien la usa, abre uno a uno los perfiles de la cola (uno cada
30 segundos o más), lee las cifras que carga la propia página y se las manda al panel. Se para si
Instagram pide iniciar sesión o verificar algo: no intenta esquivarlo.

La cola son las empresas del lote con su Instagram conocido (lo enlaza su web, se anotó o salió de la
búsqueda por el nombre), sin lectura reciente (60 días) ni revisión a mano reciente. Después, las empresas
sin web ni Instagram conocido: la extensión busca su nombre en Instagram (radar/instagram_busqueda.py).

Lo que manda la extensión se comprueba aquí antes de guardarlo: solo cifras, fechas, tipos y enlaces de
publicaciones de esa cuenta. Nada de sus seguidores ni de quién comenta.
"""

import json
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone

from radar.config import carpeta_datos
from radar.db import ahora
from radar.errores import ErrorRadar
from radar.senales.estudio import AUTOR_EXTENSION, RevisionRed, umbrales

ESTADOS = ("leida", "privada", "no_existe")
TIPOS = ("reel", "video", "carrusel", "imagen")
MAX_PUBLICACIONES = 50
MAX_CIFRA = 10**10
ENLACE = re.compile(r"https://www\.instagram\.com/(p|reel|tv)/[A-Za-z0-9_-]{1,64}/")
ARCHIVO_TOKEN = "token_extension.txt"
USUARIO_VALIDO = re.compile(r"[A-Za-z0-9._]{1,30}")


# --- Token ---------------------------------------------------------------------------------------

def token() -> str:
    """El token con el que la extensión habla con el panel. Se crea una vez y no cambia al reiniciar el
    panel (el del panel sí cambia). Vive en la carpeta de datos, junto a la base de datos."""
    ruta = carpeta_datos() / ARCHIVO_TOKEN
    if ruta.exists():
        valor = ruta.read_text(encoding="utf-8").strip()
        if len(valor) >= 32:
            return valor
    ruta.parent.mkdir(parents=True, exist_ok=True)
    valor = secrets.token_urlsafe(32)
    ruta.write_text(valor, encoding="utf-8")
    return valor


# --- Cuenta y cola -------------------------------------------------------------------------------

def usuario_de(empresa) -> str | None:
    """La cuenta de Instagram de una empresa (de `puntuacion.cargar_empresas`): la anotada o la que enlaza su web.
    Solo usuarios de Instagram válidos (la extensión abre instagram.com/<usuario>/)."""
    from radar.senales.redes import _usuario

    revision = empresa.redes.get("instagram")
    candidatos = [_usuario("instagram", revision.perfil_url)] if revision is not None and revision.perfil_url else []
    s = empresa.senales.get("REDES_ENLAZADAS")
    candidatos += [r.get("usuario") for r in (s.valor if s is not None and isinstance(s.valor, list) else [])
                   if isinstance(r, dict) and r.get("red") == "instagram"]
    for usuario in candidatos:
        usuario = str(usuario or "").lstrip("@")
        if USUARIO_VALIDO.fullmatch(usuario):
            return usuario
    return None


def cuentas_inexistentes(con: sqlite3.Connection) -> set[tuple[int, str]]:
    """(empresa, usuario en minúsculas) de las cuentas cuya última lectura dice que no existen."""
    ultimo = {}
    for f in con.execute("SELECT empresa_id, usuario, resultado FROM instagram_lecturas ORDER BY leida_en, id"):
        ultimo[(f[0], f[1].lower())] = f[2]
    return {clave for clave, resultado in ultimo.items() if resultado == "no_existe"}


def usuario_vivo(empresa, inexistentes: set[tuple[int, str]]) -> str | None:
    """usuario_de, salvo que esa cuenta no exista (la web enlaza una antigua o mal escrita): entonces None y
    la empresa se busca por el nombre como si no tuviera ninguna."""
    usuario = usuario_de(empresa)
    return None if usuario and (empresa.id, usuario.lower()) in inexistentes else usuario


def no_existen(con: sqlite3.Connection, empresa_ids: list[int]) -> set[int]:
    """Empresas cuya última lectura dice que su cuenta de Instagram no existe (la web enlaza una antigua)."""
    if not empresa_ids:
        return set()
    marcas = ",".join("?" * len(empresa_ids))
    filas = con.execute(f"SELECT empresa_id, resultado FROM instagram_lecturas WHERE empresa_id IN ({marcas})"
                        " ORDER BY leida_en, id", empresa_ids).fetchall()
    ultimo = {f[0]: f[1] for f in filas}
    return {e for e, r in ultimo.items() if r == "no_existe"}


def cola(con: sqlite3.Connection, lote_id: int) -> list[dict]:
    """Perfiles por leer: primero los nunca leídos; después las lecturas caducadas."""
    from radar.puntuacion import cargar_empresas

    validez = int(umbrales()["validez_dias"])
    corte = (datetime.now(timezone.utc) - timedelta(days=validez)).isoformat(timespec="seconds")
    ultima = {(f[0], f[1].lower()): f[2] for f in con.execute(
        "SELECT empresa_id, usuario, leida_en FROM instagram_lecturas ORDER BY leida_en, id")}
    manuales = {f[0] for f in con.execute(
        "SELECT empresa_id FROM redes_revisadas WHERE red = 'instagram' AND autor != ? AND revisada_en >= ?",
        (AUTOR_EXTENSION, corte))}
    candidatas = {}
    for f in con.execute("SELECT empresa_id, usuario FROM instagram_candidatos WHERE resultado IN ('confirmada',"
                         " 'propuesta') ORDER BY resultado = 'confirmada', id DESC"):
        candidatas[f[0]] = f[1]  # se queda la confirmada o, si no hay, la primera propuesta
    inexistentes = cuentas_inexistentes(con)
    salida = []
    for e in cargar_empresas(con, lote_id):
        # Si la cuenta que enlaza su web no existe, vale la que encontró la búsqueda por el nombre.
        usuario = usuario_vivo(e, inexistentes) or candidatas.get(e.id) or usuario_de(e)
        if e.excluida or usuario is None or e.id in manuales:
            continue
        cuando = ultima.get((e.id, usuario.lower()))
        if cuando is None:
            prioridad = 0
        elif cuando < corte:  # lectura caducada
            prioridad = 1
        else:
            continue
        salida.append({"tipo": "perfil", "empresa_id": e.id, "usuario": usuario,
                       "nombre": e.fila.get("nombre") or e.fila.get("dominio") or "", "prioridad": prioridad})
    salida.sort(key=lambda x: (x["prioridad"], x["nombre"].lower()))
    return salida


def tareas(con: sqlite3.Connection, lote_id: int) -> list[dict]:
    """Lo que recorre la extensión: los perfiles por leer y, después, las búsquedas por el nombre."""
    from radar.instagram_busqueda import por_buscar

    return cola(con, lote_id) + por_buscar(con, lote_id)


# --- Guardar lo leído ------------------------------------------------------------------------------

def _cifra(valor, campo: str) -> int | None:
    if valor is None:
        return None
    if isinstance(valor, bool) or not isinstance(valor, int) or not 0 <= valor < MAX_CIFRA:
        raise ErrorRadar(f"Dato no válido: {campo}")
    return valor


def _texto(valor, campo: str, maximo: int) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ErrorRadar(f"Dato no válido: {campo}")
    return " ".join(valor.split())[:maximo] or None


def _publicacion(m, hoy: date) -> dict:
    if not isinstance(m, dict):
        raise ErrorRadar("Dato no válido: publicación")
    try:
        dia = date.fromisoformat(str(m.get("fecha"))[:10])
    except ValueError:
        raise ErrorRadar("Dato no válido: fecha de una publicación") from None
    if dia > hoy + timedelta(days=1) or dia.year < 2010:
        raise ErrorRadar("Dato no válido: fecha de una publicación")
    tipo = m.get("tipo")
    if tipo not in TIPOS:
        raise ErrorRadar("Dato no válido: tipo de una publicación")
    enlace = m.get("enlace")
    if enlace is not None and (not isinstance(enlace, str) or not ENLACE.fullmatch(enlace)):
        enlace = None
    return {"fecha": dia.isoformat(), "tipo": tipo, "video": tipo in ("reel", "video"),
            "likes": _cifra(m.get("likes"), "me gusta"), "comentarios": _cifra(m.get("comentarios"), "comentarios"),
            "vistas": _cifra(m.get("vistas"), "vistas"), "enlace": enlace,
            "hashtags": _cifra(m.get("hashtags") or 0, "hashtags")}


def validar(usuario: str, cuerpo: dict, hoy: date) -> tuple[str, dict | None]:
    """(estado, datos) con solo lo que se guarda. ErrorRadar si algo no cuadra."""
    estado = cuerpo.get("estado")
    if estado not in ESTADOS:
        raise ErrorRadar("Estado no válido")
    if estado == "no_existe":
        return estado, None
    d = cuerpo.get("datos")
    if not isinstance(d, dict):
        raise ErrorRadar("Faltan los datos del perfil")
    leido = str(d.get("usuario") or "").lstrip("@")
    if leido.lower() != usuario.lower():
        raise ErrorRadar(f"El perfil leído (@{leido}) no es el de la cola (@{usuario})")
    medios = d.get("medios") or []
    if not isinstance(medios, list) or len(medios) > MAX_PUBLICACIONES:
        raise ErrorRadar("Dato no válido: publicaciones")
    if estado == "privada" and medios:
        raise ErrorRadar("Una cuenta privada no enseña sus publicaciones")
    publicaciones = sorted((_publicacion(m, hoy) for m in medios), key=lambda m: m["fecha"], reverse=True)
    web = _texto(d.get("web"), "web", 200)
    datos = {"usuario": leido, "seguidores": _cifra(d.get("seguidores"), "seguidores"),
             "publicaciones": _cifra(d.get("publicaciones"), "publicaciones"),
             "biografia": _texto(d.get("biografia"), "biografía", 300),
             "web": web if web and web.lower().startswith(("http://", "https://")) else None,
             "privada": estado == "privada", "profesional": d.get("profesional") is True,
             "parcial": d.get("parcial") is True, "medios": publicaciones}
    return estado, datos


def _telefono(cuerpo: dict) -> str | None:
    """El teléfono de contacto del perfil, si lo enseña: solo para confirmar la cuenta, no se guarda."""
    datos = cuerpo.get("datos")
    valor = datos.get("telefono") if isinstance(datos, dict) else None
    return valor if isinstance(valor, str) and len(valor) <= 30 else None


def guardar_revision_de(con: sqlite3.Connection, empresa_id: int, estado: str, datos: dict, hoy: date) -> None:
    """La revisión de Instagram (autor extension-instagram) a partir de lo leído: cuenta en las señales."""
    from radar.estudio_redes import guardar as guardar_revision

    medios = datos["medios"]
    ultima = date.fromisoformat(medios[0]["fecha"]) if medios else None
    if estado == "privada":
        publicaciones = videos = None
    else:
        recientes = [m for m in medios if (hoy - date.fromisoformat(m["fecha"])).days <= 90]
        publicaciones, videos = len(recientes), sum(m["video"] for m in recientes)
    validez = int(umbrales()["validez_dias"])
    anterior = con.execute(
        "SELECT calidad, nota FROM redes_revisadas WHERE empresa_id = ? AND red = 'instagram' AND autor != ?"
        " AND calidad IS NOT NULL AND revisada_en >= ? ORDER BY revisada_en DESC, id DESC LIMIT 1",
        (empresa_id, AUTOR_EXTENSION, (hoy - timedelta(days=validez)).isoformat())).fetchone()
    nota = "leído por la extensión de Instagram" + (" (cuenta privada)" if estado == "privada" else "")
    revision = RevisionRed("instagram", True, f"https://www.instagram.com/{datos['usuario']}/", ultima,
                           publicaciones, videos, datos["seguidores"], anterior[0] if anterior else None,
                           nota + (f"; {anterior[1]}" if anterior and anterior[1] else ""))
    guardar_revision(con, empresa_id, [revision], autor=AUTOR_EXTENSION)


def guardar(con: sqlite3.Connection, empresa_id: int, usuario: str, cuerpo: dict, hoy: date | None = None) -> str:
    """Guarda lo que leyó la extensión y, si hay cifras de una cuenta que es de la empresa, la revisión de
    Instagram. Una cuenta propuesta por la búsqueda por el nombre se confirma sola si su teléfono sale en el
    perfil; si no, sus cifras se guardan pero no cuentan hasta que una persona la confirme. Devuelve un resumen."""
    from radar.instagram_busqueda import confirmar_si_coincide, estado_candidata, proponer_web

    hoy = hoy or date.today()
    if not USUARIO_VALIDO.fullmatch(usuario or ""):
        raise ErrorRadar("Usuario de Instagram no válido")
    if con.execute("SELECT 1 FROM empresas WHERE id = ?", (empresa_id,)).fetchone() is None:
        raise ErrorRadar("No existe esa empresa")
    estado, datos = validar(usuario, cuerpo, hoy)
    candidata = estado_candidata(con, empresa_id, usuario)
    if estado == "no_existe":
        resumen = "la cuenta no existe: a revisar a mano"
        if candidata == "propuesta":
            with con:
                con.execute("UPDATE instagram_candidatos SET resultado = 'descartada', detalle = 'la cuenta no existe'"
                            " WHERE empresa_id = ? AND LOWER(usuario) = LOWER(?)", (empresa_id, usuario))
            resumen = "la cuenta propuesta no existe: descartada"
    else:
        medios = datos["medios"]
        ultima = date.fromisoformat(medios[0]["fecha"]) if medios else None
        recientes = [m for m in medios if (hoy - date.fromisoformat(m["fecha"])).days <= 90]
        if estado == "privada":
            resumen = f"cuenta privada · {datos['seguidores']} seguidores · {datos['publicaciones']} publicaciones"
        else:
            mas = " o más" if datos["parcial"] and recientes and len(recientes) == len(medios) else ""
            resumen = (f"{datos['seguidores']} seguidores · {len(recientes)}{mas} publicaciones y"
                       f" {sum(m['video'] for m in recientes)} reels en 90 días · última {ultima or 'ninguna'}")
        if candidata == "propuesta" and (motivo := confirmar_si_coincide(con, empresa_id, usuario, datos,
                                                                         _telefono(cuerpo))):
            candidata = "confirmada"
            resumen += f" · confirmada: {motivo}"
        if candidata in (None, "confirmada"):
            guardar_revision_de(con, empresa_id, estado, datos, hoy)
        else:
            resumen += " · propuesta por su nombre: confírmala en el panel (Buscar webs)"
        if hecho := proponer_web(con, empresa_id, usuario, datos.get("web"), candidata in (None, "confirmada")):
            resumen += f" · {hecho}"
    with con:
        con.execute("INSERT INTO instagram_lecturas (empresa_id, usuario, resultado, detalle, leida_en, datos_json)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (empresa_id, usuario, estado, resumen, ahora(),
                     json.dumps(datos, ensure_ascii=False) if datos else None))
    return resumen
