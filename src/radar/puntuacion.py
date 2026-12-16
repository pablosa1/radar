"""Fase 6: puntuar (docs/01_especificacion.md, apartado 8), según la ficha del cliente.

El grupo mide el POTENCIAL de la empresa para el cliente; si ya se le puede escribir es otra cosa, el CONTACTO, que
se enseña aparte y decide qué se exporta (cambio del 2026-12-08: antes A y B exigían un email de persona verificado y
el lote entero acababa en C hasta verificar).

Grupo, en este orden:
1. Descartada, solo por lo que el cliente no puede atender: excluida; cerrada definitivamente según Google Maps
   (extensión de Maps, src/radar/maps.py); fuera de `municipios`; empleados fuera del
   rango de la ficha; una señal de `descartar_si`; o ningún servicio de la ficha posible (por zona o por sector).
   No descarta: no tener web, una web caída, no tener email ni ser de un tipo de negocio que no es objetivo (se
   aplica la misma lógica a todos los tipos; decidido por el usuario el 2026-12-08).
2. A: una señal clave + todas las de `requisitos_a`.
3. B: encaje >= `umbral_b` (sin señal clave o sin los requisitos de A).
4. C: el resto (encaje bajo).

Contacto (`contacto_de`): listo (email de persona verificado, o arriesgado si la ficha los acepta), plan_b (genérico
verificado a la atención de quien decide), por_verificar, arriesgado, generico o sin_email. Solo se exportan las
empresas de `exportar_grupos` con el contacto listo (smartlead.csv) o en plan B (smartlead_generico.csv).

Tipo de negocio (src/radar/tipo_negocio.py): el de la señal TIPO_NEGOCIO (nombre, sector del CSV y portada) o, si
aún no se ha calculado, el del nombre y el sector del CSV. Es sector objetivo si la ficha lo tiene en
`sectores_objetivo` (SECTOR_OBJETIVO se pone así al puntuar, para el encaje, los filtros y la exportación).

Señales de Instagram (src/radar/senales/instagram.py): se calculan al cargar las empresas con la última lectura de
la extensión y las medianas del lote; cuentan para el encaje como las demás (con su peso en la ficha).

Servicio: de los posibles (la provincia está en su zona, o no se sabe; y el sector vale), el que
tiene más de sus `senales` presentes. Se exporta con su oferta de entrada.
Un dato que falta (municipio, provincia, sector, empleados) nunca descarta: cuenta como dentro.

Encaje: suma de `pesos` de las señales presentes (las de apoyo sin peso valen 1). Una señal está
presente si su valor es sí, un texto o una lista no vacía; las revisiones manuales, si su último
valor es sí. Los puntos ordenan dentro de cada grupo (cada señal clave suma 10).

Una señal de confianza baja (p. ej. "sin Instagram" en una web pintada con JavaScript) no cuenta
ni como clave ni para el encaje; el motivo lo dice.
Estudio de redes (src/radar/estudio_redes.py): si una persona revisó su Instagram, SIN_INSTAGRAM sale de
lo que vio y no de los enlaces de la web (una web puede no enlazar un Instagram que sí existe).
Un email excluido nunca cuenta como utilizable, aunque esté verificado.

Plan B (`alternativa_generico` en la ficha): una empresa A o B sin email de persona utilizable, pero con persona y
con un genérico verificado, tiene `alternativa` = su grupo y sale en smartlead_generico.csv, a la atención de esa
persona.

La puntuación guardada (tabla puntuaciones) la mantiene al día src/radar/motor.py.
"""

import json
import re
import sqlite3
from dataclasses import dataclass, field

from radar.direcciones import direcciones_de
from radar.estudio_redes import cargar_revisiones, sin_instagram_revisado
from radar.exclusion import email_excluido, empresas_excluidas
from radar.ficha import PREFIJO_REVISION
from radar.maps import cerradas
from radar.nombres import sin_tildes
from radar.tipo_negocio import detectar, zonas_de_fila
from radar.zonas import provincia_de

PUNTOS_CLAVE = 10
VALORES_SI = {"si", "sí", "true", "1", "x", "yes"}
_WEB_CAIDA = {"caida": "web caída", "no_encontrada": "web no encontrada", "aparcada": "dominio aparcado",
              "sin_web": "sin web", "bloqueada_antibots": "web con antibots", "bloqueada_robots": "web cerrada a Radar",
              "redirige_fuera": "web que redirige fuera"}
CONTACTOS = {"listo": "listo para escribir", "plan_b": "plan B (genérico a la atención de quien decide)",
             "por_verificar": "email sin verificar", "arriesgado": "email de persona arriesgado",
             "generico": "solo email genérico", "sin_email": "sin email"}


@dataclass
class Senal:
    id: str
    nombre: str
    valor: object
    evidencia: str | None
    url: str | None
    confianza: str | None = None


@dataclass
class EmailEmpresa:
    id: int
    email: str
    tipo: str
    origen: str
    estado: str | None
    persona_id: int | None
    excluido: bool
    fuente: str | None = None  # web (o NULL) u hunter


@dataclass
class Empresa:
    id: int
    fila: dict
    excluida: bool
    senales: dict[str, Senal] = field(default_factory=dict)
    revisiones: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)  # campo → (valor, nota)
    personas: dict[int, dict] = field(default_factory=dict)
    emails: list[EmailEmpresa] = field(default_factory=list)
    redes: dict = field(default_factory=dict)  # estudio de redes: red → última RevisionRed
    direccion: dict | None = None  # dirección de su web (src/radar/direcciones.py)
    cerrada: str | None = None  # cerrada definitivamente según Google Maps: el motivo (src/radar/maps.py)


@dataclass
class Puntuacion:
    empresa: Empresa
    grupo: str  # A, B, C o descartada
    motivo: str
    puntos: int = 0
    claves: list[str] = field(default_factory=list)
    encaje: list[tuple[str, int]] = field(default_factory=list)
    senal_principal: Senal | None = None
    servicio: str = ""  # servicio de la ficha que proponer
    oferta_entrada: str = ""
    provincia: str | None = None
    sector: str = ""  # sector objetivo, si lo es
    alternativa: str | None = None  # plan B: grupo escribiendo al genérico a la atención de quien decide
    alternativa_persona: dict | None = None
    alternativa_email: EmailEmpresa | None = None
    contacto: str = "sin_email"  # clave de CONTACTOS
    contacto_detalle: str = ""
    tipo: str | None = None  # tipo de negocio
    tipo_evidencia: str | None = None
    plantilla: str = ""  # id de la plantilla de Smartlead (`plantillas` de la ficha); vacío si ninguna encaja


def presente(valor) -> bool:
    if valor is True:
        return True
    if isinstance(valor, (str, list, dict)):
        return len(valor) > 0
    return False


def _nombres_senales() -> dict[str, str]:
    from radar.senales.catalogo import catalogo

    return {k: d.nombre for k, d in catalogo().items()}


def cargar_empresas(con: sqlite3.Connection, lote_id: int, ids: list[int] | None = None) -> list[Empresa]:
    """Empresas del lote con sus señales, revisiones, personas y emails (solo las de `ids`, si se da)."""
    nombres = _nombres_senales()
    excluidas = set(empresas_excluidas(con, lote_id))
    empresas: dict[int, Empresa] = {}
    filtro, parametros = "", [lote_id]
    if ids is not None:
        filtro = f" AND e.id IN ({','.join('?' * len(ids))})" if ids else " AND 0"
        parametros += list(ids)
    for f in con.execute(
            "SELECT e.* FROM lote_empresas le JOIN empresas e ON e.id = le.empresa_id WHERE le.lote_id = ?"
            + filtro + " ORDER BY e.id", parametros):
        empresas[f["id"]] = Empresa(f["id"], _con_columnas_antiguas(dict(f)), f["id"] in excluidas)
    if not empresas:
        return []
    marcas = ",".join("?" * len(empresas))
    ids = list(empresas)
    for f in con.execute(f"SELECT * FROM senales_actuales WHERE empresa_id IN ({marcas})", ids):
        if f["senal"] not in nombres:  # una señal que se quitó del catálogo (ES_COMPETIDOR): su historia queda
            continue
        valor = json.loads(f["valor_json"]) if f["valor_json"] is not None else None
        empresas[f["empresa_id"]].senales[f["senal"]] = Senal(
            f["senal"], nombres.get(f["senal"], f["senal"]), valor, f["evidencia"], f["url_origen"], f["confianza"])
    for f in con.execute(f"SELECT * FROM revisiones_manuales WHERE empresa_id IN ({marcas}) ORDER BY revisada_en, id",
                         ids):
        empresas[f["empresa_id"]].revisiones[f["campo"]] = (f["valor"], f["nota"])  # la última manda
    for f in con.execute(f"SELECT * FROM personas WHERE empresa_id IN ({marcas})", ids):
        empresas[f["empresa_id"]].personas[f["id"]] = dict(f)
    for f in con.execute(f"SELECT * FROM emails WHERE empresa_id IN ({marcas}) ORDER BY id", ids):
        empresas[f["empresa_id"]].emails.append(EmailEmpresa(
            f["id"], f["email"], f["tipo"], f["origen"], f["estado_verificacion"], f["persona_id"],
            email_excluido(con, f["email"]), f["fuente"]))
    for empresa_id, direccion in direcciones_de(con, ids).items():
        empresas[empresa_id].direccion = direccion
    for empresa_id, motivo in cerradas(con, ids).items():
        empresas[empresa_id].cerrada = motivo
    for empresa_id, redes in cargar_revisiones(con, ids).items():
        e = empresas[empresa_id]
        e.redes = redes
        if "instagram" in redes:
            obs = sin_instagram_revisado(redes["instagram"])
            e.senales["SIN_INSTAGRAM"] = Senal("SIN_INSTAGRAM", nombres.get("SIN_INSTAGRAM", "SIN_INSTAGRAM"),
                                               obs.valor, obs.evidencia, obs.url_origen, obs.confianza)
    _senales_instagram(con, lote_id, empresas)
    _senales_meta(con, lote_id, empresas)
    return list(empresas.values())


def _senales_instagram(con: sqlite3.Connection, lote_id: int, empresas: dict[int, Empresa]) -> None:
    """Las señales de las métricas de Instagram (no se guardan: dependen de las medianas del lote de ahora)."""
    from radar.instagram_metricas import medianas, metricas_lote
    from radar.senales.catalogo import catalogo
    from radar.senales.instagram import FASE, DatosInstagram

    metricas = metricas_lote(con, lote_id)
    if not metricas:
        return
    lote = medianas(list(metricas.values()))
    definiciones = [d for d in catalogo().values() if d.fase == FASE]
    for empresa_id, m in metricas.items():
        if empresa_id not in empresas:
            continue
        datos = DatosInstagram(m, lote)
        for d in definiciones:
            obs = d.funcion(datos)
            empresas[empresa_id].senales[d.id] = Senal(d.id, d.nombre, obs.valor, obs.evidencia, obs.url_origen,
                                                       obs.confianza)


def _senales_meta(con: sqlite3.Connection, lote_id: int, empresas: dict[int, Empresa]) -> None:
    """Las señales de la Biblioteca de anuncios de Meta, de las empresas ya buscadas (no se guardan: dependen de las
    medianas del lote de ahora)."""
    from radar.meta_metricas import medianas, metricas_lote
    from radar.senales.catalogo import catalogo
    from radar.senales.meta import FASE, DatosMeta

    metricas = metricas_lote(con, lote_id)  # todo el lote: las medianas no dependen de qué empresas se puntúan
    if not metricas:
        return
    lote = medianas(list(metricas.values()))
    definiciones = [d for d in catalogo().values() if d.fase == FASE]
    for empresa_id, m in metricas.items():
        if empresa_id not in empresas:
            continue
        datos = DatosMeta(m, lote)
        for d in definiciones:
            obs = d.funcion(datos)
            empresas[empresa_id].senales[d.id] = Senal(d.id, d.nombre, obs.valor, obs.evidencia, obs.url_origen,
                                                       obs.confianza)


def _con_columnas_antiguas(fila: dict) -> dict:
    """Lotes importados antes de reconocer provincia, código postal y empleados: esos datos están en
    extra_json con el nombre de columna original. Se usan si las columnas nuevas están vacías."""
    from radar.csv_entrada import clave_columna
    from radar.importar import ALIAS

    faltan = [c for c in ("provincia", "codigo_postal", "empleados") if not fila.get(c)]
    if not faltan or not fila.get("extra_json"):
        return fila
    extra = {clave_columna(k): v for k, v in json.loads(fila["extra_json"]).items() if v}
    for campo in faltan:
        valor = next((extra[a] for a in (campo, *ALIAS.get(campo, ())) if a in extra), None)
        if valor:
            fila[campo] = valor
    return fila


def _revision(empresa: Empresa, senal: str) -> Senal | None:
    campo = senal[len(PREFIJO_REVISION):]
    valor, nota = empresa.revisiones.get(campo, (None, None))
    if valor is None or sin_tildes(str(valor).strip()) not in {sin_tildes(v) for v in VALORES_SI}:
        return None
    return Senal(senal, f"revisión manual: {campo.replace('_', ' ')}", True, nota or "revisión manual", None, "alta")


def senal_presente(empresa: Empresa, id_senal: str) -> Senal | None:
    if id_senal.startswith(PREFIJO_REVISION):
        return _revision(empresa, id_senal)
    s = empresa.senales.get(id_senal)
    return s if s is not None and presente(s.valor) else None


def _fuera(valor: str | None, permitidos: list[str]) -> bool:
    if not permitidos or not valor or not valor.strip():
        return False  # sin filtro, o la empresa no trae el dato: cuenta como dentro
    return sin_tildes(valor.strip()) not in {sin_tildes(p.strip()) for p in permitidos}


def utilizables(empresa: Empresa, ficha: dict) -> tuple[list[EmailEmpresa], list[EmailEmpresa], list[EmailEmpresa]]:
    """(personales para A/B, personales arriesgados que no se aceptan, genéricos utilizables)."""
    validos = ("verificado", "arriesgado") if ficha.get("aceptar_arriesgados") else ("verificado",)
    personales = [m for m in empresa.emails if m.tipo == "personal" and not m.excluido]
    buenos = [m for m in personales if m.estado in validos]
    arriesgados = [m for m in personales if m.estado == "arriesgado" and m not in buenos]
    genericos = [m for m in empresa.emails if m.tipo == "generico" and not m.excluido and m.estado != "invalido"]
    return buenos, arriesgados, genericos


def persona_principal(empresa: Empresa) -> dict | None:
    """Quien más decide de la empresa: probable dueño, luego el cargo más alto. Nunca alguien con un
    email excluido (pidió no ser tratado)."""
    con_baja = {m.persona_id for m in empresa.emails if m.excluido and m.persona_id is not None}
    personas = sorted((p for p in empresa.personas.values() if p["id"] not in con_baja),
                      key=lambda p: (not p.get("es_probable_dueno"), p.get("prioridad_cargo") or 99, p["id"]))
    return personas[0] if personas else None


def plan_b(empresa: Empresa, ficha: dict) -> tuple[dict, EmailEmpresa] | None:
    """(persona, genérico) para escribir al genérico a la atención de quien decide: si la ficha lo pide, la
    empresa no tiene email de persona utilizable, tiene persona y su genérico está verificado (o
    arriesgado, si la ficha acepta arriesgados)."""
    if not ficha.get("alternativa_generico"):
        return None
    buenos, _arriesgados, genericos = utilizables(empresa, ficha)
    persona = persona_principal(empresa)
    validos = ("verificado", "arriesgado") if ficha.get("aceptar_arriesgados") else ("verificado",)
    verificados = sorted((m for m in genericos if m.estado in validos),
                         key=lambda m: (m.estado != "verificado", m.origen != "publicado", m.id))
    if buenos or persona is None or not verificados:
        return None
    return persona, verificados[0]


def tipo_de(empresa: Empresa, ficha: dict) -> tuple[str | None, str | None]:
    """(tipo de negocio, evidencia): el de la señal TIPO_NEGOCIO; si aún no se calculó (señales de antes del
    2026-12-08), el SECTOR_OBJETIVO guardado si sigue en la ficha; y si no, por el nombre, el sector del CSV y el
    dominio."""
    s = empresa.senales.get("TIPO_NEGOCIO")
    if s is not None and isinstance(s.valor, str) and s.valor.strip():
        return s.valor, s.evidencia
    if s is None:
        guardado = empresa.senales.get("SECTOR_OBJETIVO")
        if guardado is not None and isinstance(guardado.valor, str) and guardado.valor in (
                ficha.get("sectores_objetivo") or {}):
            return guardado.valor, guardado.evidencia
    t = detectar(zonas_de_fila(empresa.fila), ficha)
    return (t.tipo, t.evidencia) if t else (None, None)


def sector_de(empresa: Empresa, ficha: dict) -> tuple[Senal | None, Senal | None]:
    """(sector objetivo, sector descartado): el tipo de negocio, si la ficha lo tiene en esa lista.

    Pone SECTOR_OBJETIVO en las señales de la empresa según el tipo (para el encaje, el filtro del panel y la
    exportación): manda sobre lo guardado, que pudo calcularse con otra ficha."""
    tipo, evidencia = tipo_de(empresa, ficha)
    nombres = _nombres_senales()
    salida = []
    for id_senal, campo in (("SECTOR_OBJETIVO", "sectores_objetivo"), ("SECTOR_DESCARTADO", "sectores_descartados")):
        es = tipo is not None and tipo in (ficha.get(campo) or {})
        s = Senal(id_senal, nombres.get(id_senal, id_senal), tipo if es else False,
                  f"tipo de negocio: {tipo}" + (f" ({evidencia})" if evidencia else "") if tipo else
                  "tipo de negocio sin reconocer", None, "media")
        empresa.senales[id_senal] = s
        salida.append(s if es else None)
    return salida[0], salida[1]


def rango_empleados(texto: str | None) -> tuple[int, float] | None:
    """'6-10' → (6, 10); 'más de 50' → (51, inf); 'menos de 5' → (0, 4); '12' → (12, 12)."""
    if not texto:
        return None
    limpio = sin_tildes(texto).replace(".", "")
    numeros = [int(n) for n in re.findall(r"\d+", limpio)]
    if not numeros:
        return None
    if len(numeros) == 1:
        n = numeros[0]
        if re.search(r"mas de|>|\+|o mas", limpio):
            return (n + (0 if re.search(r"\+|o mas|>=", limpio) else 1), float("inf"))
        if re.search(r"menos de|<", limpio):
            return (0, n - (0 if "<=" in limpio else 1))
        return (n, n)
    return (min(numeros), max(numeros))


def _empleados_fuera(empresa: Empresa, ficha: dict) -> str | None:
    rango = ficha.get("empleados") or {}
    empleados = rango_empleados(empresa.fila.get("empleados"))
    if empleados is None or not rango:
        return None
    minimo, maximo = rango.get("min"), rango.get("max")
    if minimo is not None and empleados[1] < minimo:
        return f"demasiado pequeña: {empresa.fila['empleados']} empleados (mínimo {minimo})"
    if maximo is not None and empleados[0] > maximo:
        return f"demasiado grande: {empresa.fila['empleados']} empleados (máximo {maximo})"
    return None


def provincia_empresa(empresa: Empresa) -> str | None:
    """La del CSV (provincia, código postal o municipio); si no la trae, la de la dirección de su web y, si
    tampoco, la del municipio más cercano a las coordenadas de la lista."""
    from radar import geo

    f = empresa.fila
    provincia = (provincia_de(f.get("provincia"), f.get("codigo_postal"), f.get("municipio"))
                 or (empresa.direccion or {}).get("provincia"))
    if provincia is None and (c := geo.coordenadas_csv(f)):
        provincia = geo.provincia_por_coordenadas(*c)
    return provincia


def contacto_de(empresa: Empresa, ficha: dict) -> tuple[str, str]:
    """(estado del contacto, explicación): si ya se le puede escribir y por qué no (clave de CONTACTOS)."""
    buenos, arriesgados, genericos = utilizables(empresa, ficha)
    if buenos:
        return "listo", f"email de persona {buenos[0].estado}"
    if plan_b(empresa, ficha):
        return "plan_b", "genérico verificado, a la atención de quien decide"
    if [m for m in empresa.emails if m.tipo == "personal" and not m.excluido and m.estado is None]:
        return "por_verificar", "email de persona sin verificar (radar verificar)"
    if arriesgados:
        return "arriesgado", "email de persona arriesgado (el dominio acepta todo)"
    if genericos:
        return "generico", "solo email genérico" + ("" if any(m.estado == "verificado" for m in genericos)
                                                    else " (sin verificar)")
    fila = empresa.fila
    if not fila["dominio"]:
        por_que = "sin web" + (" (usa la de su marca)" if fila.get("web_marca") else "")
    elif fila["estado_perfil"] in _WEB_CAIDA:
        por_que = _WEB_CAIDA[fila["estado_perfil"]]
    elif fila["estado_perfil"] is None:
        por_que = "falta el perfil de su web"
    elif not empresa.emails:
        por_que = "no se encontró ninguno (radar decisores)"
    else:
        por_que = "inválidos, desconocidos o excluidos"
    return "sin_email", f"sin email: {por_que}"


def puntuar_empresa(empresa: Empresa, ficha: dict) -> Puntuacion:
    fila = empresa.fila
    provincia = provincia_empresa(empresa)
    tipo, tipo_evidencia = tipo_de(empresa, ficha)
    objetivo, _descartado = sector_de(empresa, ficha)
    contacto, contacto_detalle = contacto_de(empresa, ficha)

    def descartada(motivo: str) -> Puntuacion:
        return Puntuacion(empresa, "descartada", motivo, provincia=provincia, contacto=contacto,
                          contacto_detalle=contacto_detalle, tipo=tipo, tipo_evidencia=tipo_evidencia)

    if empresa.excluida:
        return descartada("excluida (lista de exclusión)")
    if empresa.cerrada:
        return descartada(empresa.cerrada)
    if _fuera(fila.get("municipio"), ficha.get("municipios") or []):
        return descartada(f"fuera de zona: {fila['municipio']}")
    if motivo := _empleados_fuera(empresa, ficha):
        return descartada(motivo)
    for id_senal in ficha.get("descartar_si") or []:
        s = senal_presente(empresa, id_senal)
        if s is not None:
            return descartada(f"{s.nombre}" + (f" ({s.evidencia})" if s.evidencia else ""))

    # Servicios: dónde se puede dar cada uno y a qué sectores. Sin ninguno posible, descartada.
    servicios = ficha.get("servicios") or []
    posibles, por_que_no = [], []
    for sv in servicios:
        if sv["provincias"] and provincia is not None and provincia not in sv["provincias"]:
            por_que_no.append(f"{sv['nombre']}: {provincia} queda fuera de su zona")
        elif sv["solo_sectores_objetivo"] and objetivo is None:
            por_que_no.append(f"{sv['nombre']}: solo para sectores objetivo")
        else:
            posibles.append(sv)
    if servicios and not posibles:
        return descartada("ningún servicio encaja: " + "; ".join(por_que_no))

    bajas: list[str] = []

    def cuenta(s: Senal | None) -> bool:
        if s is None:
            return False
        if s.confianza == "baja":
            if s.nombre not in bajas:
                bajas.append(s.nombre)
            return False
        return True

    claves = [s for s in (senal_presente(empresa, k) for k in ficha.get("senales_clave") or []) if cuenta(s)]
    pesos = {k: 1 for k in ficha.get("senales_apoyo") or []} | dict(ficha.get("pesos") or {})
    encaje = [(s, p) for s, p in ((senal_presente(empresa, k), p) for k, p in pesos.items() if p) if cuenta(s)]
    puntos_encaje = sum(p for _s, p in encaje)
    detalle_encaje = (f"encaje {puntos_encaje}" + (" (" + ", ".join(
        f"{s.nombre}{'' if p > 0 else f' {p}'}" for s, p in encaje) + ")" if encaje else ""))
    if bajas:
        detalle_encaje += f" · sin contar por confianza baja: {', '.join(bajas)}"
    principal = claves[0] if claves else max(
        (s for s, p in encaje if p > 0), key=lambda s: pesos[s.id], default=None)

    # Servicio que proponer: el posible con más señales a favor (a igualdad, el primero de la ficha).
    servicio = max(posibles, key=lambda sv: (sum(cuenta(senal_presente(empresa, k)) for k in sv["senales"]),
                                             -posibles.index(sv)), default=None)
    resultado = Puntuacion(empresa, "C", "", PUNTOS_CLAVE * len(claves) + puntos_encaje,
                           [s.id for s in claves], [(s.id, p) for s, p in encaje], principal,
                           servicio=servicio["nombre"] if servicio else "",
                           oferta_entrada=(servicio or {}).get("oferta_entrada") or "", provincia=provincia,
                           sector=str(objetivo.valor) if objetivo else "", contacto=contacto,
                           contacto_detalle=contacto_detalle, tipo=tipo, tipo_evidencia=tipo_evidencia)

    faltan = [k for k in ficha.get("requisitos_a") or [] if not cuenta(senal_presente(empresa, k))]
    nombres = _nombres_senales()
    umbral_b = int(ficha.get("umbral_b", 1))
    if claves and not faltan:
        resultado.grupo, resultado.motivo = "A", f"A: {', '.join(s.nombre for s in claves)} · {detalle_encaje}"
    elif puntos_encaje >= umbral_b:
        sin_a = (f"{', '.join(s.nombre for s in claves)}, pero falta {', '.join(nombres.get(k, k) for k in faltan)}"
                 if claves else "sin señal clave")
        resultado.grupo, resultado.motivo = "B", f"B: {sin_a} · {detalle_encaje}"
    else:
        resultado.motivo = f"C: encaje bajo (umbral {umbral_b}) · {detalle_encaje}"
    resultado.motivo += f" · contacto: {contacto_detalle}"
    if contacto == "plan_b" and resultado.grupo in ("A", "B") and (alternativa := plan_b(empresa, ficha)):
        resultado.alternativa = resultado.grupo
        resultado.alternativa_persona, resultado.alternativa_email = alternativa
    # El caso del email (plantilla): si dice qué servicio propone, manda sobre el elegido por las señales.
    resultado.plantilla = elegir_plantilla(empresa, ficha, resultado.servicio, resultado.grupo,
                                           [sv["nombre"] for sv in posibles])
    regla = next((p for p in ficha.get("plantillas") or [] if p["id"] == resultado.plantilla), {})
    # La nota del email (señal principal) tiene que ser del caso: la primera señal suya que tiene la empresa.
    del_caso = list(regla.get("senales") or []) + [k for lista in regla.get("alguna") or [] for k in lista]
    resultado.senal_principal = next((s for s in (senal_presente(empresa, k) for k in del_caso) if cuenta(s)),
                                     resultado.senal_principal)
    propone = regla.get("propone")
    if propone:
        servicio = next(sv for sv in posibles if sv["nombre"] == propone)
        resultado.servicio, resultado.oferta_entrada = servicio["nombre"], servicio.get("oferta_entrada") or ""
    if servicio is not None:
        resultado.motivo += f" · servicio: {servicio['nombre']}"
        if len(posibles) > 1:
            resultado.motivo += f" (también {', '.join(sv['nombre'] for sv in posibles if sv is not servicio)})"
        if provincia is None and any(sv["provincias"] for sv in posibles):
            resultado.motivo += (" · zona sin confirmar (ni el CSV ni su web dan una provincia o un código postal"
                                 " reconocible)")
    return resultado


def elegir_plantilla(empresa: Empresa, ficha: dict, servicio: str, grupo: str,
                     posibles: list[str] | None = None) -> str:
    """La primera plantilla de la ficha que encaja (docs/07): su servicio y sus grupos, todas sus `senales`, al
    menos una de cada lista de `alguna` y ninguna de `sin`. Las señales de confianza baja no cuentan.
    `propone`: ese servicio tiene que estar entre los `posibles` para la empresa (si no se dan, ser el
    propuesto)."""
    def esta(id_senal: str) -> bool:
        s = senal_presente(empresa, id_senal)
        return s is not None and s.confianza != "baja"

    for p in ficha.get("plantillas") or []:
        if (p.get("servicio") and p["servicio"] != servicio) or (p.get("grupos") and grupo not in p["grupos"]):
            continue
        if p.get("propone") and p["propone"] not in (posibles if posibles is not None else [servicio]):
            continue
        if (all(esta(k) for k in p.get("senales") or []) and all(any(esta(k) for k in lista)
                                                                 for lista in p.get("alguna") or [])
                and not any(esta(k) for k in p.get("sin") or [])):
            return p["id"]
    return ""


def nombre_plantilla(ficha: dict | None, id_plantilla: str) -> str:
    return next((p["nombre"] for p in (ficha or {}).get("plantillas") or [] if p["id"] == id_plantilla), "")


ORDEN_GRUPOS = {"A": 0, "B": 1, "C": 2, "descartada": 3}


def puntuar(con: sqlite3.Connection, lote_id: int, ficha: dict, cliente: str) -> list[Puntuacion]:
    """Puntúa todas las empresas del lote y guarda el resultado (sustituye la puntuación anterior)."""
    from radar import motor

    version = motor.version(con)
    resultados = [puntuar_empresa(e, ficha) for e in cargar_empresas(con, lote_id)]
    resultados.sort(key=lambda r: (ORDEN_GRUPOS[r.grupo], -r.puntos, r.empresa.fila["dominio"] or ""))
    motor.guardar(con, lote_id, ficha, cliente, resultados, version)
    return resultados
