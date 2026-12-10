"""Registro de señales (docs/02_senales.md).

Cada señal es una función `f(ctx) -> Observacion` decorada con `@senal(...)`. Recibe lo ya
descargado (el contexto) y no hace peticiones. Si no puede decidir devuelve `desconocido(motivo)`:
nunca un "no" que no esté justificado.

Añadir una señal = una función nueva en el módulo de su familia + sus pruebas.
"""

from dataclasses import dataclass
from importlib import import_module
from typing import Any, Callable

FAMILIAS = ("presencia", "publicidad", "redes", "empleo", "contacto", "descarte", "estudio", "instagram", "meta")
MAX_EVIDENCIA = 200


@dataclass
class Observacion:
    valor: Any  # None = desconocido
    evidencia: str | None = None
    url_origen: str | None = None
    confianza: str | None = "alta"  # alta, media o baja (None si es desconocido)

    def __post_init__(self):
        if self.evidencia and len(self.evidencia) > MAX_EVIDENCIA:
            self.evidencia = self.evidencia[: MAX_EVIDENCIA - 1] + "…"

    @property
    def es_desconocido(self) -> bool:
        return self.valor is None


def desconocido(motivo: str) -> Observacion:
    return Observacion(None, motivo, None, None)


@dataclass
class DefinicionSenal:
    id: str
    nombre: str
    descripcion: str
    familia: str
    funcion: Callable[[Any], Observacion]
    fase: str = "perfil"  # fase de la que depende
    creditos: bool = False


_CATALOGO: dict[str, DefinicionSenal] = {}


def senal(id: str, nombre: str, descripcion: str, *, fase: str = "perfil", creditos: bool = False):
    def registrar(funcion):
        if id in _CATALOGO:
            raise ValueError(f"Señal duplicada: {id}")
        familia = funcion.__module__.rsplit(".", 1)[-1]
        _CATALOGO[id] = DefinicionSenal(id, nombre, descripcion, familia, funcion, fase, creditos)
        return funcion

    return registrar


def catalogo() -> dict[str, DefinicionSenal]:
    """Todas las señales, en el orden de docs/02 (por familia y orden de definición)."""
    for familia in FAMILIAS:
        import_module(f"radar.senales.{familia}")
    return dict(_CATALOGO)
