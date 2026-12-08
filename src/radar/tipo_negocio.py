"""Tipo de negocio de cada empresa (inmobiliaria, clínica dental, tienda...): por su nombre, la columna de sector del
CSV y la portada de su web.

Los tipos son los sectores de la ficha del cliente (primero los objetivo, después los descartados) más los de
src/radar/datos/tipos_negocio.yaml; si uno se llama igual que un sector de la ficha, sus palabras se suman.
Cada sitio donde sale una palabra de un tipo le da puntos (`PESOS_ZONA`): el nombre y el sector del CSV 4, el
dominio y el título 3, la descripción 2 y los encabezados (h1, h2, h3) 1 cada uno, como mucho `MAX_ENCABEZADOS`
puntos por tipo entre todos. Gana el tipo con más puntos y, a igualdad, el que va antes. Así una inmobiliaria que nombra un hotel en un encabezado sigue siendo
inmobiliaria (antes ganaba la primera palabra que apareciera).

El tipo no descarta: dice si la empresa es de un sector objetivo del cliente y sirve para filtrar y medir.
"""

import re
from dataclasses import dataclass
from functools import cache

from radar.senales.contexto import patrones, sin_tildes

PESOS_ZONA = {"nombre": 4, "sector del CSV": 4, "dominio": 3, "título": 3, "descripción": 2, "h1": 1, "h2": 1, "h3": 1}
ENCABEZADOS = ("h1", "h2", "h3")
MAX_ENCABEZADOS = 3
MIN_DENTRO = 6  # letras de una palabra para buscarla dentro de las del dominio
MAX_TEXTO = 90  # caracteres del texto en la evidencia


@dataclass(frozen=True)
class Tipo:
    nombre: str
    patron: re.Pattern  # alguna de sus palabras, entera, en un texto sin tildes
    prefijos: tuple[str, ...] = ()  # comienzos de palabra que solo se miran en el nombre y el dominio
    dentro: tuple[str, ...] = ()  # palabras sueltas largas, que en el dominio se buscan dentro de cada parte


@dataclass
class TipoNegocio:
    tipo: str
    puntos: int
    evidencia: str  # la primera coincidencia: «palabra» en zona: «texto»


def _patron(palabras: list[str]) -> re.Pattern:
    unicas = sorted({sin_tildes(p.strip()) for p in palabras if p.strip()}, key=len, reverse=True)
    return re.compile(r"(?<!\w)(" + "|".join(map(re.escape, unicas)) + r")(?!\w)")


@cache
def _generales() -> tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]:
    datos = patrones("tipos_negocio") or {}
    return tuple((nombre, tuple(d.get("palabras") or ()), tuple(d.get("prefijos") or ())) for nombre, d in datos.items())


def _clave_ficha(ficha: dict | None) -> tuple:
    ficha = ficha or {}
    return tuple((nombre, tuple(palabras)) for campo in ("sectores_objetivo", "sectores_descartados")
                 for nombre, palabras in (ficha.get(campo) or {}).items())


@cache
def _tipos(clave_ficha: tuple) -> tuple[Tipo, ...]:
    orden: dict[str, tuple[str, list[str], list[str]]] = {}  # nombre sin tildes → (nombre, palabras, prefijos)
    for nombre, palabras in clave_ficha:
        orden.setdefault(sin_tildes(nombre), (nombre, [], []))[1].extend(palabras)
    for nombre, palabras, prefijos in _generales():
        _n, lista, pref = orden.setdefault(sin_tildes(nombre), (nombre, [], []))
        lista.extend(palabras)
        pref.extend(prefijos)
    return tuple(Tipo(n, _patron(p), tuple(sin_tildes(x) for x in pref),
                      tuple(sorted({sin_tildes(x) for x in p if " " not in x.strip() and len(x.strip()) >= MIN_DENTRO})))
                 for n, p, pref in orden.values() if p)


def tipos(ficha: dict | None) -> tuple[Tipo, ...]:
    return _tipos(_clave_ficha(ficha))


def _por_prefijo(texto: str, prefijos: tuple[str, ...]) -> str | None:
    """La palabra que empieza por uno de los prefijos (y sigue: "Inmobimurcia", no "Inmo" suelto; en un dominio con
    guion, "inmo-terramar", vale la parte "inmo")."""
    for palabra in re.findall(r"\w+(?:-\w+)*", texto):
        trozo = palabra.replace("-", "")
        if any(trozo.startswith(p) and len(trozo) > len(p) + 1 for p in prefijos):
            return palabra
    return None


def _en_dominio(dominio: str, t: Tipo) -> str | None:
    """Una palabra del tipo dentro de las partes del dominio (sin la terminación): "martinezrinconinmobiliaria"."""
    partes = [p for p in dominio.split(".")[:-1] if p != "www"]
    for parte in partes:
        if palabra := next((d for d in t.dentro if d in parte.replace("-", "")), None):
            return palabra
    return _por_prefijo(" ".join(partes), t.prefijos) if t.prefijos else None


def detectar(zonas: list[tuple[str, str | None]], ficha: dict | None) -> TipoNegocio | None:
    """El tipo con más puntos en las zonas dadas: (zona, texto), con zona una de PESOS_ZONA."""
    puntos: dict[str, int] = {}
    evidencias: dict[str, str] = {}
    encabezados: dict[str, int] = {}
    lista = tipos(ficha)
    for zona, texto in zonas:
        if not texto or not texto.strip():
            continue
        limpio = sin_tildes(texto)
        for t in lista:
            if zona == "dominio":
                palabra = _en_dominio(limpio, t)
            else:
                m = t.patron.search(limpio)
                palabra = m.group(1) if m else (
                    _por_prefijo(limpio, t.prefijos) if zona == "nombre" and t.prefijos else None)
            if palabra is None:
                continue
            if zona in ENCABEZADOS:
                if encabezados.get(t.nombre, 0) >= MAX_ENCABEZADOS:
                    continue
                encabezados[t.nombre] = encabezados.get(t.nombre, 0) + 1
            puntos[t.nombre] = puntos.get(t.nombre, 0) + PESOS_ZONA.get(zona, 1)
            corto = " ".join(texto.split())
            corto = corto if len(corto) <= MAX_TEXTO else corto[:MAX_TEXTO - 1] + "…"
            evidencias.setdefault(t.nombre, f"«{palabra}» en {zona}: «{corto}»")
    if not puntos:
        return None
    orden = [t.nombre for t in lista]
    mejor = max(puntos, key=lambda n: (puntos[n], -orden.index(n)))
    return TipoNegocio(mejor, puntos[mejor], evidencias[mejor])


def zonas_de_fila(fila: dict) -> list[tuple[str, str | None]]:
    """Nombre, sector del CSV y dominio de una empresa (lo que se sabe sin abrir su web)."""
    return [("nombre", fila.get("nombre")), ("sector del CSV", fila.get("sector")), ("dominio", fila.get("dominio"))]
