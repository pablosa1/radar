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
    typer.echo(f"Personas: {r.personas} en {r.con_persona} empresas.")
    typer.echo(f"Emails: {r.emails_publicados} de persona publicados · {r.deducidos} deducidos"
               f" ({r.con_formato} empresas con formato aprendido) · {r.genericos} genéricos.")
    if not r.ficha:
        typer.echo("Aviso: el cliente del lote no tiene ficha en clientes/; se usan los cargos por defecto.")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} errores internos de Radar. Revísalos arriba.")
    typer.echo(f"Siguiente: radar verificar --lote {lote} --max-creditos N. Detalle: radar informe <web>")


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
    si: bool = typer.Option(False, "--si", help="No pedir confirmación antes de gastar créditos."),
) -> None:
    """Ejecuta todas las fases en orden: perfil, señales, decisores, verificar y exportar."""
    pasos = [
        ("perfil", lambda: perfil(lote=lote, limite=limite, forzar=False, sin_gtm=sin_gtm)),
        ("señales", lambda: senales(lote=lote, limite=limite, forzar=False)),
        ("decisores", lambda: decisores(lote=lote, limite=limite, forzar=False, max_candidatos=1)),
        # Otra vez: HIRING_ROLE lee la página de empleo que descarga `decisores`.
        ("señales (con la página de empleo)", lambda: senales(lote=lote, limite=limite, forzar=False)),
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
                   f" de contacto y {r.paginas} página(s) en caché.")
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
