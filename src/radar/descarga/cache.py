"""Caché de páginas descargadas.

Cada descarga es una fila en `paginas` (URL, tipo, estado HTTP, fecha, hash) y su
contenido se guarda comprimido en datos/cache/<hash>.gz. Como mucho 90 días
(docs/05_cumplimiento.md): `purgar` borra el contenido de las más antiguas.
"""

import gzip
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from radar.config import DIAS_CACHE
from radar.db import ahora

# Sin cookies ni nada que identifique la visita: solo lo que dice qué tecnología usa la web.
CABECERAS_UTILES = {"content-type", "server", "x-powered-by", "x-generator", "x-shopify-stage", "x-shopid",
                    "x-wix-request-id", "x-drupal-cache", "x-pingback", "link", "via", "x-hs-cache-config",
                    "x-radar-navegador"}  # esta la pone Radar: portada pintada con el navegador (navegador.py)


class Cache:
    def __init__(self, carpeta_datos: Path, dias: int = DIAS_CACHE):
        self.carpeta_datos = carpeta_datos
        self.carpeta = carpeta_datos / "cache"
        self.dias = dias

    def guardar(self, con: sqlite3.Connection, empresa_id: int, url: str, tipo: str,
                estado_http: int | None, cuerpo: bytes, cabeceras: dict[str, str] | None = None) -> int:
        """Registra la página y guarda su contenido (si lo hay). Devuelve el id de la fila.

        De las cabeceras solo se guardan las que sirven para detectar tecnología (CABECERAS_UTILES).
        """
        utiles = {k: v for k, v in (cabeceras or {}).items() if k.lower() in CABECERAS_UTILES}
        huella = ruta = None
        if cuerpo:
            huella = hashlib.sha256(cuerpo).hexdigest()
            archivo = self.carpeta / f"{huella}.gz"
            if not archivo.exists():
                self.carpeta.mkdir(parents=True, exist_ok=True)
                archivo.write_bytes(gzip.compress(cuerpo))
            ruta = archivo.relative_to(self.carpeta_datos).as_posix()
        cursor = con.execute(
            "INSERT INTO paginas (empresa_id, url, tipo, estado_http, descargada_en, hash, ruta_cache, cabeceras_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (empresa_id, url, tipo, estado_http, ahora(), huella, ruta,
             json.dumps(utiles, ensure_ascii=False) if utiles else None),
        )
        return cursor.lastrowid

    def leer(self, ruta_cache: str | None) -> bytes | None:
        if not ruta_cache:
            return None
        archivo = self.carpeta_datos / ruta_cache
        return gzip.decompress(archivo.read_bytes()) if archivo.exists() else None

    def purgar(self, con: sqlite3.Connection) -> int:
        """Borra el contenido de las páginas de más de `dias` días. La fila queda como historial."""
        limite = (datetime.now(timezone.utc) - timedelta(days=self.dias)).isoformat(timespec="seconds")
        with con:
            viejas = con.execute(
                "SELECT DISTINCT ruta_cache FROM paginas WHERE ruta_cache IS NOT NULL AND descargada_en < ?",
                (limite,),
            ).fetchall()
            con.execute("UPDATE paginas SET ruta_cache = NULL WHERE descargada_en < ?", (limite,))
        en_uso = {f[0] for f in con.execute("SELECT DISTINCT ruta_cache FROM paginas WHERE ruta_cache IS NOT NULL")}
        candidatas = {ruta for (ruta,) in viejas}
        # Archivos sin fila (quedan si falla el guardado tras escribirlos).
        if self.carpeta.exists():
            candidatas |= {a.relative_to(self.carpeta_datos).as_posix() for a in self.carpeta.glob("*.gz")}
        borrados = 0
        for ruta in candidatas - en_uso:  # el mismo contenido puede estar en una descarga reciente
            archivo = self.carpeta_datos / ruta
            if archivo.exists():
                archivo.unlink()
                borrados += 1
        return borrados
