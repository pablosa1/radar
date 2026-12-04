"""Verificadores de email: Reoon (por defecto), ZeroBounce, Hunter y Reacher autoalojado.

Las claves se leen de .env (ver .env.example), nunca del código ni de la base de datos.
"""

import os

from radar.errores import ErrorRadar
from radar.verificadores.base import (
    ErrorVerificador,
    ResultadoVerificacion,
    SinCreditos,
    Verificador,
)

VERIFICADORES = ("reoon", "zerobounce", "hunter", "reacher")
POR_DEFECTO = "reoon"

_VARIABLES = {"reoon": "REOON_API_KEY", "zerobounce": "ZEROBOUNCE_API_KEY", "hunter": "HUNTER_API_KEY",
              "reacher": "REACHER_URL"}


def crear_verificador(nombre: str, **opciones) -> Verificador:
    nombre = (nombre or "").strip().lower()
    if nombre not in VERIFICADORES:
        raise ErrorRadar(f"Verificador desconocido: {nombre}. Opciones: {', '.join(VERIFICADORES)}")
    variable = _VARIABLES[nombre]
    valor = os.environ.get(variable, "").strip()
    if not valor:
        raise ErrorRadar(f"Falta {variable} en .env (ver .env.example).")
    if nombre == "reoon":
        from radar.verificadores.reoon import Reoon
        return Reoon(valor, **opciones)
    if nombre == "zerobounce":
        from radar.verificadores.zerobounce import ZeroBounce
        return ZeroBounce(valor, **opciones)
    if nombre == "hunter":
        from radar.verificadores.hunter import Hunter
        return Hunter(valor, **opciones)
    from radar.verificadores.reacher import Reacher
    if not valor.startswith(("http://", "https://")):
        raise ErrorRadar("REACHER_URL debe empezar por http:// o https:// (p. ej. http://127.0.0.1:8080).")
    return Reacher(valor, os.environ.get("REACHER_SECRET", "").strip() or None, **opciones)


__all__ = ["VERIFICADORES", "POR_DEFECTO", "crear_verificador", "Verificador", "ResultadoVerificacion",
           "ErrorVerificador", "SinCreditos"]
