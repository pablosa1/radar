"""Fase 6: exportar (docs/01_especificacion.md, apartado 9). Tres archivos en exportaciones/<lote>/, cuatro
con el plan B:

1. smartlead.csv: grupos de `exportar_grupos` (por defecto A y B) con el contacto listo, una fila por persona. La columna `redes`
   lleva lo que anotó el estudio de redes (vacía si no se revisó), para que el email hable de ellas. Solo emails
   `verificado` (o `arriesgado` si la ficha lo acepta), nunca uno excluido, inválido, desconocido o sin
   verificar; y no se repite un email ya exportado en otra ocasión (salvo con `repetir`). Para Smartlead:
   separado por comas, UTF-8 sin BOM.
2. completo.csv: todas las empresas, con todas las señales, personas, emails, estados y motivos.
3. descartes.csv: las descartadas y por qué.
4. smartlead_generico.csv, solo si la ficha tiene `alternativa_generico` (plan B): una fila por empresa
   sin email de persona utilizable, con su genérico verificado y el nombre de quien decide, para una
   campaña aparte ("¿Podéis hacérselo llegar a Juan?"). Mismas columnas y reglas que smartlead.csv.
   Una persona a la que ya se escribió por un camino no sale por el otro.
completo y descartes son para Excel en español: separados por punto y coma, UTF-8 con BOM, y una
celda que empiece por = + - @ lleva un apóstrofo delante (no se ejecuta como fórmula).

Se puntúa siempre antes de exportar, para no exportar grupos de una puntuación vieja. Cada email que
sale en smartlead.csv queda registrado en la tabla exportaciones. Si ya había un smartlead.csv, se
guarda como smartlead-<fecha>.csv antes de escribir el nuevo (puede no estar subido todavía).
"""

import csv
import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from radar.db import ahora
from radar.datos_email import datos_para_email
from radar.decisores import ETIQUETAS_FUENTE
from radar.errores import ErrorRadar
from radar.estudio_redes import resumen_redes
from radar.puntuacion import EmailEmpresa, Puntuacion, puntuar, utilizables

COLUMNAS_SMARTLEAD = ["email", "first_name", "last_name", "company_name", "website", "cargo", "grupo",
                      "senal_principal", "evidencia", "redes", "municipio", "servicio", "plantilla", "dato_1", "dato_2",
                      "oferta_entrada", "sector", "origen_contacto"]
PERSONAS_EN_COMPLETO = 2
ARCHIVO_ALTERNATIVA = "smartlead_generico.csv"


def carpeta_exportaciones() -> Path:
    return Path(os.environ.get("RADAR_EXPORTACIONES", "exportaciones"))


@dataclass
class ResumenExportacion:
    carpeta: str = ""
    grupos: dict = field(default_factory=dict)
    filas_smartlead: int = 0
    ya_exportados: int = 0  # emails que ya salieron antes y no se repiten
    empresas: int = 0
    descartadas: int = 0
    anterior: str | None = None  # nombre con el que se guardó el smartlead.csv anterior
    filas_alternativa: int | None = None  # plan B: filas de smartlead_generico.csv (None si la ficha no lo usa)
    sin_plantilla: int = 0  # filas de smartlead*.csv sin plantilla, si la ficha tiene `plantillas`


def _celda_excel(valor) -> str:
    texto = "" if valor is None else str(valor)
    texto = " ".join(texto.split())  # sin saltos de línea dentro de una celda
    return "'" + texto if texto[:1] in ("=", "+", "-", "@") else texto


def _formatear(valor) -> str:
    if valor is None:
        return "desconocido"
    if valor is True:
        return "sí"
    if valor is False:
        return "no"
    if isinstance(valor, list):
        return ", ".join(map(str, valor)) if valor else "ninguno"
    return str(valor)


def _nombre_carpeta(lote: str) -> str:
    return re.sub(r"[^\w.-]+", "_", lote).strip("._") or "lote"


def _escribir(ruta: Path, columnas: list[str], filas: list[dict], *, excel: bool) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    with temporal.open("w", encoding="utf-8-sig" if excel else "utf-8", newline="") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=columnas, delimiter=";" if excel else ",",
                                  extrasaction="ignore")
        escritor.writeheader()
        for fila in filas:
            escritor.writerow({k: (_celda_excel(v) if excel else ("" if v is None else str(v)))
                               for k, v in fila.items()})
    temporal.replace(ruta)  # nunca queda un CSV a medias


def _guardar_anterior(con: sqlite3.Connection, ruta: Path) -> str | None:
    """Renombra el smartlead.csv anterior con su fecha y actualiza el registro. Devuelve el nombre nuevo."""
    if not ruta.exists():
        return None
    from datetime import datetime

    marca = datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
    destino = ruta.with_name(f"{ruta.stem}-{marca}{ruta.suffix}")
    n = 1
    while destino.exists():
        n += 1
        destino = ruta.with_name(f"{ruta.stem}-{marca}-{n}{ruta.suffix}")
    ruta.replace(destino)
    with con:
        con.execute("UPDATE exportaciones SET archivo = ? WHERE archivo = ?", (destino.as_posix(), ruta.as_posix()))
    return destino.name


def _ya_exportados(con: sqlite3.Connection) -> tuple[set[int], set[int]]:
    """(emails, personas) que ya salieron en algún smartlead.csv o smartlead_generico.csv: un contacto no se
    carga dos veces, ni una persona a la que ya se escribió al genérico (o al revés)."""
    filas = con.execute("SELECT DISTINCT x.email_id, coalesce(x.persona_id, m.persona_id) FROM exportaciones x"
                        " LEFT JOIN emails m ON m.id = x.email_id").fetchall()
    return {f[0] for f in filas if f[0] is not None}, {f[1] for f in filas if f[1] is not None}


def _datos(r: Puntuacion, ficha: dict) -> dict:
    """dato_1 y dato_2: cifras listas para pegar en la plantilla (src/radar/datos_email.py)."""
    datos = datos_para_email(r, ficha) if r.grupo != "descartada" else []
    return {f"dato_{i}": _texto_seguro(datos[i - 1]) if i <= len(datos) else "" for i in (1, 2)}


def _texto_seguro(valor) -> str:
    """Texto sacado de webs, sin caracteres de fórmula al principio (por si se abre en Excel)."""
    return ("" if valor is None else str(valor)).lstrip("=+-@ \t")


def _filas_smartlead(resultados: list[Puntuacion], ficha: dict, ya: set[int], personas_ya: set[int],
                     resumen: ResumenExportacion) -> list[tuple[dict, int, int | None]]:
    grupos = set(ficha.get("exportar_grupos") or ["A", "B"])
    filas = []
    for r in resultados:
        # El grupo es el potencial; solo sale quien tiene el contacto listo (email de persona utilizable). El genérico
        # va por el plan B, a la atención de quien decide (smartlead_generico.csv), nunca aquí.
        if r.grupo not in grupos or r.contacto != "listo":
            continue
        e = r.empresa
        buenos, _arriesgados, _genericos = utilizables(e, ficha)
        validos = ("verificado", "arriesgado") if ficha.get("aceptar_arriesgados") else ("verificado",)
        por_persona: dict[int, EmailEmpresa] = {}
        for m in sorted(buenos, key=lambda m: (m.estado != "verificado", m.origen != "publicado", m.id)):
            por_persona.setdefault(m.persona_id, m)  # un email por persona: el mejor
        elegidos = list(por_persona.values())
        principal = r.senal_principal
        for m in elegidos:
            if m.id in ya or (m.persona_id is not None and m.persona_id in personas_ya):
                resumen.ya_exportados += 1
                continue
            if m.excluido or m.estado not in validos:  # doble comprobación: nunca debería pasar
                raise ErrorRadar(f"Radar iba a exportar un email no utilizable ({m.estado}); se para la exportación")
            persona = e.personas.get(m.persona_id) or {}
            apellidos = " ".join(x for x in (persona.get("apellido1"), persona.get("apellido2")) if x)
            filas.append(({
                "email": m.email,
                "first_name": _texto_seguro(persona.get("nombre")),
                "last_name": _texto_seguro(apellidos),
                "company_name": _texto_seguro(e.fila.get("nombre") or e.fila["dominio"]),
                "website": e.fila["dominio"],
                "cargo": _texto_seguro(persona.get("cargo")),
                "grupo": r.grupo,
                "senal_principal": principal.nombre if principal else "",
                "evidencia": _texto_seguro(principal.evidencia) if principal else "",
                "redes": _texto_seguro(resumen_redes(e.redes)),
                "municipio": _texto_seguro(e.fila.get("municipio")),
                "servicio": r.servicio,
                "plantilla": r.plantilla,
                **_datos(r, ficha),
                "oferta_entrada": r.oferta_entrada,
                "sector": r.sector,
                # De dónde salió el dato, para poder decírselo a la persona (artículo 14 del RGPD, docs/05).
                "origen_contacto": _origen(persona, m),
            }, m.id, m.persona_id))
    return filas


def _filas_alternativa(resultados: list[Puntuacion], ficha: dict, ya: set[int], personas_ya: set[int],
                       resumen: ResumenExportacion) -> list[tuple[dict, int, int]]:
    """Plan B: el genérico verificado, a la atención de quien decide, con el grupo que tendría con su email."""
    grupos = set(ficha.get("exportar_grupos") or ["A", "B"])
    validos = ("verificado", "arriesgado") if ficha.get("aceptar_arriesgados") else ("verificado",)
    filas = []
    for r in resultados:
        if r.alternativa not in grupos or r.alternativa_email is None or r.alternativa_persona is None:
            continue
        e, m, persona = r.empresa, r.alternativa_email, r.alternativa_persona
        if m.id in ya or persona["id"] in personas_ya:
            resumen.ya_exportados += 1
            continue
        if m.excluido or m.estado not in validos or m.tipo != "generico":  # nunca debería pasar
            raise ErrorRadar(f"Radar iba a exportar un genérico no utilizable ({m.estado}); se para la exportación")
        apellidos = " ".join(x for x in (persona.get("apellido1"), persona.get("apellido2")) if x)
        principal = r.senal_principal
        filas.append(({
            "email": m.email,
            "first_name": _texto_seguro(persona.get("nombre")),
            "last_name": _texto_seguro(apellidos),
            "company_name": _texto_seguro(e.fila.get("nombre") or e.fila["dominio"]),
            "website": e.fila["dominio"],
            "cargo": _texto_seguro(persona.get("cargo")),
            "grupo": r.alternativa,
            "senal_principal": principal.nombre if principal else "",
            "evidencia": _texto_seguro(principal.evidencia) if principal else "",
            "redes": _texto_seguro(resumen_redes(e.redes)),
            "municipio": _texto_seguro(e.fila.get("municipio")),
            "servicio": r.servicio,
            "plantilla": r.plantilla,
            **_datos(r, ficha),
            "oferta_entrada": r.oferta_entrada,
            "sector": r.sector,
            "origen_contacto": _origen(persona, m, generico=True),
        }, m.id, persona["id"]))
    return filas


def _origen(persona: dict, email: EmailEmpresa, generico: bool = False) -> str:
    """De dónde salió la persona y, si no es de la misma fuente, su email (en el plan B, el genérico)."""
    origen = ETIQUETAS_FUENTE.get((persona or {}).get("fuente") or "web", ETIQUETAS_FUENTE["web"])
    if generico:
        fuente = f" ({ETIQUETAS_FUENTE[email.fuente]})" if email.fuente in ("hunter", "csv") else ""
        return origen + "; email: genérico de la empresa" + fuente
    if persona and email.fuente in ("hunter", "csv") and persona.get("fuente") != email.fuente:
        origen += "; email: " + ETIQUETAS_FUENTE[email.fuente]
    return origen


def _columnas_extra(resultados: list[Puntuacion]) -> list[str]:
    extra: list[str] = []
    for r in resultados:
        for clave in json.loads(r.empresa.fila.get("extra_json") or "{}"):
            if clave not in extra:
                extra.append(clave)
    return extra


def _base(r: Puntuacion, extra: list[str]) -> dict:
    f = r.empresa.fila
    datos = {"dominio": f["dominio"] or "", "nombre": f["nombre"], "municipio": f["municipio"],
             "provincia": r.provincia or f.get("provincia") or "", "codigo_postal": f.get("codigo_postal"),
             "sector": f["sector"], "empleados": f.get("empleados"), "telefono": f["telefono"], "fuente": f["fuente"],
             "estado_web": f["estado_perfil"] or "pendiente", "tipo_negocio": r.tipo or "", "grupo": r.grupo,
             "contacto": r.contacto, "motivo": r.motivo}
    otras = json.loads(f.get("extra_json") or "{}")
    datos.update({f"csv_{k}": otras.get(k) for k in extra})
    return datos


def _filas_completo(resultados: list[Puntuacion], extra: list[str], ficha: dict) -> tuple[list[str], list[dict]]:
    from radar.senales.catalogo import catalogo

    senales = catalogo()
    columnas = ["dominio", "nombre", "municipio", "provincia", "codigo_postal", "sector", "empleados", "telefono",
                "fuente", "estado_web", "tipo_negocio", "grupo", "contacto", "motivo", "puntos", "servicio",
                "plantilla", "dato_1", "dato_2", "oferta_entrada", "alternativa"]
    for i in range(1, PERSONAS_EN_COMPLETO + 1):
        columnas += [f"persona{i}", f"cargo{i}", f"fuente{i}", f"email{i}", f"estado_email{i}"]
    columnas += ["email_generico", "estado_email_generico"]
    columnas += [f"csv_{k}" for k in extra] + [d.nombre for d in senales.values()]
    filas = []
    for r in resultados:
        e = r.empresa
        fila = _base(r, extra) | {"puntos": r.puntos if r.grupo != "descartada" else "", "servicio": r.servicio,
                                  "plantilla": r.plantilla, **_datos(r, ficha),
                                  "oferta_entrada": r.oferta_entrada, "alternativa": r.alternativa or ""}
        # Nada de una empresa o un email excluidos: ni nombres ni direcciones.
        if not e.excluida:
            # Quien tiene un email excluido (pidió la baja) no sale, ni su nombre.
            con_baja = {m.persona_id for m in e.emails if m.excluido and m.persona_id is not None}
            personas = sorted((p for p in e.personas.values() if p["id"] not in con_baja),
                              key=lambda p: (p["prioridad_cargo"] or 99, p["id"]))
            for i, p in enumerate(personas[:PERSONAS_EN_COMPLETO], start=1):
                emails = [m for m in e.emails if m.persona_id == p["id"] and not m.excluido]
                mejor = min(emails, key=lambda m: (m.estado != "verificado", m.estado is None, m.id), default=None)
                fila |= {f"persona{i}": p["nombre_completo"], f"cargo{i}": p["cargo"],
                         f"fuente{i}": ETIQUETAS_FUENTE.get(p.get("fuente") or "web", p.get("fuente")),
                         f"email{i}": mejor.email if mejor else "",
                         f"estado_email{i}": (mejor.estado or "sin verificar") if mejor else ""}
            generico = next((m for m in e.emails if m.tipo == "generico" and not m.excluido), None)
            if generico:
                fila |= {"email_generico": generico.email,
                         "estado_email_generico": generico.estado or "sin verificar"}
        for id_senal, d in senales.items():
            s = e.senales.get(id_senal)
            fila[d.nombre] = _formatear(s.valor) if s else ""
        filas.append(fila)
    return columnas, filas


def exportar(con: sqlite3.Connection, lote_id: int, lote: str, ficha: dict, cliente: str, *,
             repetir: bool = False) -> ResumenExportacion:
    resultados = puntuar(con, lote_id, ficha, cliente)
    carpeta = carpeta_exportaciones() / _nombre_carpeta(lote)
    resumen = ResumenExportacion(carpeta=str(carpeta), empresas=len(resultados))
    for r in resultados:
        resumen.grupos[r.grupo] = resumen.grupos.get(r.grupo, 0) + 1
    resumen.descartadas = resumen.grupos.get("descartada", 0)

    ya, personas_ya = (set(), set()) if repetir else _ya_exportados(con)
    smartlead = _filas_smartlead(resultados, ficha, ya, personas_ya, resumen)
    alternativa = (_filas_alternativa(resultados, ficha, ya, personas_ya, resumen)
                   if ficha.get("alternativa_generico") else None)
    if ficha.get("plantillas"):
        resumen.sin_plantilla = sum(not f["plantilla"] for f, _e, _p in smartlead + (alternativa or []))
    extra = _columnas_extra(resultados)
    columnas_completo, completo = _filas_completo(resultados, extra, ficha)
    descartadas = [r for r in resultados if r.grupo == "descartada"]
    columnas_descartes = ["dominio", "nombre", "municipio", "provincia", "codigo_postal", "sector", "empleados",
                          "telefono", "fuente", "estado_web", "motivo"]
    columnas_descartes += [f"csv_{k}" for k in extra]

    # Primero se calcula todo; solo entonces se aparta el smartlead.csv anterior y se escriben los nuevos.
    resumen.anterior = _guardar_anterior(con, carpeta / "smartlead.csv")
    _escribir(carpeta / "smartlead.csv", COLUMNAS_SMARTLEAD, [f for f, _e, _p in smartlead], excel=False)
    if alternativa is not None:
        _guardar_anterior(con, carpeta / ARCHIVO_ALTERNATIVA)
        _escribir(carpeta / ARCHIVO_ALTERNATIVA, COLUMNAS_SMARTLEAD, [f for f, _e, _p in alternativa], excel=False)
        resumen.filas_alternativa = len(alternativa)
    _escribir(carpeta / "completo.csv", columnas_completo, completo, excel=True)
    _escribir(carpeta / "descartes.csv", columnas_descartes, [_base(r, extra) for r in descartadas], excel=True)
    resumen.filas_smartlead = len(smartlead)

    momento = ahora()
    registro = [((carpeta / "smartlead.csv").as_posix(), smartlead),
                ((carpeta / ARCHIVO_ALTERNATIVA).as_posix(), alternativa or [])]
    with con:
        con.executemany(
            "INSERT INTO exportaciones (lote_id, archivo, email_id, persona_id, exportada_en) VALUES (?, ?, ?, ?, ?)",
            [(lote_id, archivo, email_id, persona_id, momento) for archivo, filas in registro
             for _f, email_id, persona_id in filas])
        con.execute(
            "INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
            " VALUES ('exportar', ?, ?, ?, ?, 0, ?)",
            (lote_id, momento, ahora(), len(resultados),
             json.dumps(resumen.__dict__, ensure_ascii=False)))
    return resumen
