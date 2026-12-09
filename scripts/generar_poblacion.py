"""Genera src/radar/datos/poblacion_municipios.csv: la última población conocida de cada municipio.

No hace falta repetirlo: el resultado ya está en el repositorio. Solo para actualizar las cifras:

1. Pega CONSULTA en https://query.wikidata.org y descarga el resultado como CSV.
2. .\\.venv\\Scripts\\python.exe scripts\\generar_poblacion.py <ese CSV>

Fuente: Wikidata (CC0), propiedad P1082 (población) de cada municipio con código INE (P772); se queda la cifra
con la fecha más reciente, que es la del padrón del INE. Se usa Wikidata porque las descargas del INE no
respondían cuando se generó (2026-12-09). Radar no lo necesita para funcionar.
"""

import csv
import sys
from pathlib import Path

CONSULTA = """
SELECT ?ine ?pob ?fecha WHERE {
  ?m wdt:P772 ?ine ; p:P1082 ?st .
  ?st ps:P1082 ?pob .
  OPTIONAL { ?st pq:P585 ?fecha }
  FILTER(STRLEN(?ine) = 5)
}
"""
RAIZ = Path(__file__).resolve().parents[1]
MUNICIPIOS = RAIZ / "src" / "radar" / "datos" / "municipios.csv"
SALIDA = RAIZ / "src" / "radar" / "datos" / "poblacion_municipios.csv"


def main() -> None:
    ultima: dict[str, tuple[str, int]] = {}
    for fila in csv.DictReader(Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()):
        fecha, poblacion = fila["fecha"] or "0000", int(float(fila["pob"]))
        if fila["ine"] not in ultima or fecha > ultima[fila["ine"]][0]:
            ultima[fila["ine"]] = (fecha, poblacion)
    lineas = (l for l in MUNICIPIOS.read_text(encoding="utf-8").splitlines() if not l.startswith("#"))
    codigos = [f["ine"] for f in csv.DictReader(lineas, delimiter=";")]
    with SALIDA.open("w", encoding="utf-8", newline="") as archivo:
        archivo.write("# Última población conocida de cada municipio (padrón del INE vía Wikidata, CC0).\n")
        archivo.write("# Generado con scripts/generar_poblacion.py. No editar a mano.\n")
        escritor = csv.writer(archivo, delimiter=";")
        escritor.writerow(["ine", "poblacion", "año"])
        for codigo in codigos:
            if codigo in ultima:
                escritor.writerow([codigo, ultima[codigo][1], ultima[codigo][0][:4]])
    faltan = sum(c not in ultima for c in codigos)
    print(f"{len(codigos) - faltan} municipios con población; {faltan} sin dato", file=sys.stderr)


if __name__ == "__main__":
    main()
