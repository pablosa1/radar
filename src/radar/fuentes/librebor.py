"""LibreBOR API v2: datos del BORME (Registro Mercantil) por NIF o por nombre.

Documentación oficial (leída el 2026-12-06): https://docs.librebor.me/ y su OpenAPI
(https://docs.librebor.me/swagger/es/librebor-openapi.yaml).

- Autenticación HTTP Basic con AccessId y AccessKey (LIBREBOR_ACCESS_ID y LIBREBOR_ACCESS_KEY en .env).
- Producción https://api.librebor.me/v2; pruebas gratis con datos fijos en https://sandbox-api.librebor.me/v2.
- GET /company/by-nif/{nif}/ y /company/by-slug/{slug}/ → {"company": {..., "active_positions": [...]}}.
  Cada cargo: name_person, slug_person, role (abreviatura del BORME, "Adm. Unico"), date_from, date_to, type.
  400 = NIF no válido, 404 = no existe (ninguno de los dos cobra).
- GET /company/search/?query=...&province=<código INE> → {"companies": [{name, slug, province, status}],
  "total_results"}. Gratis con menos de 100 resultados.
- Créditos: cobra 1 la consulta con éxito de una empresa y la búsqueda con 100 resultados o más; nada
  más (ni los 400/404 ni el saldo). GET /balance/ (gratis) → {"api": {"balance", "subscription":
  {"requests_current_period", "requests_included"}}}.
- 401: credenciales no válidas. 429: límite de peticiones por minuto u hora (cabecera Retry-After).
"""

from dataclasses import dataclass, field

import httpx

from radar.fuentes.cliente import ClaveNoValida, ClienteApi, ErrorFuente, SinCreditos, TiempoAgotado

URL = "https://api.librebor.me/v2"
URL_SANDBOX = "https://sandbox-api.librebor.me/v2"
RESULTADOS_DE_PAGO = 100  # una búsqueda con tantos resultados o más cuesta un crédito


@dataclass
class EmpresaBorme:
    nombre: str
    slug: str
    nif: str | None = None
    estado: str | None = None  # active, inactive, dissolved, renamed, transformed
    cargos: list[dict] = field(default_factory=list)  # los vigentes (active_positions)


@dataclass
class Saldo:
    balance: float | None
    usadas: float | None  # consultas de este periodo
    incluidas: float | None  # las que incluye el plan


def _numero(valor) -> float | None:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


class LibreBOR(ClienteApi):
    nombre = "librebor"

    def __init__(self, access_id: str, access_key: str, *, sandbox: bool = False, **opciones):
        super().__init__(**opciones)
        self.base = URL_SANDBOX if sandbox else URL
        self.sandbox = sandbox
        self._auth = httpx.BasicAuth(access_id, access_key)

    def _get(self, ruta: str, **params) -> httpx.Response:
        r = self._pedir("GET", f"{self.base}{ruta}", params=params or None, auth=self._auth,
                        reintentar=self._espera_429)
        if r.status_code == 401:
            raise ClaveNoValida("librebor: las credenciales no son válidas (HTTP 401)")
        if r.status_code in (402, 403):
            raise SinCreditos(f"librebor: {self._motivo(r)} (HTTP {r.status_code})")
        return r

    @staticmethod
    def _espera_429(r: httpx.Response) -> float | None:
        if r.status_code != 429:
            return None
        return _numero(r.headers.get("Retry-After")) or 5.0

    def _motivo(self, r: httpx.Response) -> str:
        try:
            error = r.json().get("error") or {}
            return str(error.get("message") or error.get("code") or f"HTTP {r.status_code}")[:200]
        except (ValueError, AttributeError):
            return f"HTTP {r.status_code}"

    def _empresa(self, r: httpx.Response) -> tuple[EmpresaBorme | None, float]:
        """(empresa, créditos). Un 400 o 404 no existe y no cobra."""
        if r.status_code in (400, 404):
            return None, 0.0
        if r.status_code != 200:
            raise ErrorFuente(f"librebor: {self._motivo(r)} (HTTP {r.status_code})")
        datos = self._json(r).get("company")
        if not isinstance(datos, dict) or not datos.get("name"):
            raise ErrorFuente("librebor: respuesta sin empresa")
        cargos = [c for c in datos.get("active_positions") or [] if isinstance(c, dict)]
        return EmpresaBorme(str(datos["name"]), str(datos.get("slug") or ""), datos.get("nif"), datos.get("status"),
                            cargos), 1.0

    def empresa_por_nif(self, nif: str) -> tuple[EmpresaBorme | None, float]:
        return self._empresa(self._get(f"/company/by-nif/{nif}/"))

    def empresa_por_slug(self, slug: str) -> tuple[EmpresaBorme | None, float]:
        return self._empresa(self._get(f"/company/by-slug/{slug}/"))

    def buscar(self, texto: str, provincia: int | None = None) -> tuple[list[dict], float]:
        """(empresas cuyo nombre coincide, créditos)."""
        params = {"query": texto}
        if provincia:
            params["province"] = provincia
        r = self._get("/company/search/", **params)
        if r.status_code == 400:
            return [], 0.0
        if r.status_code != 200:
            raise ErrorFuente(f"librebor: {self._motivo(r)} (HTTP {r.status_code})")
        datos = self._json(r)
        empresas = [e for e in datos.get("companies") or [] if isinstance(e, dict) and e.get("slug")]
        total = _numero(datos.get("total_results")) or len(empresas)
        return empresas, 1.0 if total >= RESULTADOS_DE_PAGO else 0.0

    def saldo(self) -> Saldo | None:
        """Saldo y uso del periodo (consulta gratuita). None si no se puede saber."""
        try:
            r = self._get("/balance/")
        except ClaveNoValida:
            raise
        except (ErrorFuente, TiempoAgotado):  # un fallo aquí no debe impedir ver la estimación
            return None
        if r.status_code != 200:
            return None
        api = self._json(r).get("api") or {}
        suscripcion = api.get("subscription") or {}
        return Saldo(_numero(api.get("balance")), _numero(suscripcion.get("requests_current_period")),
                     _numero(suscripcion.get("requests_included")))
