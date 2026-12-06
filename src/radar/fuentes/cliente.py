"""Cliente HTTP común de las fuentes de pago (LibreBOR y Hunter).

- Error de red o 5xx: 3 reintentos con espera creciente (2, 4 y 8 s).
- Sin respuesta a tiempo tras enviar la petición: no se repite, porque pudo cobrarse (TiempoAgotado).
- La clave nunca sale en un mensaje: los errores se describen sin la URL de la petición.
"""

import time
from collections.abc import Callable

import httpx

from radar.errores import ErrorRadar

ESPERAS_REINTENTO = (2, 4, 8)


class ErrorFuente(ErrorRadar):
    """Para la fase: clave mala, respuesta que no se entiende, servicio que no responde..."""


class SinCreditos(ErrorFuente):
    """El servicio dice que no quedan créditos."""


class ClaveNoValida(ErrorFuente):
    """La clave o las credenciales de .env no valen."""


class TiempoAgotado(Exception):
    """La petición llegó, pero la respuesta no a tiempo: quizá se cobró."""


class _Temporal(Exception):
    pass


class ClienteApi:
    nombre = "base"
    timeout = 30.0

    def __init__(self, *, http: httpx.Client | None = None, esperar: Callable[[float], None] = time.sleep):
        self.http = http or httpx.Client(timeout=self.timeout, follow_redirects=False)
        self.esperar = esperar

    def cerrar(self) -> None:
        self.http.close()

    def _pedir(self, metodo: str, url: str, *, reintentar: Callable[[httpx.Response], float | None] = lambda _r: None,
               **opciones) -> httpx.Response:
        """La respuesta. `reintentar(r)` dice cuántos segundos esperar antes de repetir (límite de
        velocidad del servicio) o None si la respuesta vale tal cual."""
        for intento, espera in enumerate((*ESPERAS_REINTENTO, None)):
            try:
                r = self._una(metodo, url, **opciones)
                pausa = None if r.status_code >= 500 else reintentar(r)
                if r.status_code < 500 and pausa is None:
                    return r
                motivo = f"HTTP {r.status_code}"
            except _Temporal as error:
                pausa, motivo = None, str(error)
            if espera is None:
                raise ErrorFuente(f"{self.nombre} no responde bien tras {intento} reintentos ({motivo})")
            self.esperar(max(espera, min(pausa or 0, 60)))
        raise AssertionError("inalcanzable")

    def _una(self, metodo: str, url: str, **opciones) -> httpx.Response:
        try:
            return self.http.request(metodo, url, **opciones)
        except httpx.ReadTimeout:
            raise TiempoAgotado(f"{self.nombre}: sin respuesta a tiempo (no se repite: pudo cobrarse)") from None
        except httpx.TimeoutException:
            raise _Temporal("tiempo de espera agotado al conectar") from None
        except httpx.HTTPError as error:
            raise _Temporal(f"error de red: {type(error).__name__}") from None

    def _json(self, r: httpx.Response) -> dict:
        try:
            datos = r.json()
        except ValueError:
            raise ErrorFuente(f"{self.nombre}: respuesta que no es JSON (HTTP {r.status_code})") from None
        if not isinstance(datos, dict):
            raise ErrorFuente(f"{self.nombre}: respuesta con un formato inesperado")
        return datos
