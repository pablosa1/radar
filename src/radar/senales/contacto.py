"""Señales de contacto (docs/02_senales.md). Las calcula `radar decisores` (y EMAIL_STATUS,
`radar verificar`), no `radar senales`.

No llevan nombres ni emails en la evidencia: esos datos personales viven solo en las tablas
personas y emails, con su origen, para poder borrarlos con `radar olvidar`.
"""

from radar.senales.catalogo import Observacion, desconocido, senal
from radar.senales.contexto import Contexto


def _resultado(ctx: Contexto):
    return ctx.memo.get("decisores")


def _como(p) -> str:
    """Cómo se encontró a la persona, sin su nombre: el método en la web o la otra fuente."""
    from radar.decisores import FUENTES

    return f"método: {p.metodo}" if p.fuente == "web" else f"fuente: {FUENTES[p.fuente]}"


def _falta(ctx: Contexto) -> str | None:
    if motivo := ctx.falta_web():
        return motivo
    if _resultado(ctx) is None:
        return "falta la fase de decisores (radar decisores)"
    return None


@senal("CONTACT_FORM_URL", "Formulario de contacto", "Página con un formulario para escribir a la empresa.",
       fase="decisores")
def contact_form_url(ctx: Contexto) -> Observacion:
    if motivo := _falta(ctx):
        return desconocido(motivo)
    url = _resultado(ctx).formulario
    if url:
        return Observacion(url, "formulario con campo de mensaje", url, "alta")
    revisadas = 1 + len(ctx.internas_de("contacto"))
    return Observacion(False, f"sin formulario en {revisadas} página(s) revisada(s)", ctx.portada.url, "media")


@senal("CONTACT_FOUND", "Persona encontrada", "Se encontró al menos una persona que decide.", fase="decisores")
def contact_found(ctx: Contexto) -> Observacion:
    if motivo := _falta(ctx):
        return desconocido(motivo)
    personas = _resultado(ctx).personas
    paginas = 1 + len([p for p in ctx.internas if p.cuerpo])
    if personas:
        metodos = ", ".join(sorted({p.metodo for p in personas}))
        return Observacion(True, f"{len(personas)} persona(s) ({metodos})", personas[0].url, "alta")
    return Observacion(False, f"nadie con cargo reconocible en {paginas} página(s)", ctx.portada.url, "media")


@senal("DECISION_MAKER_TITLE", "Cargo de quien decide", "Cargo de la persona más prioritaria.", fase="decisores")
def decision_maker_title(ctx: Contexto) -> Observacion:
    if motivo := _falta(ctx):
        return desconocido(motivo)
    personas = _resultado(ctx).personas
    if not personas:
        return desconocido("no se encontró a nadie")
    p = personas[0]
    cargo = p.cargo or ("titular de la web (aviso legal)" if p.metodo == "aviso_legal" else None)
    if not cargo:
        return desconocido("la persona encontrada no tiene cargo")
    return Observacion(cargo, _como(p), p.url, p.confianza)


@senal("LIKELY_OWNER", "Probablemente es el dueño", "La persona más prioritaria es dueña, fundadora o titular.",
       fase="decisores")
def likely_owner(ctx: Contexto) -> Observacion:
    if motivo := _falta(ctx):
        return desconocido(motivo)
    personas = _resultado(ctx).personas
    if not personas:
        return desconocido("no se encontró a nadie")
    p = personas[0]
    if p.dueno:
        motivo = "titular en el aviso legal" if p.metodo == "aviso_legal" and not p.cargo else f"cargo «{p.cargo}»"
        return Observacion(True, f"{motivo} ({_como(p)})", p.url, p.confianza)
    return Observacion(False, f"cargo «{p.cargo}» ({_como(p)})", p.url, p.confianza)


@senal("EMAIL_PATTERN", "Formato de email de la empresa",
       "Aprendido de emails publicados que coinciden con una persona encontrada.", fase="decisores")
def email_pattern(ctx: Contexto) -> Observacion:
    if motivo := _falta(ctx):
        return desconocido(motivo)
    r = _resultado(ctx)
    if r.formato:
        formato, compuesto = r.formato
        detalle = "" if compuesto == "punto" else f" (nombre compuesto: {compuesto})"
        if r.formato_fuente == "hunter":
            return Observacion(formato, "el que da Hunter para el dominio (búsqueda por dominio)", None, "media")
        return Observacion(formato + detalle, f"visto en {r.formato_evidencias} email(s) publicado(s) de la empresa",
                           None, "alta" if r.formato_evidencias > 1 else "media")
    if not r.personas:
        return desconocido("sin personas con las que comparar los emails publicados")
    return desconocido("ningún email publicado coincide con las personas encontradas")


@senal("RAZON_SOCIAL", "Razón social y CIF", "Titular de la web si es una sociedad, según el aviso legal.",
       fase="decisores")
def razon_social(ctx: Contexto) -> Observacion:
    if motivo := _falta(ctx):
        return desconocido(motivo)
    r = _resultado(ctx)
    legales = ctx.internas_de("aviso_legal", "privacidad")
    if not legales:
        return desconocido("no se pudo leer el aviso legal ni la privacidad")
    if r.razon_social or r.cif:
        valor = " · ".join(x for x in (r.razon_social, f"CIF {r.cif}" if r.cif else None) if x)
        return Observacion(valor, "aviso legal / privacidad", r.url_legal or legales[0].url, "media")
    from radar.decisores import parece_texto_legal

    leidas = [p for p in legales if parece_texto_legal(p)]
    if not leidas:
        return desconocido("el aviso legal y la privacidad descargados no traen texto legal (se pintan con"
                           " JavaScript o la web devuelve otra página, como la portada)")
    return Observacion(False, "sin sociedad como titular (puede ser un autónomo)", leidas[0].url, "media")



_ORDEN_ESTADOS = ("verificado", "arriesgado", "desconocido", "invalido")


@senal("EMAIL_STATUS", "Estado del email", "Resultado de la verificación del mejor email de la empresa.",
       fase="verificar", creditos=True)
def email_status(ctx: Contexto) -> Observacion:
    filas = ctx.memo.get("verificacion")
    if filas is None:
        return desconocido("falta la verificación (radar verificar)")
    if not filas:
        return desconocido("la empresa no tiene emails (radar decisores)")
    grupo = [f for f in filas if f["estado_verificacion"]]
    if not grupo:
        return desconocido("ningún email comprobado todavía")
    # El mejor estado de todos; a igualdad, el email de persona.
    mejor = min(grupo, key=lambda f: (_ORDEN_ESTADOS.index(f["estado_verificacion"]), f["tipo"] != "personal"))
    tipo = "email de persona" if mejor["tipo"] == "personal" else "email genérico"
    evidencia = f"{tipo}, {mejor['verificador']} ({len(grupo)} comprobado(s))"
    confianza = "alta" if mejor["estado_verificacion"] in ("verificado", "invalido") else "media"
    return Observacion(mejor["estado_verificacion"], evidencia, None, confianza)


MAX_MUNICIPIOS = 5  # los que se nombran en la nota (las franquicias pueden tener decenas)


@senal("VARIAS_OFICINAS", "Varias oficinas",
       "Sus páginas de contacto dan direcciones con calle en dos o más municipios: empresa que crece.",
       fase="decisores")
def varias_oficinas(ctx: Contexto) -> Observacion:
    # Solo las páginas de contacto: en la portada de una inmobiliaria salen las direcciones de sus inmuebles.
    from bs4 import BeautifulSoup

    from radar.direcciones import _visible, de_schema, de_texto

    if motivo := ctx.falta_web():
        return desconocido(motivo)
    paginas = ctx.internas_de("contacto")
    if not paginas:
        return desconocido("sin página de contacto descargada (radar decisores)")
    oficinas: dict[str, str] = {}  # municipio → URL donde sale
    for pagina in paginas:
        sopa = BeautifulSoup(pagina.texto[:2_000_000], "lxml")
        for d in de_schema(pagina, sopa)[0] + de_texto(_visible(sopa), pagina.url):
            if d.calle and d.municipio:
                oficinas.setdefault(d.municipio, pagina.url)
    if len(oficinas) >= 2:
        nombres = sorted(oficinas)
        lista = ", ".join(nombres[:MAX_MUNICIPIOS]) + (f" y {len(nombres) - MAX_MUNICIPIOS} más"
                                                       if len(nombres) > MAX_MUNICIPIOS else "")
        return Observacion(nombres, f"oficinas en {len(nombres)} municipios: {lista}", next(iter(oficinas.values())),
                           "media")
    return Observacion(False, f"{len(oficinas)} municipio(s) con dirección en {len(paginas)} página(s) de contacto",
                       paginas[0].url, "media")
