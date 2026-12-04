"""Reacher autoalojado (check-if-email-exists).

Documentación oficial (leída el 2026-12-04): https://docs.reacher.email/ y su openapi.json
(https://github.com/reacherhq/check-if-email-exists, backend/openapi.json, versión 0.11).

- POST <REACHER_URL>/v1/check_email con {"to_email": "<email>"}.
- Si el servidor tiene `header_secret`, se manda en la cabecera x-reacher-secret (REACHER_SECRET en .env).
- is_reachable: safe, risky, invalid, unknown. `risky` junta catch-all, buzón lleno, desechables y
  direcciones de rol; se separan con smtp.* y misc.*.
- Sin coste por crédito, pero hace la comprobación SMTP desde nuestro servidor (puerto 25 abierto y
  buena reputación de la IP, o un proxy SOCKS5 configurado en el servidor de Reacher).
- No documenta el formato de los errores: cualquier respuesta distinta de 200 para la fase.
"""

from radar.verificadores.base import ErrorTemporal, ErrorVerificador, ResultadoVerificacion, Verificador


class Reacher(Verificador):
    nombre = "reacher"
    creditos_por_email = 0.0
    timeout = 120.0  # sin límite propio en el servidor por defecto

    def __init__(self, url: str, secreto: str | None = None, **opciones):
        super().__init__(**opciones)
        self._url = url.rstrip("/") + "/v1/check_email"
        self._cabeceras = {"x-reacher-secret": secreto} if secreto else {}

    def _consultar(self, email: str) -> ResultadoVerificacion:
        r = self._pedir("POST", self._url, json={"to_email": email}, headers=self._cabeceras)
        if r.status_code == 429:
            raise ErrorTemporal("HTTP 429")
        if r.status_code in (401, 403):
            raise ErrorVerificador(f"reacher: acceso denegado (HTTP {r.status_code}); revisa REACHER_SECRET")
        if r.status_code != 200:
            raise ErrorVerificador(f"reacher: HTTP {r.status_code}")
        datos = self._json(r)
        alcance = str(datos.get("is_reachable") or "").lower()
        smtp = datos.get("smtp") if isinstance(datos.get("smtp"), dict) else {}
        misc = datos.get("misc") if isinstance(datos.get("misc"), dict) else {}
        if alcance == "safe":
            estado = "verificado"
        elif alcance == "invalid" or (alcance == "risky" and (misc.get("is_disposable") or smtp.get("is_disabled"))):
            estado = "invalido"
        elif alcance == "risky":
            # Buzón de rol que existe en un dominio que no acepta todo: vale como verificado.
            existe = smtp.get("is_deliverable") is True and not smtp.get("is_catch_all") and not smtp.get("has_full_inbox")
            estado = "verificado" if existe and misc.get("is_role_account") else "arriesgado"
        else:
            estado = "desconocido"
        motivos = [k for k in ("is_catch_all", "has_full_inbox", "is_disabled") if smtp.get(k)]
        motivos += [k for k in ("is_disposable", "is_role_account") if misc.get(k)]
        detalle = f"reacher: {alcance or 'sin estado'}" + (f" ({', '.join(motivos)})" if motivos else "")
        return ResultadoVerificacion(estado, detalle, 0.0)
