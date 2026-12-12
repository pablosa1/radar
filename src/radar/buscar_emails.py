"""Emails en los resultados del buscador (`radar buscar-emails`; docs/03, «Emails en los resultados del buscador»).

Decisión del usuario del 2026-12-12: para las empresas sin ningún email, una búsqueda en SerpApi (1 crédito) y,
de los textos de los resultados (título y fragmento: Facebook, directorios, foros…), los emails que son suyos:
- con dominio, se busca `"@dominio"` y solo valen los emails de su dominio o de su misma marca;
- sin dominio, por su teléfono (nunca el de un agente individual: es el de una persona) o, sin teléfono, por su
  nombre y municipio; solo valen los emails que llevan su nombre (en la parte local o en el dominio).
Radar no visita las páginas de los resultados: solo lee la respuesta de SerpApi.

Lo encontrado se guarda en `emails_buscador` y llega a `emails` como genérico (fuente `buscador`): las empresas
con web pasan otra vez por decisores (sin descargar nada) y lo eligen con las reglas de siempre; las demás se
quedan con el mejor. Si el email es de un dominio propio y la empresa no tiene web, ese dominio se propone como
su web (se comprueba sola con `radar buscar-web`).
"""

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Callable

from radar import emails as em
from radar.db import ahora
from radar.dominios import plataforma_de
from radar.exclusion import email_excluido, empresas_excluidas
from radar.nombres import sin_tildes

TELEFONO = re.compile(r"\d{9}")


@dataclass
class EmpresaSinEmail:
    id: int
    nombre: str | None
    municipio: str | None
    telefono: str | None
    dominio: str | None
    agente: bool = False


@dataclass
class ResumenEmails:
    consultas: int = 0
    creditos: float = 0.0
    con_email: int = 0  # empresas con algún email suyo en los resultados
    emails: int = 0
    webs_propuestas: int = 0
    genericos_nuevos: int = 0  # empresas sin web que ya tienen genérico
    errores: int = 0
    parada: str | None = None
    sin_hacer: int = 0
    por_metodo: dict[str, int] = field(default_factory=dict)


def _digitos(telefono: str | None) -> str | None:
    d = re.sub(r"\D", "", telefono or "")
    d = d[2:] if d.startswith("34") and len(d) == 11 else d
    return d if TELEFONO.fullmatch(d) else None


def por_buscar(con: sqlite3.Connection, lote_id: int) -> list[EmpresaSinEmail]:
    """Empresas del lote sin ningún email utilizable que aún no se han buscado: ni excluidas ni fichas vacías o
    edificios (FICHA_SIN_DATOS, NO_ES_NEGOCIO)."""
    from radar.senales.descarte import fichas_sin_negocio

    fuera = set(empresas_excluidas(con, lote_id)) | fichas_sin_negocio(con, lote_id)
    agentes = {f[0] for f in con.execute("SELECT empresa_id FROM observaciones WHERE senal = 'AGENTE_INDIVIDUAL'"
                                         " AND valor_json = 'true'")}
    filas = con.execute(
        "SELECT e.id, e.nombre, e.municipio, e.telefono, e.dominio FROM lote_empresas le"
        " JOIN empresas e ON e.id = le.empresa_id WHERE le.lote_id = ?"
        " AND NOT EXISTS (SELECT 1 FROM emails m WHERE m.empresa_id = e.id"
        "                 AND COALESCE(m.estado_verificacion, '') != 'invalido')"
        " AND NOT EXISTS (SELECT 1 FROM busquedas_email b WHERE b.empresa_id = e.id AND b.estado = 'hecha')"
        " ORDER BY e.id", (lote_id,)).fetchall()
    return [EmpresaSinEmail(f["id"], f["nombre"], f["municipio"], f["telefono"], f["dominio"], f["id"] in agentes)
            for f in filas if f["id"] not in fuera and (f["dominio"] or f["nombre"])]


def consulta_de(e: EmpresaSinEmail) -> tuple[str, str]:
    """(método, lo que se busca)."""
    if e.dominio:
        return "dominio", f'"@{e.dominio}"'
    d = _digitos(e.telefono)
    if d and not e.agente:
        return "telefono", " OR ".join(f'"{f}"' for f in (d, f"{d[:3]} {d[3:5]} {d[5:7]} {d[7:]}", f"{d[:3]} {d[3:6]} {d[6:]}"))
    nombre = (e.nombre or "").replace('"', "").strip()
    return "nombre", " ".join(x for x in (f'"{nombre}"', (e.municipio or "").strip(), "email") if x.strip())


def claves_del_nombre(nombre: str | None) -> set[str]:
    """Palabras del nombre que lo identifican: 4 letras o más, sin las del sector ni las corrientes
    («Inmobiliaria Fresneda» → {fresneda})."""
    datos = em.datos()
    comunes = set(em.palabras_sector()) | set(datos["palabras_corrientes"]) | set(datos["palabras_no_marca"])
    return {p for p in re.findall(r"[a-z0-9]+", sin_tildes(nombre or "").lower()) if len(p) >= 4 and p not in comunes}


def es_suyo(email: str, e: EmpresaSinEmail, metodo: str) -> bool:
    """Si el email de un resultado es de la empresa: de su dominio (o de su misma marca) cuando se buscó por el
    dominio; con su nombre en la parte local o en el dominio, si no."""
    from radar.decisores import _buzon_util, _misma_marca

    dominio = em.dominio_de(email)
    if plataforma_de(dominio) or not _buzon_util(email):
        return False
    if metodo == "dominio":
        return _misma_marca(dominio, e.dominio)
    partes = [em.local_de(email), dominio.split(".")[0]]
    palabras = {w for p in partes for w in re.split(r"[^a-z0-9]+", p) if w}
    juntos = [re.sub(r"[^a-z0-9]", "", p) for p in partes]
    # Una palabra de 4 letras solo como palabra entera o al principio («loga» en interiorismo.loga@, no «sole» en
    # consolestudio@); las más largas, en cualquier sitio.
    return any(c in palabras or any(j.startswith(c) for j in juntos) if len(c) == 4 else any(c in j for j in juntos)
               for c in claves_del_nombre(e.nombre))


def emails_de_resultados(enlaces: list[dict], e: EmpresaSinEmail, metodo: str) -> list[tuple[str, str | None]]:
    """(email, página) de los suyos, en el orden de los resultados y sin repetir."""
    vistos: dict[str, str | None] = {}
    for enlace in enlaces:
        texto = f"{enlace.get('title') or ''} {enlace.get('snippet') or ''}"
        for email in em.extraer_emails(texto):
            if email not in vistos and es_suyo(email, e, metodo):
                vistos[email] = enlace.get("link")
    return list(vistos.items())


def _proponer_web(con: sqlite3.Connection, e: EmpresaSinEmail, email: str) -> bool:
    """El dominio de su email como su web, si no tiene y no es un correo gratuito ni la web de otra empresa."""
    dominio = em.dominio_de(email)
    if e.dominio or em.es_gratuito(email) or plataforma_de(dominio):
        return False
    if con.execute("SELECT 1 FROM empresas WHERE dominio = ? AND id != ?", (dominio, e.id)).fetchone():
        return False
    if con.execute("SELECT 1 FROM webs_buscadas WHERE empresa_id = ? AND dominio = ?", (e.id, dominio)).fetchone():
        return False
    con.execute("INSERT INTO webs_buscadas (empresa_id, dominio, resultado, detalle, metodo, buscada_en)"
                " VALUES (?, ?, 'por_confirmar', ?, 'buscador', ?)",
                (e.id, dominio, f"dominio de su email {email} (resultados del buscador)", ahora()))
    return True


def ejecutar(con: sqlite3.Connection, lote_id: int, empresas: list[EmpresaSinEmail], api, *, max_creditos: float,
             avisar: Callable[[EmpresaSinEmail, list[str]], None] = lambda *_: None) -> ResumenEmails:
    """Una búsqueda por empresa hasta `max_creditos`; guarda los emails suyos y la búsqueda hecha."""
    from radar.fuentes.cliente import ErrorFuente, SinCreditos, TiempoAgotado

    resumen = ResumenEmails()
    for i, e in enumerate(empresas):
        if resumen.creditos + 1 > max_creditos:
            resumen.parada, resumen.sin_hacer = f"se alcanzó el límite de {max_creditos:g} créditos", len(empresas) - i
            break
        metodo, consulta = consulta_de(e)
        try:
            resultado = api.buscar(consulta)
        except TiempoAgotado:  # pudo cobrarse: se cuenta, y la empresa se vuelve a buscar otro día
            resumen.consultas += 1
            resumen.creditos += 1
            resumen.errores += 1
            with con:
                _guardar_busqueda(con, lote_id, e, metodo, consulta, 0, "error", 1.0)
            continue
        except ErrorFuente as error:
            resumen.parada = f"sin créditos: {error}" if isinstance(error, SinCreditos) else str(error)
            resumen.errores += not isinstance(error, SinCreditos)
            resumen.sin_hacer = len(empresas) - i
            break
        resumen.consultas += 1
        resumen.creditos += resultado.creditos
        resumen.por_metodo[metodo] = resumen.por_metodo.get(metodo, 0) + 1
        encontrados = [(m, url) for m, url in emails_de_resultados(resultado.enlaces, e, metodo)
                       if not email_excluido(con, m)]
        with con:
            _guardar_busqueda(con, lote_id, e, metodo, consulta, len(resultado.enlaces), "hecha", resultado.creditos)
            for email, url in encontrados:
                con.execute("INSERT OR IGNORE INTO emails_buscador (empresa_id, email, url, encontrado_en)"
                            " VALUES (?, ?, ?, ?)", (e.id, email, url, ahora()))
            if encontrados:
                resumen.webs_propuestas += _proponer_web(con, e, encontrados[0][0])
        resumen.con_email += bool(encontrados)
        resumen.emails += len(encontrados)
        avisar(e, [m for m, _u in encontrados])
    return resumen


def _guardar_busqueda(con, lote_id, e, metodo, consulta, resultados, estado, creditos) -> None:
    con.execute("INSERT OR REPLACE INTO busquedas_email (empresa_id, metodo, consulta, resultados, estado, buscada_en)"
                " VALUES (?, ?, ?, ?, ?, ?)", (e.id, metodo, consulta[:300], resultados, estado, ahora()))
    con.execute("INSERT INTO creditos (verificador, email_id, cantidad, lote_id, gastado_en)"
                " VALUES ('serpapi', NULL, ?, ?, ?)", (creditos, lote_id, ahora()))


def emails_del_buscador(con: sqlite3.Connection, empresa_id: int) -> list[str]:
    return [f[0] for f in con.execute("SELECT email FROM emails_buscador WHERE empresa_id = ? ORDER BY id",
                                      (empresa_id,))]


def genericos_sin_dominio(con: sqlite3.Connection, lote_id: int,
                          avisar: Callable[[str, str], None] = lambda *_: None) -> int:
    """Empresas sin web y sin ningún email, con emails suyos del buscador: se guarda el mejor como genérico
    (fuente `buscador`). Las que tienen dominio lo reciben al pasar por decisores. Devuelve cuántos nuevos."""
    nuevos = 0
    filas = con.execute(
        "SELECT DISTINCT e.id, e.nombre FROM emails_buscador b JOIN empresas e ON e.id = b.empresa_id"
        " JOIN lote_empresas le ON le.empresa_id = e.id AND le.lote_id = ?"
        " WHERE e.dominio IS NULL AND NOT EXISTS (SELECT 1 FROM emails m WHERE m.empresa_id = e.id)",
        (lote_id,)).fetchall()
    for f in filas:
        candidatos = [m for m in emails_del_buscador(con, f["id"]) if not email_excluido(con, m)]
        libres = [m for m in candidatos if not con.execute("SELECT 1 FROM emails WHERE email = ?", (m,)).fetchone()]
        if not libres:
            if candidatos:
                avisar(f["nombre"] or "?", f"{candidatos[0]} ya es de otra empresa")
            continue
        elegido = em.mejor_generico(libres) or libres[0]
        with con:
            con.execute("INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, patron, fuente)"
                        " VALUES (?, NULL, ?, 'generico', 'publicado', NULL, 'buscador')", (f["id"], elegido))
        nuevos += 1
    return nuevos


def con_dominio_y_emails(con: sqlite3.Connection, lote_id: int) -> tuple[list[int], list[int]]:
    """(con web leída, con web que no se puede leer) entre las empresas con dominio y emails del buscador: las
    primeras pasan otra vez por decisores; las segundas, por el genérico sin web (como la columna Email del CSV)."""
    filas = con.execute(
        "SELECT DISTINCT e.id, e.estado_perfil FROM emails_buscador b JOIN empresas e ON e.id = b.empresa_id"
        " JOIN lote_empresas le ON le.empresa_id = e.id AND le.lote_id = ? WHERE e.dominio IS NOT NULL",
        (lote_id,)).fetchall()
    return ([f["id"] for f in filas if f["estado_perfil"] == "ok"],
            [f["id"] for f in filas if f["estado_perfil"] != "ok"])
