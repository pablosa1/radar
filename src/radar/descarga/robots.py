"""Interpretación de robots.txt (RFC 9309) para el agente RadarBot.

- 200: se aplican sus reglas (con comodines `*` y `$`, gracias a protego).
- 4xx (no existe, prohibido...): se puede rastrear todo.
- 5xx o sin respuesta: no se puede rastrear nada.
Un grupo `User-agent: RadarBot` tiene prioridad sobre `User-agent: *`.
"""

from dataclasses import dataclass, field

from protego import Protego

AGENTE = "RadarBot"


@dataclass
class Robots:
    reglas: Protego | None = None  # None = sin reglas
    bloquea_todo: bool = False
    url: str | None = None
    sitemaps: list[str] = field(default_factory=list)

    def permite(self, url: str) -> bool:
        if self.bloquea_todo:
            return False
        if self.reglas is None:
            return True
        return self.reglas.can_fetch(url, AGENTE)

    def crawl_delay(self) -> float | None:
        if self.reglas is None:
            return None
        return self.reglas.crawl_delay(AGENTE)


def interpretar(estado_http: int | None, texto: str, url: str | None = None) -> Robots:
    if estado_http is None or estado_http >= 500:
        return Robots(bloquea_todo=True, url=url)
    if estado_http >= 400:
        return Robots(url=url)
    reglas = Protego.parse(texto)
    return Robots(reglas=reglas, url=url, sitemaps=list(reglas.sitemaps))
