"""Proveedor de correo de un dominio por su registro MX (docs/06, ampliación 2).

Una consulta DNS por dominio (no toca la web de la empresa), guardada 90 días en `correo_dominios`. Dice quién
recibe el correo: Google Workspace, Microsoft 365, un hosting conocido, otro o nadie. Con «nadie» (el dominio no
existe, no tiene MX o declara que no recibe correo) no se deducen ni se verifican emails de ese dominio.

Si la consulta falla (sin red, tiempo agotado) el resultado es None y nada se salta: un fallo nunca deja a una
empresa sin emails.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from functools import cache
from importlib import resources

import yaml

from radar.db import ahora

DIAS_VALIDEZ = 90
SIN_CORREO = ("no_existe", "sin_mx", "sin_correo")


@cache
def _proveedores() -> dict[str, list[str]]:
    archivo = resources.files("radar") / "datos" / "proveedores_correo.yaml"
    return yaml.safe_load(archivo.read_text(encoding="utf-8"))


def clasificar(mx: list[str]) -> str:
    """Proveedor por el nombre de sus servidores MX (el de más prioridad primero)."""
    if not mx:
        return "sin_mx"
    if mx == ["."]:  # MX nulo (RFC 7505): el dominio declara que no recibe correo
        return "sin_correo"
    for servidor in mx:
        for proveedor, huellas in _proveedores().items():
            if any(h in servidor.lower() for h in huellas):
                return proveedor
    return "otro"


def consultar_mx(dominio: str) -> tuple[str, list[str]] | None:
    """(proveedor, servidores MX) del dominio, o None si la consulta no se pudo hacer."""
    import dns.exception
    import dns.resolver

    try:
        respuesta = dns.resolver.resolve(dominio, "MX", lifetime=5)
    except dns.resolver.NXDOMAIN:
        return "no_existe", []
    except dns.resolver.NoAnswer:
        return "sin_mx", []
    except (dns.exception.DNSException, OSError):
        return None
    registros = sorted(respuesta, key=lambda r: r.preference)
    mx = [str(r.exchange).rstrip(".") or "." for r in registros]
    return clasificar(mx), mx


def proveedor_de(con: sqlite3.Connection, dominio: str, *, dias: int = DIAS_VALIDEZ) -> str | None:
    """Proveedor de correo del dominio: de la tabla si es reciente; si no, se consulta y se guarda."""
    dominio = dominio.lower().strip().removeprefix("www.")
    fila = con.execute("SELECT proveedor, consultado_en FROM correo_dominios WHERE dominio = ?", (dominio,)).fetchone()
    corte = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds")
    if fila is not None and fila["consultado_en"] >= corte:
        return fila["proveedor"]
    resultado = consultar_mx(dominio)
    if resultado is None:
        return fila["proveedor"] if fila is not None else None
    proveedor, mx = resultado
    with con:
        con.execute("INSERT INTO correo_dominios (dominio, proveedor, mx, consultado_en) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(dominio) DO UPDATE SET proveedor = excluded.proveedor, mx = excluded.mx,"
                    " consultado_en = excluded.consultado_en", (dominio, proveedor, ", ".join(mx) or None, ahora()))
    return proveedor


def dominios_sin_correo(con: sqlite3.Connection) -> set[str]:
    """Dominios ya consultados que no reciben correo (sin consultar nada nuevo)."""
    marcas = ", ".join("?" * len(SIN_CORREO))
    return {f["dominio"] for f in con.execute(
        f"SELECT dominio FROM correo_dominios WHERE proveedor IN ({marcas})", SIN_CORREO)}


def recibe_correo(con: sqlite3.Connection, dominio: str) -> bool:
    """False solo si se sabe que el dominio no recibe correo; si no se sabe, True (no se salta nada)."""
    return proveedor_de(con, dominio) not in SIN_CORREO


NOMBRES = {"google": "Google Workspace", "microsoft": "Microsoft 365", "otro": "otro servidor",
           "sin_mx": "ninguno (el dominio no tiene MX)", "sin_correo": "ninguno (el dominio no recibe correo)",
           "no_existe": "ninguno (el dominio no existe)"}
