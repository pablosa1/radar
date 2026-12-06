"""Hunter (API v2, Domain Search): emails de personas que Hunter ha visto con el dominio de la empresa.

Documentación oficial (leída el 2026-12-06): https://hunter.io/api-documentation/v2#domain-search

- GET https://api.hunter.io/v2/domain-search?domain=<dominio>&type=personal&limit=10, con la clave en
  la cabecera X-API-KEY (así no va en la URL). En el plan gratis, limit + offset no puede pasar de 10.
- data.emails[]: value, type (personal/generic), confidence, first_name, last_name, position,
  seniority (junior/senior/executive), department, decision_maker, sources[{domain, uri, ...}],
  provenance (found/inferred). data.pattern: formato de la empresa ("{first}.{last}").
  De cada email solo se usa nombre, cargo, email y una fuente: ni teléfono ni redes (docs/05).
- Créditos: una búsqueda cuenta si devuelve al menos un resultado; la cabecera X-Credits-Used dice
  cuánto gastó (0 si fue gratis, por ejemplo al repetirla en el mismo periodo).
- 401: clave no válida. 403: límite de velocidad (15/s, 500/min). 429: cupo agotado.
- Saldo: GET /v2/account (gratis) → data.requests.credits.remaining (cuentas con un solo saldo) o
  data.requests.searches.remaining. Esa respuesta trae también el nombre y el email del titular de la
  cuenta: no se leen ni se guardan.
"""

from dataclasses import dataclass, field

import httpx

from radar.fuentes.cliente import ClaveNoValida, ClienteApi, ErrorFuente, SinCreditos, TiempoAgotado

URL = "https://api.hunter.io/v2/domain-search"
URL_CUENTA = "https://api.hunter.io/v2/account"
LIMITE = 10

# Formatos de Hunter → formatos de Radar (emails.FORMATOS).
FORMATOS_HUNTER = {
    "{first}": "nombre",
    "{first}.{last}": "nombre.apellido1",
    "{first}_{last}": "nombre_apellido1",
    "{first}{last}": "nombreapellido1",
    "{f}.{last}": "inicial.apellido1",
    "{f}{last}": "inicial+apellido1",
    "{first}.{l}": "nombre.inicial",
    "{last}": "apellido1",
}


@dataclass
class ResultadoDominio:
    emails: list[dict] = field(default_factory=list)  # solo los personales
    formato: str | None = None  # ya traducido a un formato de Radar
    creditos: float = 0.0


class HunterDominio(ClienteApi):
    nombre = "hunter"

    def __init__(self, clave: str, **opciones):
        super().__init__(**opciones)
        self._cabeceras = {"X-API-KEY": clave}

    @staticmethod
    def _espera_403(r: httpx.Response) -> float | None:
        return 2.0 if r.status_code == 403 else None  # límite de velocidad: se espera y se repite

    def _motivo(self, r: httpx.Response) -> str:
        try:
            errores = r.json().get("errors") or []
            return str(errores[0].get("details") or errores[0].get("id"))[:200]
        except (ValueError, AttributeError, IndexError, KeyError):
            return f"HTTP {r.status_code}"

    def buscar(self, dominio: str) -> ResultadoDominio:
        r = self._pedir("GET", URL, params={"domain": dominio, "type": "personal", "limit": LIMITE},
                        headers=self._cabeceras, reintentar=self._espera_403)
        if r.status_code == 401:
            raise ClaveNoValida("hunter: la clave no es válida (HTTP 401)")
        if r.status_code == 429:
            raise SinCreditos("hunter: cupo de búsquedas agotado (HTTP 429)")
        if r.status_code in (400, 451):  # dominio no válido o que pidió no ser tratado: nada, sin coste
            return ResultadoDominio(creditos=self._creditos(r, 0.0))
        if r.status_code != 200:
            raise ErrorFuente(f"hunter: {self._motivo(r)} (HTTP {r.status_code})")
        datos = self._json(r).get("data") or {}
        emails = [e for e in datos.get("emails") or []
                  if isinstance(e, dict) and e.get("value") and e.get("type") == "personal"]
        patron = str(datos.get("pattern") or "").strip().lower()
        return ResultadoDominio(emails, FORMATOS_HUNTER.get(patron),
                                self._creditos(r, 1.0 if datos.get("emails") else 0.0))

    @staticmethod
    def _creditos(r: httpx.Response, por_defecto: float) -> float:
        try:
            return float(r.headers["X-Credits-Used"])
        except (KeyError, ValueError):
            return por_defecto

    def saldo(self) -> float | None:
        """Búsquedas que quedan (consulta gratuita). None si no se sabe."""
        try:
            r = self._pedir("GET", URL_CUENTA, headers=self._cabeceras)
        except (ErrorFuente, TiempoAgotado):
            return None
        if r.status_code == 401:
            raise ClaveNoValida("hunter: la clave no es válida (HTTP 401)")
        if r.status_code != 200:
            return None
        peticiones = (self._json(r).get("data") or {}).get("requests") or {}
        for clave in ("credits", "searches"):
            restante = (peticiones.get(clave) or {}).get("remaining")
            if isinstance(restante, (int, float)):
                return float(restante)
        return None
