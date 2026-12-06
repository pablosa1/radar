"""Comandos de Radar (docs/04_arquitectura.md, "Comandos")."""

from pathlib import Path

import typer

from radar import __version__
from radar.config import cargar_env, carpeta_datos, contacto, ruta_bd
from radar.db import conectar, version_esquema
from radar.errores import ErrorRadar

app = typer.Typer(
    help="Radar: señales, decisores y emails verificados a partir de un CSV de webs.",
    no_args_is_help=True,
    add_completion=False,
)
exclusiones_app = typer.Typer(help="Lista de exclusión central (dominios y emails).", no_args_is_help=True)
app.add_typer(exclusiones_app, name="exclusiones")


def _fallar(error: ErrorRadar) -> None:
    typer.echo(f"Error: {error}", err=True)
    raise typer.Exit(code=2)


def _ver_version(valor: bool) -> None:
    if valor:
        typer.echo(f"radar {__version__}")
        raise typer.Exit()


@app.callback()
def principal(
    version: bool = typer.Option(
        False, "--version", help="Muestra la versión y sale.", callback=_ver_version, is_eager=True
    ),
) -> None:
    """Radar: señales, decisores y emails verificados a partir de un CSV de webs."""
    import sys

    # Con la salida redirigida, Windows escribe en cp1252: un carácter que no cabe (→) no debe tumbar el comando.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(errors="replace")
    cargar_env()


@app.command()
def iniciar() -> None:
    """Crea datos/radar.db y aplica las migraciones."""
    ruta = ruta_bd()
    con = conectar(ruta)
    typer.echo(f"Base de datos lista en {ruta} (versión del esquema {version_esquema(con)}).")


@app.command()
def importar(
    archivo: Path = typer.Argument(..., help="CSV de empresas. Columna obligatoria: web."),
    cliente: str = typer.Option(..., "--cliente", help="Cliente del lote, por ejemplo mafix."),
    lote: str = typer.Option(..., "--lote", help="Nombre del lote, por ejemplo murcia-hosteleria-01."),
) -> None:
    """Importa un CSV de empresas en un lote."""
    from radar.config import carpeta_clientes, cargar_ficha
    from radar.importar import importar_csv

    try:
        if cargar_ficha(cliente) is None:
            raise ErrorRadar(f"No existe la ficha del cliente {cliente}: crea {carpeta_clientes()}/"
                             f"{cliente.strip().lower()}.yaml (ver clientes/mafix.yaml).")
        r = importar_csv(conectar(ruta_bd()), archivo, cliente, lote)
    except ErrorRadar as error:
        _fallar(error)
    nombres_sep = {";": "punto y coma", ",": "coma", "\t": "tabulador", "": "ninguno, una sola columna"}
    typer.echo(f"Leído {r.archivo}: {r.filas} filas (separador {nombres_sep[r.separador]}, codificación {r.codificacion}).")
    typer.echo(f"Lote {r.lote}:")
    typer.echo(f"  Empresas con web:          {r.empresas_con_web} ({r.empresas_nuevas} nuevas, {r.empresas_reutilizadas} ya conocidas)")
    typer.echo(f"  Duplicadas en el archivo:  {r.duplicadas_en_archivo}")
    if r.ya_en_lote:
        typer.echo(f"  Ya estaban en el lote:     {r.ya_en_lote}")
    detalle = ", ".join(f"{n} {m}" for m, n in r.motivos_sin_web.items())
    typer.echo(f"  Sin web:                   {r.sin_web}" + (f" ({detalle})" if detalle else ""))
    typer.echo(f"  Excluidas:                 {r.excluidas}")
    if r.decisores or r.decisores_no_reconocidos:
        typer.echo(f"  Decisores del CSV:         {r.decisores} personas nuevas (las junta radar decisores)"
                   + (f" · {r.decisores_no_reconocidos} valores que no parecen un nombre (se guardan como columna)"
                      if r.decisores_no_reconocidos else ""))


@app.command()
def estado(
    lote: str = typer.Option(None, "--lote", help="Nombre del lote. Sin él, lista los lotes."),
) -> None:
    """Resume el avance de cada fase de un lote."""
    from radar.estado import listar_lotes, resumen_lote

    con = conectar(ruta_bd())
    try:
        lineas = resumen_lote(con, lote) if lote else listar_lotes(con)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo("\n".join(lineas))


@exclusiones_app.command("importar")
def exclusiones_importar(
    archivo: Path = typer.Argument(..., help="CSV con columnas tipo (dominio o email), valor y motivo."),
) -> None:
    """Importa exclusiones desde un CSV (tipo, valor, motivo)."""
    from radar.exclusion import importar_csv

    try:
        r = importar_csv(conectar(ruta_bd()), archivo)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Exclusiones nuevas: {r.nuevas} · ya estaban: {r.repetidas} · inválidas: {len(r.invalidas)}")
    for aviso in r.invalidas:
        typer.echo(f"  {aviso}")


@exclusiones_app.command("anadir")
def exclusiones_anadir(
    tipo: str = typer.Argument(..., help="dominio o email"),
    valor: str = typer.Argument(..., help="El dominio o el email."),
    motivo: str = typer.Option(None, "--motivo", help="Por qué se excluye, por ejemplo 'pidió baja'."),
) -> None:
    """Añade un dominio o un email a la lista de exclusión."""
    from radar.exclusion import anadir, normalizar_valor

    try:
        nueva = anadir(conectar(ruta_bd()), tipo.lower(), valor, motivo, origen="manual")
        valor = normalizar_valor(tipo.lower(), valor)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Excluido {tipo.lower()} {valor}." if nueva else f"{valor} ya estaba en la lista de exclusión.")


@app.command()
def perfil(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    forzar: bool = typer.Option(False, "--forzar", help="Volver a descargar aunque haya perfil reciente."),
    sin_gtm: bool = typer.Option(False, "--sin-gtm", help="No descargar el contenedor de Google Tag Manager."),
) -> None:
    """Descarga portada, robots.txt, sitemap y GTM de cada empresa."""
    from radar.descarga.cache import Cache
    from radar.descarga.cliente import ClienteDescarga
    from radar.importar import id_de_lote
    from radar.perfil import empresas_pendientes, ejecutar_perfil

    con = conectar(ruta_bd())
    try:
        cliente = ClienteDescarga(contacto())
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    pendientes = empresas_pendientes(con, lote_id, forzar=forzar, limite=limite)
    n = len(pendientes.empresas)
    typer.echo(
        f"Lote {lote}: {pendientes.con_web} empresas con web · {pendientes.excluidas} excluidas"
        f" · {pendientes.recientes} con perfil reciente (se reutiliza)."
    )
    if not n:
        typer.echo("No hay empresas que analizar.")
        return
    typer.echo(
        f"Se van a analizar {n} empresas: entre {3 * n} y {7 * n} peticiones (más redirecciones y reintentos),"
        " gratis."
        f" Identificador: {cliente.user_agent}"
    )

    def avisar(dominio, resultado):
        typer.echo(f"  {dominio}: {resultado.estado}" + (f" ({resultado.detalle})" if resultado.detalle else ""))

    r = ejecutar_perfil(con, lote_id, pendientes.empresas, cliente, Cache(carpeta_datos()),
                        con_gtm=not sin_gtm, avisar=avisar)
    partes = " · ".join(f"{estado} {cuantas}" for estado, cuantas in sorted(r.por_estado.items()))
    typer.echo(f"Hecho: {r.procesadas} empresas ({partes}). {r.peticiones} peticiones.")
    if r.aplazadas:
        typer.echo(f"{r.aplazadas} empresas pidieron esperar (429/503) y se reintentaron al final.")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} empresas dieron un error interno de Radar (marcadas como caida). Revísalo.")


@app.command()
def senales(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    forzar: bool = typer.Option(False, "--forzar", help="Guardar las observaciones aunque no hayan cambiado."),
) -> None:
    """Detecta las señales de cada empresa con lo ya descargado (sin peticiones)."""
    from radar.descarga.cache import Cache
    from radar.importar import id_de_lote
    from radar.senales.catalogo import catalogo
    from radar.senales.ejecucion import ejecutar_senales

    con = conectar(ruta_bd())
    try:
        lote_id = id_de_lote(con, lote)
        r = ejecutar_senales(con, lote_id, Cache(carpeta_datos()), limite=limite, forzar=forzar)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Lote {lote}: {r.procesadas} empresas analizadas · {r.excluidas} excluidas"
               f" · {r.sin_perfil} sin perfil todavía.")
    if r.sin_perfil:
        typer.echo(f"Para analizar las que faltan: radar perfil --lote {lote}")
    if not r.ficha:
        typer.echo("Aviso: el cliente del lote no tiene ficha en clientes/; ES_COMPETIDOR y HIRING_ROLE"
                   " quedan como desconocidas.")
    typer.echo(f"Observaciones nuevas o cambiadas: {r.nuevas} · sin cambios: {r.sin_cambios}.")
    nombres = {id_senal: d.nombre for id_senal, d in catalogo().items()}
    if r.positivas:
        typer.echo("Empresas con cada señal en «sí»:")
        for id_senal, n in sorted(r.positivas.items(), key=lambda x: -x[1]):
            typer.echo(f"  {nombres.get(id_senal, id_senal)}: {n}")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} señales dieron un error interno de Radar (guardadas como desconocidas).")
    typer.echo("Detalle de una empresa: radar informe <web>")


@app.command()
def informe(web: str = typer.Argument(..., help="Web o dominio de la empresa.")) -> None:
    """Muestra cada señal de una empresa con su evidencia y su origen."""
    from radar.senales.informe import informe_empresa

    con = conectar(ruta_bd())
    try:
        lineas = informe_empresa(con, web)
    except ErrorRadar as error:
        _fallar(error)
    for linea in lineas:
        typer.echo(linea)


@app.command()
def decisores(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    forzar: bool = typer.Option(False, "--forzar", help="Volver a descargar las páginas internas."),
    max_candidatos: int = typer.Option(1, "--max-candidatos", min=1, max=3,
                                       help="Emails deducidos por persona si no se conoce el formato."),
) -> None:
    """Busca quién decide y deduce su email (hasta 6 páginas internas por empresa)."""
    from radar.decisores import MAX_PAGINAS_INTERNAS, ejecutar_decisores
    from radar.descarga.cache import Cache
    from radar.descarga.cliente import ClienteDescarga
    from radar.importar import id_de_lote

    con = conectar(ruta_bd())
    try:
        cliente = ClienteDescarga(contacto())
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Lote {lote}: se buscan decisores en las empresas con perfil ok (como mucho"
               f" {MAX_PAGINAS_INTERNAS} páginas internas por empresa, gratis). Identificador: {cliente.user_agent}")

    def avisar(dominio, mensaje):
        typer.echo(f"  {dominio}: {mensaje}")

    try:
        r = ejecutar_decisores(con, lote_id, cliente, Cache(carpeta_datos()), limite=limite, forzar=forzar,
                               max_candidatos=max_candidatos, avisar=avisar)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Hecho: {r.procesadas} empresas · {r.excluidas} excluidas · {r.sin_perfil_ok} sin perfil ok.")
    if r.descargadas:
        typer.echo(f"Páginas internas: {r.paginas} útiles en {r.descargadas} empresas ({r.peticiones} peticiones).")
    typer.echo(f"Personas: {r.personas} en {r.con_persona} empresas"
               + (f" ({r.de_otras_fuentes} del CSV, el BORME o Hunter)." if r.de_otras_fuentes else "."))
    typer.echo(f"Emails: {r.emails_publicados} de persona publicados · {r.deducidos} deducidos"
               f" ({r.con_formato} empresas con formato aprendido) · {r.genericos} genéricos.")
    if not r.ficha:
        typer.echo("Aviso: el cliente del lote no tiene ficha en clientes/; se usan los cargos por defecto.")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} errores internos de Radar. Revísalos arriba.")
    typer.echo(f"Siguiente: radar verificar --lote {lote} --max-creditos N. Detalle: radar informe <web>")
    typer.echo(f"Para las empresas sin persona: radar borme --lote {lote} --max-creditos N y, como último recurso,"
               f" radar hunter --lote {lote} --max-creditos N (gastan créditos).")


@app.command()
def verificar(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(..., "--max-creditos", min=0,
                                       help="Créditos como mucho en esta ejecución (obligatorio)."),
    verificador: str = typer.Option("reoon", "--verificador", help="reoon, zerobounce, hunter o reacher."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    forzar: bool = typer.Option(False, "--forzar", help="Repetir aunque se comprobara hace menos de 90 días."),
    genericos: bool = typer.Option(False, "--genericos", help="Verificar también los emails genéricos (info@...)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación."),
) -> None:
    """Verifica los emails con el proveedor elegido (gasta créditos)."""
    from radar.importar import id_de_lote
    from radar.verificacion import ejecutar_verificacion, preparar
    from radar.verificadores import ErrorVerificador, crear_verificador

    con = conectar(ruta_bd())
    try:
        lote_id = id_de_lote(con, lote)
        v = crear_verificador(verificador)
    except ErrorRadar as error:
        _fallar(error)
    try:
        plan = preparar(con, lote_id, genericos=genericos, forzar=forzar, limite=limite)
        typer.echo(f"Lote {lote} · verificador {v.nombre}.")
        typer.echo(f"Por comprobar: {len(plan.pendientes)} emails · ya comprobados (caché): {plan.en_cache}"
                   f" · excluidos: {plan.excluidos} · genéricos sin verificar: {plan.genericos_omitidos}"
                   f" · candidatos de personas ya verificadas: {plan.persona_ya_verificada}")
        if not plan.pendientes:
            typer.echo("Nada que verificar. No se ha gastado ningún crédito.")
            return
        estimacion = plan.estimacion(v)
        typer.echo(f"Créditos estimados: como mucho {estimacion:g} · límite de esta ejecución: {max_creditos:g}")
        if estimacion > max_creditos and v.creditos_por_email:
            typer.echo(f"Aviso: con ese límite se comprueban como mucho {int(max_creditos // v.creditos_por_email)}.")
        try:
            saldo = v.saldo()
        except ErrorVerificador as error:
            _fallar(error)
        if saldo is not None:
            typer.echo(f"Saldo en {v.nombre}: {saldo:g} créditos.")
        if not si and not typer.confirm("¿Verificar ahora? Gasta créditos reales", default=False):
            typer.echo("Cancelado. No se ha gastado ningún crédito.")
            return

        r = ejecutar_verificacion(con, lote_id, v, plan, max_creditos=max_creditos,
                                  avisar=lambda mensaje: typer.echo(f"  {mensaje}"))
    finally:
        v.cerrar()
    estados = " · ".join(f"{e} {r.estados[e]}" for e in ("verificado", "arriesgado", "invalido", "desconocido")
                         if r.estados.get(e))
    typer.echo(f"Comprobados: {r.comprobados}" + (f" ({estados})" if estados else "")
               + f" · créditos gastados: {r.creditos:g}.")
    if r.saltados:
        typer.echo(f"No hizo falta comprobar {r.saltados} candidatos: su persona ya salió verificada.")
    if r.excluidos_al_momento:
        typer.echo(f"{r.excluidos_al_momento} emails entraron en la lista de exclusión durante la verificación.")
    if r.exclusiones_nuevas:
        typer.echo(f"{r.exclusiones_nuevas} personas pidieron no ser tratadas (según {v.nombre}):"
                   " añadidas a la lista de exclusión.")
    if r.parada:
        typer.echo(f"Parada: {r.parada}. Quedan {r.sin_hacer} sin comprobar.")
        if r.errores or "sin créditos" in r.parada:
            raise typer.Exit(code=1)


EMPRESAS_SANDBOX = {"B70410956": "Sibucu 360 SL", "A46103834": "Mercadona SA"}  # datos fijos del sandbox


def _probar_librebor() -> None:
    """Consulta dos empresas de ejemplo en el sandbox de LibreBOR (gratis) y muestra qué se guardaría."""
    from radar.fuentes import crear_librebor
    from radar.fuentes.borme import candidatos_borme
    from radar.fuentes.cliente import ErrorFuente

    try:
        cliente = crear_librebor(sandbox=True)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo("Sandbox de LibreBOR (datos de ejemplo, sin coste). No se guarda nada.")
    try:
        for nif, nombre in EMPRESAS_SANDBOX.items():
            try:
                empresa, _c = cliente.empresa_por_nif(nif)
            except ErrorFuente as error:
                _fallar(error)
            if empresa is None:
                typer.echo(f"  {nombre} ({nif}): no encontrada")
                continue
            personas = candidatos_borme(empresa)
            typer.echo(f"  {empresa.nombre} ({nif}, {empresa.estado or 'estado desconocido'}):"
                       f" {len(empresa.cargos)} cargos vigentes → {len(personas)} persona(s) que deciden")
            for p in personas:
                n = p["nombre"]
                typer.echo(f"    {n.completo} · nombre «{n.nombre}», apellidos «{n.apellido1}"
                           f"{' ' + n.apellido2 if n.apellido2 else ''}» · {p['cargo']} · {p['detalle']}")
    finally:
        cliente.cerrar()
    typer.echo("Si los nombres salen bien partidos, las credenciales y la lectura funcionan.")


def _fuente_de_pago(servicio: str, lote: str, max_creditos: float, limite: int | None, todas: bool, forzar: bool,
                    si: bool) -> None:
    """Común a `radar borme` y `radar hunter`: plan, estimación, saldo, confirmación y ejecución."""
    from radar.descarga.cache import Cache
    from radar.fuentes import crear_hunter, crear_librebor
    from radar.fuentes.cliente import ErrorFuente
    from radar.fuentes.ejecucion import ejecutar, preparar

    con = conectar(ruta_bd())
    titulo = "LibreBOR (administradores en el BORME)" if servicio == "librebor" else "Hunter (búsqueda por dominio)"
    try:
        lote_id, _cliente, ficha = _lote_y_ficha(con, lote)
        plan = preparar(con, lote_id, ficha, servicio, todas=todas, forzar=forzar, limite=limite)
    except ErrorRadar as error:
        _fallar(error)
    tipos = plan.por_tipo()
    detalle = (f" (por CIF {tipos.get('nif', 0)} · por razón social {tipos.get('razon_social', 0)})"
               if servicio == "librebor" else "")
    typer.echo(f"Lote {lote} · {titulo}.")
    typer.echo(f"Por consultar: {len(plan.objetivos)} empresas{detalle}")
    sin_datos = f" · sin CIF ni razón social de sociedad: {plan.sin_datos}" if servicio == "librebor" else ""
    typer.echo(f"No se consultan: ya tienen persona {plan.con_persona} · la ficha las descarta {plan.descartadas}"
               f" · ya consultadas {plan.ya_consultadas} · falta radar decisores {plan.sin_decisores}"
               f" · sin perfil ok {plan.sin_perfil_ok} · excluidas {plan.excluidas}{sin_datos}")
    if plan.sin_contenido:
        typer.echo(f"Aviso: {plan.sin_contenido} empresas tienen la web caducada en la caché y no se consultan (lo"
                   f" que se pagara no se podría usar). Antes: radar perfil --lote {lote} --forzar y radar decisores"
                   f" --lote {lote}.")
    if not plan.objetivos:
        typer.echo("Nada que consultar. No se ha gastado ningún crédito.")
        return
    estimacion = plan.estimacion()
    typer.echo(f"Créditos estimados: como mucho {estimacion:g} (uno por empresa; sin resultado no cobra)"
               f" · límite de esta ejecución: {max_creditos:g}")
    if estimacion > max_creditos:
        typer.echo(f"Aviso: con ese límite se consultan como mucho {int(max_creditos)} empresas.")
    try:
        cliente = crear_librebor() if servicio == "librebor" else crear_hunter()
    except ErrorRadar as error:
        _fallar(error)
    try:
        try:
            saldo = cliente.saldo()
        except ErrorFuente as error:
            _fallar(error)
        if servicio == "librebor" and saldo is not None:
            partes = [f"saldo {saldo.balance:g}" if saldo.balance is not None else None,
                      f"{saldo.usadas:g} consultas usadas este periodo" if saldo.usadas is not None else None,
                      f"de {saldo.incluidas:g} incluidas" if saldo.incluidas is not None else None]
            typer.echo("LibreBOR: " + " · ".join(p for p in partes if p) + ".")
        elif saldo is not None:
            typer.echo(f"Saldo en Hunter: {saldo:g} búsquedas.")
        if not si and not typer.confirm("¿Consultar ahora? Gasta créditos reales", default=False):
            typer.echo("Cancelado. No se ha gastado ningún crédito.")
            return
        r = ejecutar(con, lote_id, plan, cliente, Cache(carpeta_datos()), max_creditos=max_creditos, ficha=ficha,
                     avisar=lambda mensaje: typer.echo(f"  {mensaje}"))
    finally:
        cliente.cerrar()
    typer.echo(f"Consultadas: {r.consultadas} · con alguien que decide: {r.con_personas} ({r.personas} personas)"
               f" · sin resultado: {r.sin_resultado} · créditos gastados: {r.creditos:g}.")
    typer.echo(f"Decisores rehechos: {r.elegidas} personas de otras fuentes (CSV, BORME, Hunter) en las empresas"
               f" consultadas · {r.emails_nuevos} emails de persona nuevos.")
    if r.excluidas_al_momento:
        typer.echo(f"{r.excluidas_al_momento} empresas entraron en la lista de exclusión durante la consulta.")
    if r.parada:
        typer.echo(f"Parada: {r.parada}. Quedan {r.sin_hacer} sin consultar.")
    if r.emails_nuevos:
        typer.echo(f"Siguiente: radar verificar --lote {lote} --max-creditos N")
    if r.parada and (r.errores or "sin créditos" in r.parada):
        raise typer.Exit(code=1)


@app.command()
def borme(
    lote: str = typer.Option(None, "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(None, "--max-creditos", min=0,
                                       help="Créditos de LibreBOR como mucho en esta ejecución (obligatorio)."),
    limite: int = typer.Option(None, "--limite", min=1, help="Consultar solo N empresas."),
    todas: bool = typer.Option(False, "--todas",
                               help="También las que tienen persona pero ningún email de persona verificado."),
    forzar: bool = typer.Option(False, "--forzar", help="Repetir consultas ya hechas."),
    probar: bool = typer.Option(False, "--probar", help="Solo probar las credenciales en el sandbox (gratis)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación."),
) -> None:
    """Busca los administradores de cada sociedad en el BORME, vía LibreBOR (gasta créditos)."""
    if probar:
        _probar_librebor()
        return
    if not lote or max_creditos is None:
        _fallar(ErrorRadar("Faltan --lote y --max-creditos (o usa --probar para comprobar las credenciales gratis)."))
    _fuente_de_pago("librebor", lote, max_creditos, limite, todas, forzar, si)


@app.command()
def hunter(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(..., "--max-creditos", min=0,
                                       help="Búsquedas de Hunter como mucho en esta ejecución (obligatorio)."),
    limite: int = typer.Option(None, "--limite", min=1, help="Consultar solo N empresas."),
    todas: bool = typer.Option(False, "--todas",
                               help="También las que tienen persona pero ningún email de persona verificado."),
    forzar: bool = typer.Option(False, "--forzar", help="Repetir consultas ya hechas."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación."),
) -> None:
    """Busca personas que deciden con la búsqueda por dominio de Hunter (gasta créditos; último recurso)."""
    _fuente_de_pago("hunter", lote, max_creditos, limite, todas, forzar, si)


def _lote_y_ficha(con, lote: str):
    from radar.config import carpeta_clientes, cargar_ficha
    from radar.importar import id_de_lote

    lote_id = id_de_lote(con, lote)
    cliente = con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"]
    ficha = cargar_ficha(cliente)
    if ficha is None:
        raise ErrorRadar(f"El cliente {cliente} del lote no tiene ficha: crea {carpeta_clientes()}/"
                         f"{cliente.strip().lower()}.yaml (ver clientes/mafix.yaml).")
    return lote_id, cliente, ficha


def _mostrar_grupos(grupos: dict) -> str:
    return " · ".join(f"{g} {grupos[g]}" for g in ("A", "B", "C", "descartada") if grupos.get(g)) or "ninguna"


@app.command()
def puntuar(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    detalle: bool = typer.Option(False, "--detalle", help="Mostrar el grupo y el motivo de cada empresa."),
) -> None:
    """Asigna grupo A, B, C o descartada según la ficha del cliente."""
    from radar.puntuacion import puntuar as puntuar_lote

    con = conectar(ruta_bd())
    try:
        lote_id, cliente, ficha = _lote_y_ficha(con, lote)
        resultados = puntuar_lote(con, lote_id, ficha, cliente)
    except ErrorRadar as error:
        _fallar(error)
    grupos: dict = {}
    for r in resultados:
        grupos[r.grupo] = grupos.get(r.grupo, 0) + 1
    typer.echo(f"Lote {lote} · ficha {cliente}: {len(resultados)} empresas → {_mostrar_grupos(grupos)}.")
    if detalle:
        for r in resultados:
            typer.echo(f"  {r.empresa.fila['dominio'] or '(sin web)'}: {r.grupo} · {r.motivo}")
    else:
        typer.echo("Motivo de cada empresa: radar puntuar --lote <lote> --detalle")


@app.command()
def exportar(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    repetir: bool = typer.Option(False, "--repetir", help="Incluir en smartlead.csv emails ya exportados antes."),
) -> None:
    """Genera smartlead.csv, completo.csv y descartes.csv (puntúa antes)."""
    from radar.exportar import exportar as exportar_lote

    con = conectar(ruta_bd())
    try:
        lote_id, cliente, ficha = _lote_y_ficha(con, lote)
        r = exportar_lote(con, lote_id, lote, ficha, cliente, repetir=repetir)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Lote {lote} · ficha {cliente}: {r.empresas} empresas → {_mostrar_grupos(r.grupos)}.")
    typer.echo(f"Archivos en {r.carpeta}:")
    grupos = ", ".join(ficha["exportar_grupos"])
    typer.echo(f"  smartlead.csv  {r.filas_smartlead} contactos (grupos {grupos}, solo emails verificados)")
    typer.echo(f"  completo.csv   {r.empresas} empresas")
    typer.echo(f"  descartes.csv  {r.descartadas} empresas")
    if r.ya_exportados:
        typer.echo(f"{r.ya_exportados} contactos ya se habían exportado antes y no se repiten (--repetir para incluirlos).")
    if r.anterior:
        typer.echo(f"El smartlead.csv anterior se ha guardado como {r.anterior}.")


@app.command()
def todo(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(..., "--max-creditos", min=0,
                                       help="Créditos como mucho para la verificación (obligatorio)."),
    verificador: str = typer.Option("reoon", "--verificador", help="reoon, zerobounce, hunter o reacher."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    sin_gtm: bool = typer.Option(False, "--sin-gtm", help="No descargar el contenedor de Google Tag Manager."),
    max_creditos_borme: float = typer.Option(0, "--max-creditos-borme", min=0,
                                             help="Créditos de LibreBOR para buscar administradores (0 = no se busca)."),
    max_creditos_hunter: float = typer.Option(0, "--max-creditos-hunter", min=0,
                                              help="Búsquedas de Hunter para las que sigan sin persona (0 = no)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación antes de gastar créditos."),
) -> None:
    """Ejecuta todas las fases en orden: perfil, señales, decisores, [borme], [hunter], verificar y exportar."""
    pasos = [
        ("perfil", lambda: perfil(lote=lote, limite=limite, forzar=False, sin_gtm=sin_gtm)),
        ("señales", lambda: senales(lote=lote, limite=limite, forzar=False)),
        ("decisores", lambda: decisores(lote=lote, limite=limite, forzar=False, max_candidatos=1)),
        # Otra vez: HIRING_ROLE lee la página de empleo que descarga `decisores`.
        ("señales (con la página de empleo)", lambda: senales(lote=lote, limite=limite, forzar=False)),
    ]
    if max_creditos_borme:
        pasos.append(("borme", lambda: _fuente_de_pago("librebor", lote, max_creditos_borme, limite, False, False, si)))
    if max_creditos_hunter:
        pasos.append(("hunter", lambda: _fuente_de_pago("hunter", lote, max_creditos_hunter, limite, False, False, si)))
    pasos += [
        ("verificar", lambda: verificar(lote=lote, max_creditos=max_creditos, verificador=verificador,
                                        limite=limite, forzar=False, genericos=False, si=si)),
        ("exportar", lambda: exportar(lote=lote, repetir=False)),
    ]
    for i, (nombre, paso) in enumerate(pasos, start=1):
        typer.echo(f"\n== {i}/{len(pasos)} · {nombre} ==")
        paso()
    typer.echo(f"\nTodo hecho. Estado del lote: radar estado --lote {lote}")


@app.command()
def olvidar(
    email: str = typer.Option(..., "--email", help="Email de la persona."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación."),
) -> None:
    """Borra a una persona y deja su email excluido (derecho de supresión)."""
    from radar.descarga.cache import Cache
    from radar.olvidar import olvidar as olvidar_email

    email = email.strip().lower()
    if "@" not in email:
        _fallar(ErrorRadar(f"No parece un email: {email}"))
    if not si and not typer.confirm(
            f"Se borrará a la persona de {email}, sus emails, sus páginas en caché y sus filas exportadas."
            " No se puede deshacer. ¿Seguir?", default=False):
        typer.echo("Cancelado. No se ha borrado nada.")
        return
    con = conectar(ruta_bd())
    r = olvidar_email(con, Cache(carpeta_datos()), email)
    if r.encontrado:
        typer.echo(f"Borrado: {r.personas} persona(s), {r.emails} email(s), {r.observaciones} observaciones"
                   f" de contacto y {r.paginas} página(s) en caché"
                   + (f"; {r.candidatos} dato(s) de otras fuentes (CSV, BORME, Hunter)." if r.candidatos else "."))
    else:
        typer.echo("Ese email no estaba en la base de datos.")
    typer.echo(f"Corregidos {len(r.archivos)} CSV exportados" + (": " + ", ".join(r.archivos) if r.archivos else "."))
    typer.echo("El email ya estaba en la lista de exclusión." if r.ya_excluido
               else "El email queda en la lista de exclusión: no se volverá a contactar.")
    if r.portada_borrada:
        typer.echo("Aviso: la portada de su empresa también se borró de la caché; repite el perfil de esa empresa"
                   " (radar perfil --forzar) para recalcular sus señales.")
    typer.echo("Recuerda: si el contacto ya se subió a Smartlead u otra herramienta, bórralo también allí.")


def _puerto_libre(puerto: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", puerto))
        except OSError:
            return False
    return True


@app.command()
def panel(
    puerto: int = typer.Option(8765, "--puerto", min=1024, max=65535, help="Puerto en 127.0.0.1."),
    abrir: bool = typer.Option(True, "--abrir/--no-abrir", help="Abrir el navegador al arrancar."),
) -> None:
    """Abre el panel local en 127.0.0.1 (Ctrl+C para cerrarlo)."""
    import secrets
    import threading
    import webbrowser

    import uvicorn

    from radar.panel.app import crear_app

    conectar(ruta_bd()).close()  # crea la base o aplica migraciones antes de servir
    if not _puerto_libre(puerto):
        _fallar(ErrorRadar(f"El puerto {puerto} está ocupado (¿ya hay un panel abierto?). Prueba con --puerto 8766."))
    token = secrets.token_urlsafe(24)
    url = f"http://127.0.0.1:{puerto}/?t={token}"
    typer.echo(f"Panel en {url}")
    typer.echo("Solo se puede abrir desde este equipo y con esta dirección (lleva un token nuevo en cada arranque).")
    typer.echo("Ctrl+C para cerrarlo.")
    temporizador = threading.Timer(1.0, webbrowser.open, (url,))
    temporizador.daemon = True
    if abrir:
        temporizador.start()
    try:
        uvicorn.run(crear_app(token), host="127.0.0.1", port=puerto, log_level="warning")
    finally:
        temporizador.cancel()  # si el servidor no llega a arrancar, no se abre el navegador
