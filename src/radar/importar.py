"""Importación de un CSV de empresas a un lote.

- Codificación UTF-8 (con o sin BOM) o Windows-1252, y separador `,` `;` o tabulador: se detectan solos.
- Columna obligatoria `web`. Reconocidas: nombre, municipio, sector, telefono, fuente, provincia,
  codigo_postal (o cp) y empleados (o trabajadores, plantilla); ver ALIAS.
  El resto de columnas se guarda tal cual.
- Quien decide (`decisor`, `persona_contacto`, `propietario`, `administrador`, `gerente`...; ver
  COLUMNAS_DECISOR) y su `cargo`: si el valor parece el nombre de una persona, va a la tabla
  candidatos (fuente csv) y `radar decisores` lo junta con lo que encuentre en la web. No se guarda
  en extra_json ni en la fila original. Si no lo parece, se guarda tal cual como cualquier otra columna.
- Mismo dominio dos veces en el archivo = una empresa. Dominio ya conocido de otro lote = se reutiliza.
- Filas sin web, con web inválida o con una red social como web: estado `sin_web`, con el motivo en
  sin_web_origen (señal SIN_WEB_MAPS). `radar buscar-web` intenta encontrar su web por el nombre.
- Importar dos veces el mismo archivo en el mismo lote no duplica nada.
"""

import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path

from radar.csv_entrada import clave_columna, leer_csv
from radar.db import ahora
from radar.dominios import normalizar_dominio, plataforma_de
from radar.errores import ErrorRadar
from radar.exclusion import contar_excluidas, dominio_excluido
from radar.nombres import Nombre, nombre_de_persona

COLUMNAS_RECONOCIDAS = ("nombre", "municipio", "sector", "telefono", "fuente", "provincia", "codigo_postal",
                        "empleados")
# Otros nombres de columna (ya pasados por clave_columna: minúsculas, sin tildes, "_" por espacios).
ALIAS = {
    "nombre": ("business", "empresa", "nombre_empresa", "nombre_comercial", "negocio", "name"),
    "sector": ("category", "categoria", "actividad"),
    "codigo_postal": ("cp", "c.p.", "c_p", "cod_postal", "postal"),
    "empleados": ("n_empleados", "no_empleados", "num_empleados", "numero_de_empleados", "n.o_empleados",
                  "trabajadores", "plantilla"),
    "municipio": ("localidad", "poblacion", "ciudad"),
    "telefono": ("tel", "tlf", "movil", "phone", "telephone"),
}
ALIAS_WEB = ("web", "pagina_web", "sitio_web", "website", "url")
# Columnas con el nombre de quien decide, por orden de preferencia (se usa la primera que haya).
COLUMNAS_DECISOR = ("decisor", "nombre_decisor", "persona_contacto", "nombre_contacto", "persona_de_contacto",
                    "nombre_del_contacto", "contacto_nombre", "propietario", "propietaria", "dueno", "duena",
                    "administrador", "administradora", "gerente", "titular", "fundador", "fundadora",
                    "director_general", "directora_general", "ceo", "responsable")
COLUMNAS_CARGO = ("cargo_decisor", "cargo_contacto", "cargo_del_contacto", "cargo", "puesto")
# Columnas cuyo nombre ya es el cargo (si no hay columna de cargo).
_CARGO_DE_COLUMNA = {"propietario": "propietario", "propietaria": "propietaria", "dueno": "dueño", "duena": "dueña",
                     "administrador": "administrador", "administradora": "administradora", "gerente": "gerente",
                     "titular": "titular", "fundador": "fundador", "fundadora": "fundadora",
                     "director_general": "director general", "directora_general": "directora general", "ceo": "CEO"}
_VARIOS_NOMBRES = re.compile(r"\s*(?:[/;|\n]|\s+y\s+)\s*")
MAX_DECISORES_CSV = 2


@dataclass
class ResumenImportacion:
    lote: str
    archivo: str
    separador: str
    codificacion: str
    filas: int = 0
    empresas_nuevas: int = 0
    empresas_reutilizadas: int = 0
    decisores: int = 0  # personas de la columna de decisor guardadas como candidatas
    decisores_no_reconocidos: int = 0  # valores de esa columna que no parecen un nombre (se guardan tal cual)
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
    columna_decisor = next((claves[a] for a in COLUMNAS_DECISOR if a in claves), None)
    columna_cargo = next((claves[a] for a in COLUMNAS_CARGO if a in claves), None) if columna_decisor else None

    resumen = ResumenImportacion(nombre_lote, ruta.name, lectura.separador, lectura.codificacion)
    inicio = ahora()
    vistos_en_archivo: set[str] = set()

    with con:  # una sola transacción: o se importa todo o nada
        lote_id = obtener_o_crear_lote(con, nombre_lote, cliente, ruta.name)

        for fila in lectura.filas:
            resumen.filas += 1
            datos = {clave: fila[col] or None for clave, col in reconocidas.items()}
            decisores = _decisores(fila, columna_decisor, columna_cargo)
            if columna_decisor and fila[columna_decisor] and not decisores:
                resumen.decisores_no_reconocidos += 1
            if decisores:  # el nombre (dato personal) solo vive en candidatos, que `radar olvidar` borra
                fila = {col: val for col, val in fila.items() if col not in (columna_decisor, columna_cargo)}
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
                if _guardar_sin_web(con, lote_id, datos, extra, fila_json, motivo):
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
            if decisores and not dominio_excluido(con, dominio):
                resumen.decisores += _guardar_decisores(con, empresa_id, decisores, columna_decisor, ruta.name)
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


def _guardar_sin_web(con, lote_id, datos, extra, fila_json, motivo) -> bool:
    """Las filas sin web no tienen dominio con que identificarlas: se reconocen por la fila original.

    Devuelve False si esa misma fila ya estaba en el lote (reimportación o fila repetida), también si
    después se le encontró la web (radar buscar-web). `motivo` queda en sin_web_origen: es la señal
    SIN_WEB_MAPS (el CSV sale de Google Maps).
    """
    ya = con.execute(
        "SELECT 1 FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id"
        " WHERE le.lote_id = ? AND e.sin_web_origen IS NOT NULL AND le.fila_original_json = ?",
        (lote_id, fila_json),
    ).fetchone()
    if ya:
        return False
    cursor = con.execute(
        "INSERT INTO empresas (dominio, nombre, municipio, sector, telefono, fuente, provincia, codigo_postal,"
        " empleados, extra_json, estado_perfil, sin_web_origen, creado_en)"
        " VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sin_web', ?, ?)",
        (*_campos(datos), _json_o_nulo(extra), motivo, ahora()),
    )
    con.execute(
        "INSERT INTO lote_empresas (lote_id, empresa_id, fila_original_json) VALUES (?, ?, ?)",
        (lote_id, cursor.lastrowid, fila_json),
    )
    return True


def _decisores(fila: dict, columna: str | None, columna_cargo: str | None) -> list[tuple[Nombre, str | None]]:
    """[(nombre, cargo)] de la columna de decisor: como mucho 2 ("Juan García / Ana López")."""
    if not columna or not (fila.get(columna) or "").strip():
        return []
    cargo = (fila.get(columna_cargo) or "").strip() if columna_cargo else ""
    if not cargo:
        cargo = _CARGO_DE_COLUMNA.get(clave_columna(columna), "")
    nombres = []
    for trozo in _VARIOS_NOMBRES.split(fila[columna].strip()):
        nombre = nombre_de_persona(trozo) if trozo else None
        if nombre and all(nombre.clave != n.clave for n, _c in nombres):
            nombres.append((nombre, cargo[:80] or None))
    return nombres[:MAX_DECISORES_CSV]


def _guardar_decisores(con, empresa_id: int, decisores: list[tuple[Nombre, str | None]], columna: str,
                       archivo: str) -> int:
    """Los guarda como candidatos de fuente csv (sin repetir los que ya estaban). Devuelve cuántos nuevos."""
    nuevos = 0
    for nombre, cargo in decisores:
        ya = con.execute("SELECT id FROM candidatos WHERE empresa_id = ? AND fuente = 'csv' AND nombre_completo = ?",
                         (empresa_id, nombre.completo)).fetchone()
        detalle = f"columna «{columna}» de {archivo}"
        if ya:
            con.execute("UPDATE candidatos SET cargo = COALESCE(?, cargo), detalle = ?, obtenido_en = ? WHERE id = ?",
                        (cargo, detalle, ahora(), ya["id"]))
            continue
        con.execute("INSERT INTO candidatos (empresa_id, fuente, nombre_completo, nombre, apellido1, apellido2, cargo,"
                    " detalle, obtenido_en) VALUES (?, 'csv', ?, ?, ?, ?, ?, ?, ?)",
                    (empresa_id, nombre.completo, nombre.nombre, nombre.apellido1, nombre.apellido2, cargo, detalle,
                     ahora()))
        nuevos += 1
    return nuevos


def _campos(datos: dict) -> tuple:
    return tuple(datos.get(c) for c in COLUMNAS_RECONOCIDAS)


def _json_o_nulo(valor: dict) -> str | None:
    return json.dumps(valor, ensure_ascii=False) if valor else None
