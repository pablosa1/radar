"""Interfaz común de los verificadores (docs/03_decisores_y_emails.md, apartado 3).

    verificar(email) -> ResultadoVerificacion(estado, detalle_proveedor, creditos_gastados, fecha)

estado: verificado | arriesgado | invalido | desconocido. `arriesgado` = el servidor acepta
cualquier dirección (catch-all) y no se puede confirmar el buzón.

- Error temporal (red, 5xx, límite de velocidad): 3 reintentos con espera creciente (2, 4 y 8 s).
- Sin respuesta a tiempo tras enviar la petición: no se reintenta, porque el proveedor pudo hacerla
  (y cobrarla). Queda `desconocido` y se anota el crédito estimado: el registro nunca se queda corto.
- Falta de créditos, clave mala o respuesta que no se entiende: se para la fase (ErrorVerificador).
- La clave nunca sale en un mensaje: los errores se describen sin la URL de la petición.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from radar.db import ahora
from radar.errores import ErrorRadar

ESTADOS = ("verificado", "arriesgado", "invalido", "desconocido")
ESPERAS_REINTENTO = (2, 4, 8)


@dataclass
class ResultadoVerificacion:
    estado: str
    detalle_proveedor: str
    creditos_gastados: float
    fecha: str = field(default_factory=ahora)
    excluir: bool = False  # el proveedor dice que la persona pidió que no se traten sus datos (Hunter 451)

    def __post_init__(self):
        if self.estado not in ESTADOS:
            raise ValueError(f"estado de verificación desconocido: {self.estado}")


class ErrorVerificador(ErrorRadar):
    """Para la fase: clave mala, respuesta que no se entiende, proveedor que no responde..."""


class SinCreditos(ErrorVerificador):
    """El proveedor dice que no quedan créditos."""


class ErrorTemporal(Exception):
    """Se puede reintentar."""


class TiempoAgotado(ErrorTemporal):
    """La petición llegó, pero la respuesta no a tiempo: quizá se cobró."""


class Verificador:
    nombre = "base"
    creditos_por_email = 1.0  # para la estimación previa
    timeout = 60.0

    def __init__(self, *, http: httpx.Client | None = None, esperar: Callable[[float], None] = time.sleep):
        self.http = http or httpx.Client(timeout=self.timeout, follow_redirects=False)
        self.esperar = esperar

    def verificar(self, email: str) -> ResultadoVerificacion:
        for intento, espera in enumerate((*ESPERAS_REINTENTO, None)):
            try:
                return self._consultar(email)
            except TiempoAgotado:
                return ResultadoVerificacion(
                    "desconocido", f"{self.nombre}: sin respuesta a tiempo (no se repite: pudo cobrarse)",
                    self.creditos_por_email)
            except ErrorTemporal as error:
                if espera is None:
                    raise ErrorVerificador(
                        f"{self.nombre} no responde tras {intento} reintentos ({error})") from None
                self.esperar(espera)
        raise AssertionError("inalcanzable")

    def saldo(self) -> float | None:
        """Créditos que quedan, si el proveedor lo dice (consulta gratuita). None si no se sabe."""
        return None

    def cerrar(self) -> None:
        self.http.close()

    # --- para las subclases ----------------------------------------------------------------

    def _consultar(self, email: str) -> ResultadoVerificacion:
        raise NotImplementedError

    def _pedir(self, metodo: str, url: str, **opciones) -> httpx.Response:
        """La petición, con los fallos de red y los 5xx convertidos en ErrorTemporal."""
        try:
            r = self.http.request(metodo, url, **opciones)
        except httpx.ReadTimeout:
            raise TiempoAgotado("sin respuesta a tiempo") from None
        except httpx.TimeoutException:
            raise ErrorTemporal("tiempo de espera agotado al conectar") from None
        except httpx.HTTPError as error:
            raise ErrorTemporal(f"error de red: {type(error).__name__}") from None
        if r.status_code >= 500:
            raise ErrorTemporal(f"HTTP {r.status_code}")
        return r

    def _json(self, r: httpx.Response) -> dict:
        try:
            datos = r.json()
        except ValueError:
            raise ErrorVerificador(f"{self.nombre}: respuesta que no es JSON (HTTP {r.status_code})") from None
        if not isinstance(datos, dict):
            raise ErrorVerificador(f"{self.nombre}: respuesta con un formato inesperado")
        return datos
