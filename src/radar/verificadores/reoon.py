"""Reoon Email Verifier, verificador por defecto.

Documentación oficial (leída el 2026-12-04):
https://www.reoon.com/articles/api-documentation-of-reoon-email-verifier/

- GET https://emailverifier.reoon.com/api/v1/verify?email=<email>&key=<key>&mode=power
  Se usa el modo `power`: el `quick` no comprueba el buzón ("all emails including non-existing ones
  from that domain will be marked as valid in quick mode").
- Estados del modo power: safe, invalid, disabled, disposable, inbox_full, catch_all, role_account,
  spamtrap, unknown.
- Saldo: GET /api/v1/check-account-balance/?key=<key> → remaining_daily_credits + remaining_instant_credits.
- La documentación pide no pasar de 5 hilos: aquí se verifica de uno en uno.
- No documenta los errores del endpoint individual; los de las tareas masivas son
  {"status": "error", "reason": "..."}, y se tratan igual.
- Tampoco dice cuántos créditos gasta cada modo: se anota 1 por verificación (docs/05 lo da por
  hecho). Si sobra, el registro de créditos se queda por encima, nunca por debajo.
"""

from radar.verificadores.base import (
    ErrorTemporal,
    ErrorVerificador,
    ResultadoVerificacion,
    SinCreditos,
    Verificador,
)

URL = "https://emailverifier.reoon.com/api/v1/verify"
URL_SALDO = "https://emailverifier.reoon.com/api/v1/check-account-balance/"

_ESTADOS = {
    "safe": "verificado",
    "catch_all": "arriesgado",
    "inbox_full": "arriesgado",  # existe, pero ahora rebotaría
    "invalid": "invalido",
    "disabled": "invalido",
    "disposable": "invalido",
    "spamtrap": "invalido",
    "unknown": "desconocido",
}


class Reoon(Verificador):
    nombre = "reoon"
    creditos_por_email = 1.0
    timeout = 120.0  # el modo power puede tardar "más de un minuto"

    def __init__(self, clave: str, **opciones):
        super().__init__(**opciones)
        self._clave = clave

    def _consultar(self, email: str) -> ResultadoVerificacion:
        r = self._pedir("GET", URL, params={"email": email, "key": self._clave, "mode": "power"})
        if r.status_code == 429:
            raise ErrorTemporal("HTTP 429")
        datos = self._json(r)
        estado_reoon = str(datos.get("status") or "").lower()
        if estado_reoon == "error" or r.status_code != 200:
            motivo = str(datos.get("reason") or f"HTTP {r.status_code}")[:200]
            if "credit" in motivo.lower():
                raise SinCreditos(f"reoon: {motivo}")
            raise ErrorVerificador(f"reoon: {motivo}")
        if estado_reoon == "role_account":
            # Buzón de rol (info@, ventas@): vale si el buzón existe y el dominio no acepta todo.
            entregable = datos.get("is_deliverable") is True and datos.get("is_catch_all") is not True
            estado = "verificado" if entregable else "arriesgado"
        else:
            estado = _ESTADOS.get(estado_reoon, "desconocido")
        detalle = f"reoon power: {estado_reoon or 'sin estado'}"
        if datos.get("overall_score") is not None:
            detalle += f", puntuación {datos['overall_score']}"
        return ResultadoVerificacion(estado, detalle, 1.0)

    def saldo(self) -> float | None:
        try:
            r = self._pedir("GET", URL_SALDO, params={"key": self._clave})
            datos = self._json(r)
        except (ErrorTemporal, ErrorVerificador):
            return None
        if datos.get("status") != "success":
            motivo = str(datos.get("reason") or "clave no válida o inactiva")[:200]
            raise ErrorVerificador(f"reoon: {motivo}")
        partes = [datos.get("remaining_daily_credits"), datos.get("remaining_instant_credits")]
        numeros = [float(p) for p in partes if isinstance(p, (int, float))]
        return sum(numeros) if numeros else None
