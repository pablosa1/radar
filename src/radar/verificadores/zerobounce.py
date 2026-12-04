"""ZeroBounce (API v2).

Documentación oficial (leída el 2026-12-04):
https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-validate-emails

- GET https://api-eu.zerobounce.net/v2/validate?api_key=<clave>&email=<email>
  Se usa el servidor de la UE (hay también uno general y otro en EE. UU.): los emails son datos personales.
- status: valid, invalid, catch-all, unknown, spamtrap, abuse, do_not_mail; más sub_status.
- "will never consume a credit for any unknown result": unknown = 0 créditos; el resto, 1.
- Error: {"error": "Invalid API Key or your account ran out of credits"} (no distingue los dos casos).
- Saldo: GET /v2/getcredits?api_key=<clave> → {"Credits": n}; -1 = clave no válida.
- Límite: 80.000 peticiones en 10 s; 200 peticiones con clave mala en 1 h bloquean una hora.
"""

from radar.verificadores.base import (
    ErrorTemporal,
    ErrorVerificador,
    ResultadoVerificacion,
    SinCreditos,
    Verificador,
)

URL = "https://api-eu.zerobounce.net/v2/validate"
URL_SALDO = "https://api-eu.zerobounce.net/v2/getcredits"

_ESTADOS = {
    "valid": "verificado",
    "catch-all": "arriesgado",
    "unknown": "desconocido",
    "invalid": "invalido",
    "spamtrap": "invalido",
    "abuse": "invalido",  # gente que marca como spam
}
# do_not_mail incluye direcciones de rol (info@...) que existen: esas quedan como arriesgadas.
_NO_ENVIAR_PERO_EXISTE = {"role_based", "role_based_catch_all"}


class ZeroBounce(Verificador):
    nombre = "zerobounce"
    creditos_por_email = 1.0
    timeout = 45.0  # el proveedor corta a los 30 s por defecto

    def __init__(self, clave: str, **opciones):
        super().__init__(**opciones)
        self._clave = clave

    def _consultar(self, email: str) -> ResultadoVerificacion:
        r = self._pedir("GET", URL, params={"api_key": self._clave, "email": email, "ip_address": ""})
        if r.status_code == 429:
            raise ErrorTemporal("HTTP 429")
        datos = self._json(r)
        if datos.get("error") or r.status_code != 200:
            motivo = str(datos.get("error") or f"HTTP {r.status_code}")[:200]
            if "credit" in motivo.lower():
                raise SinCreditos(f"zerobounce: {motivo}")
            raise ErrorVerificador(f"zerobounce: {motivo}")
        estado_zb = str(datos.get("status") or "").lower()
        sub = str(datos.get("sub_status") or "").lower()
        if estado_zb == "do_not_mail":
            estado = "arriesgado" if sub in _NO_ENVIAR_PERO_EXISTE else "invalido"
        else:
            estado = _ESTADOS.get(estado_zb, "desconocido")
        creditos = 0.0 if estado_zb == "unknown" else 1.0
        detalle = f"zerobounce: {estado_zb or 'sin estado'}" + (f" / {sub}" if sub else "")
        return ResultadoVerificacion(estado, detalle, creditos)

    def saldo(self) -> float | None:
        try:
            datos = self._json(self._pedir("GET", URL_SALDO, params={"api_key": self._clave}))
        except (ErrorTemporal, ErrorVerificador):
            return None
        try:
            creditos = float(datos.get("Credits"))
        except (TypeError, ValueError):
            return None
        if creditos < 0:
            raise ErrorVerificador("zerobounce: la clave no es válida")
        return creditos
