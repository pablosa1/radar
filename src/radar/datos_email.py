"""Cifras listas para pegar en la plantilla de Smartlead: dato_1 y dato_2 (docs/06, ampliación 17).

Primero las señales de la plantilla que le toca (las que la eligen), después la señal principal y luego el resto
de señales presentes, por peso en la ficha. Cada señal se convierte en una frase corta con los textos de
`src/radar/datos/datos_email.yaml`; las de confianza baja no dan cifra. Sin internet ni créditos.
"""

import re
from datetime import date
from functools import cache
from importlib import resources

import yaml

from radar.puntuacion import Puntuacion, senal_presente
from radar.senales.estudio import MESES

CUANTOS = 2  # columnas dato_1 y dato_2


@cache
def _textos() -> dict:
    archivo = resources.files("radar") / "datos" / "datos_email.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def _filtro(valor: str, filtro: str | None) -> str:
    if filtro in ("fecha", "mes"):
        try:
            dia = date.fromisoformat(valor)
        except ValueError:
            return valor
        mes = f"{MESES[dia.month - 1]} de {dia.year}"
        return mes if filtro == "mes" else f"{dia.day} de {mes}"
    return valor


def frase(id_senal: str, valor, evidencia: str | None) -> str | None:
    """La frase de una señal, o None si no tiene texto o su nota no encaja con ningún patrón."""
    nota = evidencia or ""
    primero = valor[0] if isinstance(valor, list) and valor else valor
    for opcion in _textos().get(id_senal) or []:
        grupos: tuple = ()
        if opcion.get("patron"):
            m = re.search(opcion["patron"], nota)
            if m is None:
                continue
            grupos = m.groups()
        if "{valor}" in opcion["texto"] and not isinstance(primero, str):
            continue

        def sustituir(m: re.Match) -> str:
            clave, filtro = m.group(1), m.group(2)
            if clave == "valor":
                return str(primero)
            return _filtro(grupos[int(clave) - 1] or "", filtro)

        return re.sub(r"\{(valor|\d+)(?:\|(\w+))?\}", sustituir, opcion["texto"])
    return None


def _orden(r: Puntuacion, ficha: dict) -> list[str]:
    """Señales en el orden en que se buscan cifras: plantilla, principal y el resto por peso."""
    ids: list[str] = []
    plantilla = next((p for p in ficha.get("plantillas") or [] if p["id"] == r.plantilla), None)
    if plantilla:
        ids += list(plantilla.get("senales") or [])
        for lista in plantilla.get("alguna") or []:
            ids += [lista] if isinstance(lista, str) else list(lista)
    if r.senal_principal:
        ids.append(r.senal_principal.id)
    pesos = ficha.get("pesos") or {}
    ids += sorted((k for k in r.empresa.senales if k in pesos), key=lambda k: -pesos[k])
    ids += [k for k in r.empresa.senales if k not in pesos]
    return list(dict.fromkeys(ids))


def datos_para_email(r: Puntuacion, ficha: dict, cuantos: int = CUANTOS) -> list[str]:
    """Hasta `cuantos` frases distintas con cifras de la empresa, en orden de interés para su plantilla."""
    frases: list[str] = []
    for id_senal in _orden(r, ficha):
        s = senal_presente(r.empresa, id_senal)
        if s is None or s.confianza == "baja":
            continue
        texto = frase(id_senal, s.valor, s.evidencia)
        if texto and texto not in frases:
            frases.append(texto)
        if len(frases) >= cuantos:
            break
    return frases
