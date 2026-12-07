"""Fuentes de pago de personas que deciden (docs/03_decisores_y_emails.md, apartado 1b).

- `radar borme`: administradores de la sociedad en el BORME, vía la API de LibreBOR, con el CIF
  o la razón social que `radar decisores` saca del aviso legal.
- `radar hunter`: búsqueda por dominio de Hunter, como último recurso.

Las dos solo miran las empresas sin persona que la ficha no descarta por otra razón, piden
confirmación con la estimación de créditos, tienen un tope por ejecución (`--max-creditos`) y no
repiten una consulta ya hecha. Lo que encuentran va a la tabla candidatos y se reparte con
`decisores.reprocesar` (sin descargar nada). Las claves se leen de .env.
"""

import os

from radar.errores import ErrorRadar


def crear_librebor(*, sandbox: bool = False, **opciones):
    from radar.fuentes.librebor import LibreBOR

    acceso = os.environ.get("LIBREBOR_ACCESS_ID", "").strip()
    clave = os.environ.get("LIBREBOR_ACCESS_KEY", "").strip()
    if not acceso or not clave:
        raise ErrorRadar("Faltan LIBREBOR_ACCESS_ID y LIBREBOR_ACCESS_KEY en .env (ver .env.example). Se crean en"
                         " el panel de usuario de librebor.me.")
    return LibreBOR(acceso, clave, sandbox=sandbox, **opciones)


def crear_hunter(**opciones):
    from radar.fuentes.hunter import HunterDominio

    clave = os.environ.get("HUNTER_API_KEY", "").strip()
    if not clave:
        raise ErrorRadar("Falta HUNTER_API_KEY en .env (ver .env.example).")
    return HunterDominio(clave, **opciones)


def crear_serpapi(**opciones):
    from radar.fuentes.serpapi import SerpApi

    clave = os.environ.get("SERPAPI_API_KEY", "").strip()
    if not clave:
        raise ErrorRadar("Falta SERPAPI_API_KEY en .env (ver .env.example). Se crea en serpapi.com/manage-api-key.")
    return SerpApi(clave, **opciones)
