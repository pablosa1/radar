"""SerpApi (búsqueda de Google por API): propone webs para las empresas que llegaron sin web.

Decidido por el usuario el 2026-12-07 (docs/05, "Buscadores"). Radar no lee google.com: pregunta a
SerpApi, que devuelve los resultados en JSON. Cada web propuesta se comprueba después visitando su
portada (src/radar/buscar_web.py) y cruzándola con los datos de la fila.

Documentación oficial (leída el 2026-12-07): https://serpapi.com/search-api, /organic-results, /account-api
y /api-status-and-error-codes.

- GET https://serpapi.com/search?engine=google&q=...&gl=es&hl=es&google_domain=google.es&api_key=...
  La clave solo puede ir en la URL: ningún mensaje de error lleva la URL (fuentes/cliente.py).
- organic_results[]: position, title, link, displayed_link, snippet. knowledge_graph puede traer website.
- Una búsqueda gasta 1 crédito; repetida en menos de 1 hora con los mismos parámetros sale de su caché y
  es gratis. Radar cuenta 1 siempre (por lo alto).
- Errores: clave "error" en el JSON. 401 clave no válida; 429 límite por hora o cuenta sin búsquedas.
- Saldo: GET https://serpapi.com/account.json?api_key=... (gratis) → total_searches_left. Esa respuesta
  trae también el email del titular: no se lee ni se guarda.
"""

from dataclasses import dataclass, field

import httpx

from radar.fuentes.cliente import ClaveNoValida, ClienteApi, ErrorFuente, SinCreditos, TiempoAgotado

URL = "https://serpapi.com/search"
URL_CUENTA = "https://serpapi.com/account.json"
MAX_RESULTADOS = 10


@dataclass
class ResultadoBusqueda:
    enlaces: list[dict] = field(default_factory=list)  # [{link, title, origen, snippet}] en el orden de Google
    creditos: float = 1.0


class SerpApi(ClienteApi):
    nombre = "serpapi"

    def __init__(self, clave: str, **opciones):
        super().__init__(**opciones)
        self._clave = clave

    def _motivo(self, r: httpx.Response) -> str:
        try:
            return str(r.json().get("error") or f"HTTP {r.status_code}")[:200]
        except (ValueError, AttributeError):
            return f"HTTP {r.status_code}"

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        params = {"engine": "google", "q": consulta, "gl": "es", "hl": "es", "google_domain": "google.es",
                  "api_key": self._clave}
        r = self._pedir("GET", URL, params=params)
        if r.status_code == 401:
            raise ClaveNoValida("serpapi: la clave no es válida (HTTP 401)")
        if r.status_code == 429:
            raise SinCreditos(f"serpapi: {self._motivo(r)} (HTTP 429)")
        if r.status_code != 200:
            raise ErrorFuente(f"serpapi: {self._motivo(r)} (HTTP {r.status_code})")
        datos = self._json(r)
        enlaces = []
        web = (datos.get("knowledge_graph") or {}).get("website")
        if isinstance(web, str) and web:
            enlaces.append({"link": web, "title": "ficha de Google", "origen": "knowledge_graph"})
        for o in datos.get("organic_results") or []:
            if isinstance(o, dict) and isinstance(o.get("link"), str):
                enlaces.append({"link": o["link"], "title": str(o.get("title") or "")[:120], "origen": "organico",
                                "snippet": str(o.get("snippet") or "")[:500]})
        # Sin resultados también trae "error" ("Google hasn't returned any results..."): no es un fallo.
        return ResultadoBusqueda(enlaces[:MAX_RESULTADOS])

    def saldo(self) -> float | None:
        """Búsquedas que quedan (consulta gratuita). None si no se sabe."""
        try:
            r = self._pedir("GET", URL_CUENTA, params={"api_key": self._clave})
        except (ErrorFuente, TiempoAgotado):
            return None
        if r.status_code == 401:
            raise ClaveNoValida("serpapi: la clave no es válida (HTTP 401)")
        if r.status_code != 200:
            return None
        restante = self._json(r).get("total_searches_left")
        return float(restante) if isinstance(restante, (int, float)) else None
