"""Cliente HTTP de Radar (docs/05_cumplimiento.md).

- Se identifica como `RadarBot/<versión> (+<contacto>)`. No finge ser un navegador.
- Máximo 1 petición por segundo por sitio (o el Crawl-delay de robots.txt, si es mayor).
- Tiempo de espera de 15 s. Hasta 2 reintentos ante errores temporales (5xx, tiempo agotado).
- 429 y 503: no se reintenta; se lanza `Aplazado` para dejar ese dominio para el final.
- Las redirecciones se siguen a mano (máximo 5): si llevan a otro sitio, no se visita el destino.
- Como mucho se leen 5 MB por respuesta.
"""

import asyncio
import re
import socket
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable
from urllib.parse import urljoin, urlsplit

import httpx

from radar import __version__
from radar.dominios import es_subdominio_de, normalizar_dominio
from radar.errores import ErrorRadar

ESTADOS_REINTENTABLES = {500, 502, 504}
ESTADOS_APLAZAR = {429, 503}
MAX_REDIRECCIONES = 5
MAX_CRAWL_DELAY = 120.0  # un Crawl-delay absurdo no debe parar la ejecución entera
_CHARSET_META = re.compile(rb"""<meta[^>]+charset=["']?([\w-]+)""", re.IGNORECASE)


def user_agent(contacto: str | None) -> str:
    if not contacto:
        raise ErrorRadar(
            "Falta RADAR_CONTACTO en .env: el email o la URL que identifica a RadarBot"
            " ante las webs que visita (docs/05_cumplimiento.md). Mira .env.example."
        )
    destino = contacto if contacto.startswith(("http://", "https://")) else f"mailto:{contacto}"
    return f"RadarBot/{__version__} (+{destino})"


def mismo_sitio(host: str | None, dominio: str) -> bool:
    """bar.es, www.bar.es y tienda.bar.es son el mismo sitio; otrobar.es no."""
    normalizado = normalizar_dominio(host or "")
    if normalizado is None:
        return False
    return es_subdominio_de(normalizado, dominio) or es_subdominio_de(dominio, normalizado)


class Aplazado(Exception):
    """El servidor pidió esperar (429 o 503): el dominio se reintenta al final."""

    def __init__(self, url: str, estado_http: int):
        super().__init__(f"HTTP {estado_http} en {url}")
        self.estado_http = estado_http


class ErrorDescarga(Exception):
    """No hubo respuesta HTTP. tipo: dns, conexion, tiempo, protocolo, redirecciones."""

    def __init__(self, tipo: str, mensaje: str):
        super().__init__(mensaje)
        self.tipo = tipo


@dataclass
class Respuesta:
    url: str  # URL final, tras redirecciones dentro del mismo sitio
    estado_http: int
    cuerpo: bytes
    cabeceras: dict[str, str] = field(default_factory=dict)
    redirige_a: str | None = None  # destino si la web redirige a otro sitio (no se visita)
    truncada: bool = False

    @property
    def texto(self) -> str:
        return decodificar(self.cuerpo, self.cabeceras.get("content-type", ""))


def decodificar(cuerpo: bytes, content_type: str = "") -> str:
    """Decodifica con el charset de la cabecera, el de <meta> o, si no hay, UTF-8 / Windows-1252."""
    candidatos = []
    if "charset=" in content_type:
        candidatos.append(content_type.split("charset=", 1)[1].split(";")[0].strip().strip('"'))
    meta = _CHARSET_META.search(cuerpo[:4096])
    if meta:
        candidatos.append(meta.group(1).decode("ascii", "ignore"))
    candidatos.append("utf-8")
    for codificacion in candidatos:
        try:
            return cuerpo.decode(codificacion)
        except (LookupError, UnicodeDecodeError):
            continue
    return cuerpo.decode("cp1252", errors="replace")


# Huellas de las páginas de "comprobando que eres humano" de los servicios antibots más comunes.
_MARCAS_DESAFIO = (b"challenge-platform", b"cf-chl", b"cf_chl_opt", b"_incapsula_resource",
                   b"captcha-delivery.com", b"px-captcha", b"/_guard/")


# Desafíos que se sirven con HTTP 200 (la página «Security Check» de Paagees Shield, de un hosting de
# inmobiliarias): se reconocen por su texto, sea cual sea el estado.
_MARCAS_DESAFIO_200 = (b"powered by paagees shield",)


def es_desafio_antibots(r: Respuesta) -> bool:
    """True si la respuesta es un desafío antibots (Cloudflare, Imperva, DataDome, Paagees...)."""
    if "cf-mitigated" in r.cabeceras:
        return True
    if any(marca in r.cuerpo[:30_000].lower() for marca in _MARCAS_DESAFIO_200):
        return True
    if r.estado_http not in (403, 429, 503):
        return False
    inicio = r.cuerpo[:30_000].lower()
    return any(marca in inicio for marca in _MARCAS_DESAFIO)


async def _resolver_dns(host: str) -> bool:
    try:
        await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        return True
    except socket.gaierror:
        return False


class Ritmo:
    """Separa las peticiones a un mismo sitio al menos `intervalo` segundos."""

    def __init__(self):
        self._candados: dict[str, asyncio.Lock] = {}
        self._ultima: dict[str, float] = {}

    async def esperar(self, clave: str, intervalo: float) -> None:
        candado = self._candados.setdefault(clave, asyncio.Lock())
        async with candado:
            espera = self._ultima.get(clave, 0.0) + intervalo - time.monotonic()
            if espera > 0:
                await asyncio.sleep(espera)
            self._ultima[clave] = time.monotonic()


class ClienteDescarga:
    def __init__(
        self,
        contacto: str | None,
        *,
        intervalo_minimo: float = 1.0,
        tiempo_espera: float = 15.0,
        reintentos: int = 2,
        espera_reintento: float = 2.0,
        max_bytes: int = 5_000_000,
        resolver: Callable[[str], Awaitable[bool]] | None = None,
    ):
        self.user_agent = user_agent(contacto)
        self.intervalo_minimo = intervalo_minimo
        self.tiempo_espera = tiempo_espera
        self.reintentos = reintentos
        self.espera_reintento = espera_reintento
        self.max_bytes = max_bytes
        self.resolver = resolver
        self.ritmo = Ritmo()
        self.peticiones = 0
        self._http: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "ClienteDescarga":
        self._http = httpx.AsyncClient(
            headers={"User-Agent": self.user_agent, "Accept-Language": "es-ES,es;q=0.9"},
            timeout=self.tiempo_espera,
            follow_redirects=False,
        )
        return self

    async def __aexit__(self, *_) -> None:
        await self._http.aclose()

    def intervalo(self, crawl_delay: float | None) -> float:
        return max(self.intervalo_minimo, min(crawl_delay or 0.0, MAX_CRAWL_DELAY))

    async def existe_dominio(self, host: str) -> bool:
        return await (self.resolver or _resolver_dns)(host)

    async def obtener(self, url: str, *, sitio: str, intervalo: float,
                      cabeceras: dict[str, str] | None = None) -> Respuesta:
        """Una petición GET (sin seguir redirecciones), con ritmo y reintentos. `cabeceras`: además de las
        de siempre (p. ej. Accept: application/json para una API de datos abiertos)."""
        fallo: ErrorDescarga | None = None
        for intento in range(self.reintentos + 1):
            if intento:
                await asyncio.sleep(self.espera_reintento * 2 ** (intento - 1))
            await self.ritmo.esperar(sitio, intervalo)
            try:
                respuesta = await self._pedir(url, cabeceras)
            except httpx.ConnectError as error:
                # Conexión rechazada, certificado inválido...: reintentar no suele arreglarlo.
                raise ErrorDescarga("conexion", f"no se pudo conectar con {url}") from error
            except httpx.TimeoutException:
                fallo = ErrorDescarga("tiempo", f"tiempo agotado en {url}")
                continue
            except httpx.HTTPError as error:
                fallo = ErrorDescarga("protocolo", f"respuesta inválida de {url} ({type(error).__name__})")
                continue
            if es_desafio_antibots(respuesta):
                return respuesta  # esperar no lo arregla: lo decide quien llama
            if respuesta.estado_http in ESTADOS_APLAZAR:
                raise Aplazado(url, respuesta.estado_http)
            if respuesta.estado_http in ESTADOS_REINTENTABLES and intento < self.reintentos:
                continue
            return respuesta
        raise fallo

    async def _pedir(self, url: str, cabeceras: dict[str, str] | None = None) -> Respuesta:
        self.peticiones += 1
        async with self._http.stream("GET", url, headers=cabeceras) as r:
            trozos, total, truncada = [], 0, False
            async for trozo in r.aiter_bytes():
                total += len(trozo)
                if total > self.max_bytes:
                    truncada = True
                    break
                trozos.append(trozo)
            cabeceras = {k.lower(): v for k, v in r.headers.items()}
            return Respuesta(str(r.url), r.status_code, b"".join(trozos), cabeceras, truncada=truncada)

    async def obtener_siguiendo(
        self, url: str, *, sitio: str, intervalo: float, permitido: Callable[[str], bool]
    ) -> Respuesta:
        """GET siguiendo redirecciones dentro del mismo sitio (máximo 5).

        Si una redirección lleva a otro sitio, se devuelve sin visitarlo (redirige_a = destino).
        Si lleva a una URL que robots.txt prohíbe, tampoco se visita (estado 0 en la respuesta).
        """
        for _ in range(MAX_REDIRECCIONES + 1):
            respuesta = await self.obtener(url, sitio=sitio, intervalo=intervalo)
            destino = respuesta.cabeceras.get("location")
            if respuesta.estado_http not in (301, 302, 303, 307, 308) or not destino:
                return respuesta
            destino = urljoin(url, destino)
            if not mismo_sitio(urlsplit(destino).hostname, sitio):
                respuesta.redirige_a = destino
                return respuesta
            if not permitido(destino):
                return Respuesta(destino, 0, b"", {"x-radar": "bloqueada por robots.txt"})
            url = destino
        raise ErrorDescarga("redirecciones", f"más de {MAX_REDIRECCIONES} redirecciones desde {url}")
