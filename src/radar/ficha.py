"""Ficha del cliente (docs/04_arquitectura.md): validación.

Todos los campos son opcionales salvo que se diga otra cosa; un campo que no existe es un error
(así se detectan las erratas, como `senales_calve`). Las señales tienen que existir en el catálogo o
ser una revisión manual (`revision_manual:<campo>`).

Campos propios de Radar, además de los de docs/04 (puntuación, ver src/radar/puntuacion.py):
- `pesos`: puntos de encaje por señal (las de apoyo valen 1 si no se dice otra cosa; pueden restar).
- `umbral_b`: puntos de encaje mínimos para el grupo B.
- `requisitos_a`: señales que además hacen falta para el grupo A (si faltan, se queda en B).
- `servicios`: lo que vende el cliente, cada uno con su zona (`provincias`; vacío = toda España),
  si solo vale para los sectores objetivo, las señales que lo hacen encajar y la oferta de entrada.
  Una empresa a la que no le encaja ningún servicio queda descartada.
- `sectores_objetivo` y `sectores_descartados`: nombre del sector → palabras que lo delatan en el nombre, la
  columna `sector` del CSV o el título, la descripción y los encabezados de la web (src/radar/tipo_negocio.py).
  Son tipos de negocio: el objetivo suma al encaje; el descartado ya no descarta, solo se informa.
- `empleados`: rango (`min`, `max`); fuera de él, descartada (solo si el CSV trae los empleados).
- `plantillas`: qué plantilla de Smartlead lleva cada empresa (docs/07). Se prueban en orden y se queda la primera
  que encaja: `servicio` (el propuesto), `grupos`, `senales` (todas), `alguna` (al menos una; con listas de listas,
  al menos una de cada lista) y `sin` (ninguna). Su `id` sale en la columna `plantilla` de los CSV. Con `propone`,
  la plantilla solo vale si ese servicio es posible para la empresa (su zona y su sector) y, si se elige, es el
  servicio que se le propone, con su oferta de entrada: así el texto y la oferta van de la mano.
- `alternativa_generico` (plan B): si una empresa tiene a quien decide pero ningún email suyo utilizable,
  se verifica su email genérico y, si sale bien, va a smartlead_generico.csv a la atención de esa persona
  (con el grupo que tendría con su email). Desactivado por defecto.
"""

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from radar.errores import ErrorRadar

PREFIJO_REVISION = "revision_manual:"
GRUPOS = ("A", "B", "C")


class Servicio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str
    provincias: list[str] = Field(default_factory=list)  # vacío = toda España
    solo_sectores_objetivo: bool = False
    senales: list[str] = Field(default_factory=list)  # por qué le encaja este servicio
    oferta_entrada: str | None = None

    @field_validator("provincias")
    @classmethod
    def _provincias(cls, valor: list[str]) -> list[str]:
        from radar.zonas import mismas_provincias

        return sorted(mismas_provincias(valor))


class Plantilla(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9_]+$")  # lo que sale en la columna `plantilla` de smartlead.csv
    nombre: str
    servicio: str | None = None  # solo si el servicio propuesto es este
    propone: str | None = None  # solo si este servicio es posible, y entonces se propone este (con su oferta)
    grupos: list[str] = Field(default_factory=list)  # vacío = cualquiera
    senales: list[str] = Field(default_factory=list)  # todas presentes
    alguna: list[list[str]] = Field(default_factory=list)  # al menos una de cada lista
    sin: list[str] = Field(default_factory=list)  # ninguna presente

    @field_validator("alguna", mode="before")
    @classmethod
    def _alguna(cls, valor):
        """`alguna: [A, B]` es una sola lista; `alguna: [[A, B], [C, D]]`, una de cada."""
        if isinstance(valor, list) and valor and all(isinstance(v, str) for v in valor):
            return [valor]
        return valor

    @field_validator("grupos")
    @classmethod
    def _grupos(cls, valor: list[str]) -> list[str]:
        valor = [g.strip().upper() for g in valor]
        malos = [g for g in valor if g not in GRUPOS]
        if malos:
            raise ValueError(f"grupos no válidos: {', '.join(malos)} (valen A, B y C)")
        return valor

    def todas_las_senales(self) -> list[str]:
        return self.senales + [s for lista in self.alguna for s in lista] + self.sin


class Rango(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min: int | None = Field(default=None, ge=0)
    max: int | None = Field(default=None, ge=0)


class Ficha(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cliente: str | None = None
    nombre: str | None = None
    oferta: str | None = None
    senales_clave: list[str] = Field(default_factory=list)
    senales_apoyo: list[str] = Field(default_factory=list)
    descartar_si: list[str] = Field(default_factory=list)
    pesos: dict[str, int] = Field(default_factory=dict)
    umbral_b: int = Field(default=1, ge=0)
    requisitos_a: list[str] = Field(default_factory=list)
    servicios: list[Servicio] = Field(default_factory=list)
    sectores_objetivo: dict[str, list[str]] = Field(default_factory=dict)
    sectores_descartados: dict[str, list[str]] = Field(default_factory=dict)
    empleados: Rango | None = None
    palabras_vacante: list[str] = Field(default_factory=list)
    cargos_preferidos: list[list[str]] = Field(default_factory=list)
    max_personas_por_empresa: int = Field(default=2, ge=1, le=5)
    exportar_grupos: list[str] = Field(default_factory=lambda: ["A", "B"])
    aceptar_arriesgados: bool = False
    alternativa_generico: bool = False
    municipios: list[str] = Field(default_factory=list)  # filtro general; mejor `servicios[].provincias`
    plantillas: list[Plantilla] = Field(default_factory=list)

    @field_validator("exportar_grupos")
    @classmethod
    def _grupos(cls, valor: list[str]) -> list[str]:
        valor = [g.strip().upper() for g in valor]
        malos = [g for g in valor if g not in GRUPOS]
        if malos:
            raise ValueError(f"grupos no válidos: {', '.join(malos)} (valen A, B y C)")
        return valor

    @field_validator("cargos_preferidos")
    @classmethod
    def _cargos(cls, valor: list[list[str]]) -> list[list[str]]:
        if any(not grupo for grupo in valor):
            raise ValueError("cada grupo de cargos necesita al menos un cargo")
        return valor

    @field_validator("sectores_objetivo", "sectores_descartados")
    @classmethod
    def _sectores(cls, valor: dict[str, list[str]]) -> dict[str, list[str]]:
        vacios = [k for k, palabras in valor.items() if not palabras]
        if vacios:
            raise ValueError(f"sector sin palabras: {', '.join(vacios)}")
        return valor


def _senales_conocidas() -> set[str]:
    from radar.senales.catalogo import catalogo

    return set(catalogo())


def validar_ficha(datos: dict, cliente: str, ruta) -> dict:
    """La ficha validada, con los valores por defecto puestos. ErrorRadar con un mensaje claro si no vale."""
    try:
        ficha = Ficha.model_validate(datos)
    except ValidationError as error:
        problemas = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'ficha'}: {e['msg']}" for e in error.errors())
        raise ErrorRadar(f"La ficha {ruta} no es válida: {problemas}") from None
    if ficha.cliente is not None and ficha.cliente.strip().lower() != cliente:
        raise ErrorRadar(f"La ficha {ruta} dice cliente: {ficha.cliente}, pero el archivo es de {cliente}")
    conocidas = _senales_conocidas()
    listas = {campo: list(getattr(ficha, campo)) for campo in
              ("senales_clave", "senales_apoyo", "descartar_si", "pesos", "requisitos_a")}
    for s in ficha.servicios:
        listas[f"servicios ({s.nombre})"] = s.senales
    nombres_servicio = {s.nombre for s in ficha.servicios}
    vistos: set[str] = set()
    for pl in ficha.plantillas:
        if pl.id in vistos:
            raise ErrorRadar(f"La ficha {ruta}: la plantilla {pl.id} está repetida")
        if pl.id == "ninguna":  # el panel usa «ninguna» para filtrar las empresas sin plantilla
            raise ErrorRadar(f"La ficha {ruta}: «ninguna» no puede ser el id de una plantilla")
        vistos.add(pl.id)
        for servicio in (pl.servicio, pl.propone):
            if servicio is not None and servicio not in nombres_servicio:
                raise ErrorRadar(f"La ficha {ruta}: la plantilla {pl.id} pide el servicio «{servicio}», que no está"
                                 " en `servicios`")
        listas[f"plantillas ({pl.id})"] = pl.todas_las_senales()
    for campo, senales in listas.items():
        for senal in senales:
            if senal.startswith(PREFIJO_REVISION):
                if campo == "descartar_si" or not senal[len(PREFIJO_REVISION):].strip():
                    raise ErrorRadar(f"La ficha {ruta}: {campo} no admite «{senal}»")
            elif senal not in conocidas:
                raise ErrorRadar(f"La ficha {ruta}: la señal {senal} de {campo} no existe (radar informe las lista)")
    return ficha.model_dump()
