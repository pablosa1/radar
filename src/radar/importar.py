"""Importación de un CSV de empresas a un lote.

- Codificación UTF-8 (con o sin BOM) o Windows-1252, y separador `,` `;` o tabulador: se detectan solos.
- Columna obligatoria `web`. Reconocidas: nombre, municipio, sector, telefono, fuente, provincia,
  codigo_postal (o cp) y empleados (o trabajadores, plantilla); ver ALIAS.
  El resto de columnas se guarda tal cual.
- Mismo dominio dos veces en el archivo = una empresa. Dominio ya conocido de otro lote = se reutiliza.
- Filas sin web, con web inválida o con una red social como web: estado `sin_web`.
- Importar dos veces el mismo archivo en el mismo lote no duplica nada.
"""

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path

from radar.csv_entrada import clave_columna, leer_csv
from radar.db import ahora
from radar.dominios import normalizar_dominio, plataforma_de
from radar.errores import ErrorRadar
from radar.exclusion import contar_excluidas

COLUMNAS_RECONOCIDAS = ("nombre", "municipio", "sector", "telefono", "fuente", "provincia", "codigo_postal",
                        "empleados")
# Otros nombres de columna (ya pasados por clave_columna: minúsculas, sin tildes, "_" por espacios).
ALIAS = {
    "codigo_postal": ("cp", "c.p.", "c_p", "cod_postal", "postal"),
    "empleados": ("n_empleados", "no_empleados", "num_empleados", "numero_de_empleados", "n.o_empleados",
                  "trabajadores", "plantilla"),
    "municipio": ("localidad", "poblacion", "ciudad"),
    "telefono": ("tel", "tlf", "movil"),
}
ALIAS_WEB = ("web", "pagina_web", "sitio_web", "website", "url")


@dataclass
class ResumenImportacion:
    lote: str
    archivo: str
    separador: str
    codificacion: str
    filas: int = 0
    empresas_nuevas: int = 0
    empresas_reutilizadas: int = 0
    duplicadas_en_archivo: int = 0
    ya_en_lote: int = 0
    sin_web: int = 0
    excluidas: int = 0
    motivos_sin_web: dict[str, int] = field(default_factory=dict)

    @property
    def empresas_con_web(self) -> int:
        return self.empresas_nuevas + self.empresas_reutilizadas


def id_de_lote(con: sqlite3.Connection, nombre: str) -> int:
    fila = con.execute("SELECT id FROM lotes WHERE nombre = ?", (nombre,)).fetchone()
    if fila is None:
        raise ErrorRadar(f"No existe el lote '{nombre}'. Mira los que hay con: radar estado")
    return fila["id"]


def obtener_o_crear_lote(con: sqlite3.Connection, nombre: str, cliente: str, archivo: str) -> int:
    fila = con.execute("SELECT id, cliente FROM lotes WHERE nombre = ?", (nombre,)).fetchone()
    if fila:
        if fila["cliente"] != cliente:
            raise ErrorRadar(
                f"El lote '{nombre}' ya existe y es del cliente '{fila['cliente']}', no de '{cliente}'"
            )
        return fila["id"]
    cursor = con.execute(
        "INSERT INTO lotes (nombre, cliente, archivo_origen, creado_en) VALUES (?, ?, ?, ?)",
        (nombre, cliente, archivo, ahora()),
    )
    return cursor.lastrowid


def importar_csv(con: sqlite3.Connection, ruta: Path, cliente: str, nombre_lote: str) -> ResumenImportacion:
    lectura = leer_csv(ruta)
    claves = {clave_columna(c): c for c in lectura.columnas}
    columna_web = next((claves[a] for a in ALIAS_WEB if a in claves), None)
    if columna_web is None:
        raise ErrorRadar(
            f"El archivo no tiene columna 'web'. Columnas encontradas: {', '.join(lectura.columnas)}"
        )
    reconocidas = {}
    for clave in COLUMNAS_RECONOCIDAS:
        nombre = next((a for a in (clave, *ALIAS.get(clave, ())) if a in claves), None)
        if nombre is not None:
            reconocidas[clave] = claves[nombre]
    usadas = {columna_web, *reconocidas.values()}

    resumen = ResumenImportacion(nombre_lote, ruta.name, lectura.separador, lectura.codificacion)
    inicio = ahora()
    vistos_en_archivo: set[str] = set()

    with con:  # una sola transacción: o se importa todo o nada
        lote_id = obtener_o_crear_lote(con, nombre_lote, cliente, ruta.name)

        for fila in lectura.filas:
            resumen.filas += 1
            datos = {clave: fila[col] or None for clave, col in reconocidas.items()}
            extra = {col: val for col, val in fila.items() if col not in usadas and val}
            fila_json = json.dumps(fila, ensure_ascii=False)

            dominio = normalizar_dominio(fila[columna_web])
            motivo = None
            if dominio is None:
                motivo = "sin web" if not fila[columna_web] else "web inválida"
            elif plataforma := plataforma_de(dominio):
                motivo = f"red social o directorio ({plataforma})"
                dominio = None

            if dominio is None:
                if _guardar_sin_web(con, lote_id, datos, extra, fila_json):
                    resumen.sin_web += 1
                    resumen.motivos_sin_web[motivo] = resumen.motivos_sin_web.get(motivo, 0) + 1
                else:
                    resumen.ya_en_lote += 1
                continue

            if dominio in vistos_en_archivo:
                resumen.duplicadas_en_archivo += 1
                continue
            vistos_en_archivo.add(dominio)

            empresa_id, nueva = _guardar_empresa(con, dominio, datos, extra)
            enlazada = con.execute(
                "INSERT OR IGNORE INTO lote_empresas (lote_id, empresa_id, fila_original_json) VALUES (?, ?, ?)",
                (lote_id, empresa_id, fila_json),
            ).rowcount
            if not enlazada:
                resumen.ya_en_lote += 1
            elif nueva:
                resumen.empresas_nuevas += 1
            else:
                resumen.empresas_reutilizadas += 1

        resumen.excluidas = contar_excluidas(con, lote_id)
        con.execute(
            "INSERT INTO ejecuciones (fase, lote_id, inicio, fin, procesadas, errores, resumen_json)"
            " VALUES ('importar', ?, ?, ?, ?, 0, ?)",
            (lote_id, inicio, ahora(), resumen.filas, json.dumps(asdict(resumen), ensure_ascii=False)),
        )
    return resumen


def _guardar_empresa(con, dominio, datos, extra) -> tuple[int, bool]:
    """Crea la empresa o, si el dominio ya existe, solo rellena los campos que estaban vacíos."""
    fila = con.execute("SELECT id, extra_json FROM empresas WHERE dominio = ?", (dominio,)).fetchone()
    if fila is None:
        cursor = con.execute(
            "INSERT INTO empresas (dominio, nombre, municipio, sector, telefono, fuente, provincia, codigo_postal,"
            " empleados, extra_json, creado_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dominio, *_campos(datos), _json_o_nulo(extra), ahora()),
        )
        return cursor.lastrowid, True

    extra_anterior = json.loads(fila["extra_json"]) if fila["extra_json"] else {}
    con.execute(
        "UPDATE empresas SET nombre = COALESCE(nombre, ?), municipio = COALESCE(municipio, ?),"
        " sector = COALESCE(sector, ?), telefono = COALESCE(telefono, ?), fuente = COALESCE(fuente, ?),"
        " provincia = COALESCE(provincia, ?), codigo_postal = COALESCE(codigo_postal, ?),"
        " empleados = COALESCE(empleados, ?), extra_json = ? WHERE id = ?",
        (*_campos(datos), _json_o_nulo({**extra, **extra_anterior}), fila["id"]),
    )
    return fila["id"], False


def _guardar_sin_web(con, lote_id, datos, extra, fila_json) -> bool:
    """Las filas sin web no tienen dominio con que identificarlas: se reconocen por la fila original.

    Devuelve False si esa misma fila ya estaba en el lote (reimportación o fila repetida).
    """
    ya = con.execute(
        "SELECT 1 FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.dominio IS NULL AND le.fila_original_json = ?",
        (lote_id, fila_json),
    ).fetchone()
    if ya:
        return False
    cursor = con.execute(
        "INSERT INTO empresas (dominio, nombre, municipio, sector, telefono, fuente, provincia, codigo_postal,"
        " empleados, extra_json, estado_perfil, creado_en) VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sin_web', ?)",
        (*_campos(datos), _json_o_nulo(extra), ahora()),
    )
    con.execute(
        "INSERT INTO lote_empresas (lote_id, empresa_id, fila_original_json) VALUES (?, ?, ?)",
        (lote_id, cursor.lastrowid, fila_json),
    )
    return True


def _campos(datos: dict) -> tuple:
    return tuple(datos.get(c) for c in COLUMNAS_RECONOCIDAS)


def _json_o_nulo(valor: dict) -> str | None:
    return json.dumps(valor, ensure_ascii=False) if valor else None
