"""Hunter (API v2, Email Verifier).

Documentación oficial (leída el 2026-12-04): https://hunter.io/api-documentation/v2#email-verifier

- GET https://api.hunter.io/v2/email-verifier?email=<email>, con la clave en la cabecera X-API-KEY
  (así no va en la URL).
- data.status: valid, invalid, accept_all, webmail, disposable, unknown. `result` está obsoleto.
- 202: la verificación sigue en marcha; se repite la llamada (cuenta como una sola petición).
- 222: respuesta inesperada del servidor de correo; reintentar más tarde.
- 451 claimed_email: la persona pidió que no se traten sus datos → se añade a la lista de exclusión.
- 400 invalid_email: sintaxis no válida → `invalido` (no para la fase).
- 401: clave no válida. 403: límite de velocidad (10/s, 300/min). 429: cupo agotado.
- Créditos: la cabecera X-Credits-Used dice cuántos gastó (0 si fue gratis).
- Saldo: GET /v2/account (gratis) → data.requests.verifications.remaining
  (o data.requests.credits.remaining en las cuentas con un solo saldo).
"""

from radar.verificadores.base import (
    ErrorTemporal,
    ErrorVerificador,
    ResultadoVerificacion,
    SinCreditos,
    Verificador,
)

URL = "https://api.hunter.io/v2/email-verifier"
URL_CUENTA = "https://api.hunter.io/v2/account"
ESPERAS_202 = (5, 10, 20)

_ESTADOS = {
    "valid": "verificado",
    "accept_all": "arriesgado",
    "invalid": "invalido",
    "disposable": "invalido",
    "unknown": "desconocido",
}


class Hunter(Verificador):
    nombre = "hunter"
    creditos_por_email = 1.0
    timeout = 30.0  # Hunter contesta como mucho a los 20 s (o con un 202)

    def __init__(self, clave: str, **opciones):
        super().__init__(**opciones)
        self._cabeceras = {"X-API-KEY": clave}

    def _consultar(self, email: str) -> ResultadoVerificacion:
        for espera in (*ESPERAS_202, None):
            r = self._pedir("GET", URL, params={"email": email}, headers=self._cabeceras)
            if r.status_code != 202:
                break
            if espera is None:
                return ResultadoVerificacion("desconocido", "hunter: la verificación no terminó (202)",
                                             self._creditos(r, 0.0))
            self.esperar(espera)
        if r.status_code in (222, 403):
            raise ErrorTemporal(f"HTTP {r.status_code}")
        if r.status_code == 451:
            return ResultadoVerificacion("desconocido", "hunter: 451 claimed_email, pidió que no se traten sus datos",
                                         self._creditos(r, 0.0), excluir=True)
        if r.status_code == 429:
            raise SinCreditos("hunter: cupo de verificaciones agotado (HTTP 429)")
        if r.status_code == 400 and "invalid_email" in self._motivo(r, ids=True):
            return ResultadoVerificacion("invalido", "hunter: 400 invalid_email (sintaxis no válida)",
                                         self._creditos(r, 0.0))
        if r.status_code == 401:
            raise ErrorVerificador("hunter: la clave no es válida (HTTP 401)")
        if r.status_code != 200:
            raise ErrorVerificador(f"hunter: {self._motivo(r)}")
        datos = self._json(r).get("data") or {}
        estado_h = str(datos.get("status") or "").lower()
        if estado_h == "webmail":  # Gmail, Outlook...: vale si el buzón respondió en la comprobación SMTP
            estado = "verificado" if datos.get("smtp_check") is True else "desconocido"
        else:
            estado = _ESTADOS.get(estado_h, "desconocido")
        detalle = f"hunter: {estado_h or 'sin estado'}"
        if datos.get("score") is not None:
            detalle += f", puntuación {datos['score']}"
        return ResultadoVerificacion(estado, detalle, self._creditos(r, 1.0))

    @staticmethod
    def _creditos(r, por_defecto: float) -> float:
        try:
            return float(r.headers["X-Credits-Used"])
        except (KeyError, ValueError):
            return por_defecto

    def _motivo(self, r, ids: bool = False) -> str:
        try:
            errores = r.json().get("errors") or []
            if ids:
                return " ".join(str(e.get("id")) for e in errores)
            return str(errores[0].get("details") or errores[0].get("id"))[:200]
        except (ValueError, AttributeError, IndexError, KeyError):
            return f"HTTP {r.status_code}"

    def saldo(self) -> float | None:
        try:
            r = self._pedir("GET", URL_CUENTA, headers=self._cabeceras)
        except ErrorTemporal:
            return None
        if r.status_code == 401:
            raise ErrorVerificador("hunter: la clave no es válida (HTTP 401)")
        if r.status_code != 200:
            return None
        peticiones = (self._json(r).get("data") or {}).get("requests") or {}
        for clave in ("credits", "verifications"):
            restante = (peticiones.get(clave) or {}).get("remaining")
            if isinstance(restante, (int, float)):
                return float(restante)
        return None
