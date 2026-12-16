"""Derecho de supresión (docs/05_cumplimiento.md): `radar olvidar --email persona@ejemplo.es`.

- Borra a la persona de ese email, todos sus emails y las observaciones de contacto de su empresa
  (se recalculan con `radar decisores`).
- Borra también lo que trajeron de ella otras fuentes (tabla candidatos: CSV, BORME y Hunter), para
  que `radar decisores` no la vuelva a elegir. Una consulta nueva con `--forzar` podría traerla otra
  vez; su email sigue excluido.
- Borra de la caché las páginas de esa empresa que la nombran o llevan el email (también la portada:
  hasta repetir el perfil, esa empresa queda sin contenido para las señales).
- Quita sus filas de los CSV ya exportados (y su nombre y email de completo.csv).
- Deja solo el email en la lista de exclusión, para no volver a contactarla. Como un email excluido
  hace que `radar decisores` descarte a su persona, no vuelve a aparecer aunque siga en la web.
"""

import csv
import io
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from radar import emails as em
from radar.db import ahora
from radar.descarga.cache import Cache
from radar.exclusion import anadir
from radar.exportar import carpeta_exportaciones
from radar.nombres import Nombre, misma_persona, sin_tildes

SENALES_DE_CONTACTO = ("CONTACT_FOUND", "DECISION_MAKER_TITLE", "LIKELY_OWNER", "EMAIL_PATTERN", "EMAIL_STATUS")


@dataclass
class ResumenOlvido:
    encontrado: bool = False
    personas: int = 0
    candidatos: int = 0  # de otras fuentes (CSV, BORME, Hunter)
    emails: int = 0
    observaciones: int = 0
    paginas: int = 0  # páginas en caché borradas
    portada_borrada: bool = False
    archivos: list[str] = field(default_factory=list)  # CSV corregidos
    ya_excluido: bool = False


def _normalizado(texto: str) -> str:
    return " ".join(sin_tildes(texto).split())


def _limpiar_csv(ruta: Path, emails: set[str], nombres: set[str], dominio: str | None) -> bool:
    """Quita las filas cuyo email sea uno de `emails`; en las filas con uno de esos emails o de la empresa
    (`dominio`), vacía las celdas con el email o el nombre. Un homónimo de otra empresa no se toca. True si cambió."""
    crudo = ruta.read_bytes()
    bom = crudo.startswith(b"\xef\xbb\xbf")
    texto = crudo.decode("utf-8-sig")
    separador = ";" if texto.split("\n", 1)[0].count(";") > texto.split("\n", 1)[0].count(",") else ","
    filas = list(csv.reader(io.StringIO(texto), delimiter=separador))
    if not filas:
        return False
    cabecera, cambiado, nuevas = filas[0], False, [filas[0]]
    columna_email = cabecera.index("email") if "email" in cabecera else None
    columnas_web = [i for i, c in enumerate(cabecera) if c in ("dominio", "website")]
    partes_nombre = [cabecera.index(c) for c in ("first_name", "last_name") if c in cabecera]
    for fila in filas[1:]:
        if columna_email is not None and columna_email < len(fila) and fila[columna_email].strip().lower() in emails:
            cambiado = True
            continue
        celdas = [_normalizado(c.lstrip("'")) for c in fila]
        de_la_persona = bool(emails & set(celdas)) or (
            dominio is not None and any(i < len(fila) and celdas[i] == dominio for i in columnas_web))
        nombre_fila = " ".join(celdas[i] for i in partes_nombre if i < len(fila) and celdas[i])
        if de_la_persona and len(partes_nombre) == 2 and nombre_fila in nombres:
            cambiado = True  # fila del plan B: el genérico de la empresa a la atención de esa persona
            continue
        quitar = emails | nombres if de_la_persona else emails
        limpia = ["" if c in quitar else original for c, original in zip(celdas, fila)]
        cambiado |= limpia != fila
        nuevas.append(limpia)
    if cambiado:
        salida = io.StringIO()
        csv.writer(salida, delimiter=separador, lineterminator="\r\n").writerows(nuevas)
        temporal = ruta.with_suffix(".tmp")
        temporal.write_text(salida.getvalue(), encoding="utf-8-sig" if bom else "utf-8")
        temporal.replace(ruta)
    return cambiado


def _borrar_candidatos(con: sqlite3.Connection, empresa_id: int, persona: sqlite3.Row, emails: set[str]) -> int:
    """Candidatos de la empresa que son esa persona (por nombre o por email)."""
    nombre = Nombre(persona["nombre_completo"], persona["nombre"] or "", persona["apellido1"] or "",
                    persona["apellido2"])
    borrar = []
    for c in con.execute("SELECT * FROM candidatos WHERE empresa_id = ?", (empresa_id,)).fetchall():
        otro = Nombre(c["nombre_completo"], c["nombre"], c["apellido1"], c["apellido2"])
        if (c["email"] or "") in emails or misma_persona(nombre, otro) or sin_tildes(c["nombre_completo"]) == nombre.clave:
            borrar.append(c["id"])
    for candidato_id in borrar:
        con.execute("DELETE FROM candidatos WHERE id = ?", (candidato_id,))
    return len(borrar)


def olvidar(con: sqlite3.Connection, cache: Cache, email: str) -> ResumenOlvido:
    email = email.strip().lower()
    resumen = ResumenOlvido()
    fila = con.execute("SELECT * FROM emails WHERE email = ?", (email,)).fetchone()
    nombres: list[str] = []
    with con:
        resumen.candidatos = con.execute("DELETE FROM candidatos WHERE email = ?", (email,)).rowcount
        con.execute("DELETE FROM emails_buscador WHERE email = ?", (email,))  # radar buscar-emails
        if fila is not None:
            resumen.encontrado = True
            empresa_id = fila["empresa_id"]
            dominio = con.execute("SELECT dominio FROM empresas WHERE id = ?", (empresa_id,)).fetchone()[0]
            persona_id = fila["persona_id"]
            if persona_id is None:  # un genérico: si se exportó a la atención de alguien (plan B), también esa persona
                dirigido = con.execute("SELECT persona_id FROM exportaciones WHERE email_id = ? AND persona_id IS NOT"
                                       " NULL ORDER BY id DESC LIMIT 1", (fila["id"],)).fetchone()
                persona_id = dirigido[0] if dirigido else None
            persona = (con.execute("SELECT * FROM personas WHERE id = ?", (persona_id,)).fetchone()
                       if persona_id is not None else None)
            ids_email, otros = [fila["id"]], []
            if persona is not None:
                nombres.append(persona["nombre_completo"])
                ids_email += [f[0] for f in con.execute("SELECT id FROM emails WHERE persona_id = ? AND id != ?",
                                                        (persona["id"], fila["id"]))]
                otros = [f[0] for f in con.execute(
                    "SELECT email FROM emails WHERE persona_id = ? AND email != ?", (persona["id"], email))]
            marcas = ",".join("?" * len(ids_email))
            resumen.emails = con.execute(f"DELETE FROM emails WHERE id IN ({marcas})", ids_email).rowcount
            if persona is not None:
                resumen.personas = con.execute("DELETE FROM personas WHERE id = ?", (persona["id"],)).rowcount
                resumen.candidatos += _borrar_candidatos(con, empresa_id, persona, {email, *otros})
                if fila["persona_id"] is None:  # por el genérico: sus emails también quedan excluidos
                    for otro in otros:
                        anadir(con, "email", otro, "derecho de supresión (plan B)", "olvidar")
            marcas = ",".join("?" * len(SENALES_DE_CONTACTO))
            resumen.observaciones = con.execute(
                f"DELETE FROM observaciones WHERE empresa_id = ? AND senal IN ({marcas})",
                (empresa_id, *SENALES_DE_CONTACTO)).rowcount
            # Caché: páginas de la empresa que nombran a la persona o llevan alguno de sus emails.
            buscados_email = {email, *otros}
            buscados_nombre = [_normalizado(n) for n in nombres]
            for p in con.execute("SELECT id, tipo, ruta_cache FROM paginas WHERE empresa_id = ? AND ruta_cache IS NOT NULL",
                                 (empresa_id,)).fetchall():
                contenido = cache.leer(p["ruta_cache"])
                if not contenido:
                    continue
                texto = contenido.decode("utf-8", "replace")
                if buscados_email & set(em.extraer_emails(texto)) or any(
                        n and n in _normalizado(texto) for n in buscados_nombre):
                    con.execute("UPDATE paginas SET ruta_cache = NULL WHERE ruta_cache = ?", (p["ruta_cache"],))
                    archivo = cache.carpeta_datos / p["ruta_cache"]
                    if archivo.exists():
                        archivo.unlink()
                    resumen.paginas += 1
                    resumen.portada_borrada |= p["tipo"] == "portada"
        else:
            otros, dominio = [], None
        resumen.ya_excluido = not anadir(con, "email", email, "derecho de supresión", "olvidar")
        con.execute("INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
                    " VALUES ('olvidar', NULL, ?, ?, ?, 0, NULL)", (ahora(), ahora(), resumen.personas))

    resumen.encontrado |= resumen.candidatos > 0  # solo estaba entre lo que trajo otra fuente (Hunter)

    # CSV exportados: filas con el email y celdas con el nombre o el email.
    emails_quitar = {email, *otros}
    nombres_quitar = {_normalizado(n) for n in nombres}
    carpeta = carpeta_exportaciones()
    if carpeta.exists():
        for ruta in sorted(carpeta.rglob("*.csv")):
            if _limpiar_csv(ruta, emails_quitar, nombres_quitar, dominio):
                resumen.archivos.append(ruta.as_posix())
    return resumen
