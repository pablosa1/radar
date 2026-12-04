"""Lectura de los CSV de entrada (empresas, exclusiones).

Excel en español exporta con `;` y en Windows-1252: la codificación y el separador se detectan solos.
"""

import csv
import io
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from radar.errores import ErrorRadar

CODIFICACIONES = ("utf-8-sig", "cp1252", "latin-1")  # latin-1 nunca falla: último recurso
SEPARADORES = (";", ",", "\t")


@dataclass
class LecturaCsv:
    filas: list[dict[str, str]]
    columnas: list[str]
    separador: str
    codificacion: str


def leer_csv(ruta: Path) -> LecturaCsv:
    """Lee un CSV detectando codificación y separador. Ignora las filas totalmente vacías."""
    if not ruta.is_file():
        raise ErrorRadar(f"No existe el archivo {ruta}")
    datos = ruta.read_bytes()
    for codificacion in CODIFICACIONES:
        try:
            texto = datos.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue

    cabecera = texto.splitlines()[0] if texto.strip() else ""
    separador = max(SEPARADORES, key=cabecera.count)
    if not cabecera.count(separador):
        separador = ""  # una sola columna: no hay separador que detectar
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=separador or ",")
    columnas = [c.strip() for c in next(lector, [])]
    if not any(columnas):
        raise ErrorRadar(f"El archivo {ruta.name} está vacío o no tiene cabecera")
    columnas = [c or f"columna_{i}" for i, c in enumerate(columnas, start=1)]
    repetidas = sorted({c for c in columnas if columnas.count(c) > 1})
    if repetidas:
        raise ErrorRadar(f"Columnas repetidas en la cabecera: {', '.join(repetidas)}. Cámbiales el nombre.")

    filas = []
    for valores in lector:
        if not any(v.strip() for v in valores):
            continue  # Excel suele dejar filas ";;;;" al final
        valores = [v.strip() for v in valores]
        fila = dict(zip(columnas, valores + [""] * (len(columnas) - len(valores))))
        # Valores de más (sin columna): no se pierden si traen algo.
        for i, sobrante in enumerate(valores[len(columnas):], start=len(columnas) + 1):
            if sobrante:
                fila[f"columna_{i}"] = sobrante
        filas.append(fila)
    return LecturaCsv(filas, columnas, separador, codificacion)


def clave_columna(nombre: str) -> str:
    """'Teléfono' → 'telefono', 'Página web' → 'pagina_web'."""
    sin_tildes = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    return "_".join(sin_tildes.lower().split())
