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
def renderizar(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Pintar solo N webs."),
    forzar: bool = typer.Option(False, "--forzar", help="Volver a pintar las que ya se pintaron."),
) -> None:
    """Abre con un navegador sin ventana las portadas hechas con JavaScript (WEB_JS) y guarda lo que pintan."""
    import asyncio

    from radar.descarga.cache import Cache
    from radar.descarga.cliente import user_agent
    from radar.importar import id_de_lote
    from radar.navegador import chromium, empresas_web_js, renderizar as pintar_lote

    con = conectar(ruta_bd())
    try:
        identificador = user_agent(contacto())
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    cache = Cache(carpeta_datos())
    pendientes = empresas_web_js(con, cache, lote_id, forzar=forzar, limite=limite)
    if pendientes.ya_renderizadas:
        typer.echo(f"{pendientes.ya_renderizadas} ya se pintaron (--forzar para repetirlas).")
    if not pendientes.empresas:
        typer.echo("No hay portadas hechas con JavaScript que pintar (antes, `radar perfil`).")
        return
    typer.echo(f"Se van a pintar {len(pendientes.empresas)} portadas con Chromium, de una en una, gratis."
               f" Identificador: {identificador}")

    async def todo():
        async with chromium(identificador) as pintar:
            return await pintar_lote(con, cache, pendientes.empresas, pintar,
                                     avisar=lambda d, m: typer.echo(f"  {d}: {m}"))

    try:
        r = asyncio.run(todo())
    except ImportError:
        _fallar(ErrorRadar('Falta Playwright. Con el Python de .venv: python -m pip install -e ".[navegador]" y después'
                           " python -m playwright install chromium"))
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Hecho: {r.pintadas} pintadas ({r.con_texto} ya con texto) · {r.fallidas} fallidas"
               f" · {r.prohibidas} prohibidas por robots.txt. Repite `radar senales` y `radar decisores`.")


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


@app.command("buscar-web")
def buscar_web(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    forzar: bool = typer.Option(False, "--forzar", help="Volver a buscar aunque ya se buscara."),
    buscador: str = typer.Option(None, "--buscador", help="Además, buscar con una API de búsqueda: serpapi."),
    max_creditos: float = typer.Option(0, "--max-creditos", min=0, help="Búsquedas de pago como mucho (con --buscador)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación antes de gastar créditos."),
) -> None:
    """Busca la web de las empresas que llegaron sin ella: dominios formados con su nombre (gratis) y, con
    --buscador serpapi, las webs que propone el buscador. Cada web se cruza con los datos de su fila."""
    from radar.buscar_web import (MAX_CANDIDATOS, comprobar_propuestas, ejecutar_busqueda, proponer_por_maps_y_telefono,
                                  propuestas_por_comprobar, sin_web)
    from radar.descarga.cliente import ClienteDescarga
    from radar.importar import id_de_lote

    if buscador is not None and buscador != "serpapi":
        _fallar(ErrorRadar(f"Buscador desconocido: {buscador}. Por ahora solo serpapi."))
    if buscador and not max_creditos:
        _fallar(ErrorRadar("Con --buscador hace falta --max-creditos N (búsquedas de pago como mucho)."))
    con = conectar(ruta_bd())
    try:
        cliente = ClienteDescarga(contacto())
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)

    def avisar(e, pruebas):
        final = next((p for p in pruebas if p.resultado in ("encontrada", "marca")), None) \
            or next((p for p in pruebas if p.resultado == "por_confirmar"), None)
        if final is None:
            texto = "no encontrada"
        else:
            como = {"encontrada": "asignada", "marca": "web de su marca"}.get(final.resultado, "por confirmar")
            texto = f"{final.url if final.resultado == 'marca' else final.dominio} ({como}: {final.detalle})"
        typer.echo(f"  {e.nombre}: {texto}")

    def informar(r):
        typer.echo(f"Hecho: {r.procesadas} empresas · {r.encontradas} con web asignada · {r.marcas} con la web de su"
                   f" marca · {r.por_confirmar} por confirmar · {r.sin_resultado} sin encontrar."
                   f" {r.dominios_probados} dominios probados, {r.peticiones} peticiones a webs.")
        if r.errores:
            typer.echo(f"Aviso: {r.errores} empresas dieron un error interno de Radar. Revísalo.")

    previas = proponer_por_maps_y_telefono(con, lote_id)
    if previas["asignadas"] or previas["propuestas"]:
        typer.echo(f"Lote {lote}: {previas['asignadas']} webs asignadas desde su ficha de Google Maps y"
                   f" {previas['propuestas']} propuestas (de Maps o del mismo teléfono) para comprobar.")
    empresas = sin_web(con, lote_id, forzar=forzar)[:limite] if limite else sin_web(con, lote_id, forzar=forzar)
    if empresas:
        n = len(empresas)
        typer.echo(f"Lote {lote}: se busca la web de {n} empresas sin web, probando como mucho {MAX_CANDIDATOS}"
                   f" dominios formados con su nombre (hasta {MAX_CANDIDATOS * 3 * n} peticiones, gratis)."
                   f" Identificador: {cliente.user_agent}")
        informar(ejecutar_busqueda(con, lote_id, empresas, cliente, avisar=avisar))
    else:
        typer.echo(f"Lote {lote}: no hay empresas sin web por buscar con su nombre (con nombre y no excluidas).")

    if buscador:
        _buscar_web_con_buscador(con, lote, lote_id, limite, forzar, max_creditos, si, avisar, informar)

    if propuestas_por_comprobar(con, lote_id, limite):
        typer.echo("Se comprueban solas las webs por confirmar (portada, contacto y aviso legal, gratis):")
        c = comprobar_propuestas(con, lote_id, ClienteDescarga(contacto()),
                                 avisar=lambda e, dominio, texto: typer.echo(f"  {e.nombre}: {dominio} {texto}"),
                                 limite=limite)
        typer.echo(f"Comprobadas {c['empresas']} empresas: {c['asignada']} webs asignadas, {c['marca']} webs de su"
                   f" marca, {c['no coincide']} descartadas (no sale nada de su fila) y {c['por confirmar']} siguen"
                   f" por confirmar. {c.get('peticiones', 0)} peticiones.")

    quedan = len(sin_web(con, lote_id, forzar=True))
    if quedan:
        typer.echo(f"Siguen sin web {quedan} empresas: confírmalas o pégalas a mano en radar panel → el lote → Buscar"
                   " webs. La extensión de Instagram busca su Instagram por el nombre (página Extensión del panel).")
    typer.echo(f"Las webs asignadas quedan pendientes de perfil: radar perfil --lote {lote}")


@app.command("buscar-emails")
def buscar_emails(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(..., "--max-creditos", min=0, help="Búsquedas de pago como mucho."),
    limite: int = typer.Option(None, "--limite", min=1, help="Buscar solo N empresas."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación antes de gastar créditos."),
) -> None:
    """Busca con SerpApi el email de las empresas que no tienen ninguno (de pago: 1 búsqueda por empresa).

    Por su dominio ("@dominio"), por su teléfono o por su nombre y municipio; de los resultados se guardan los
    emails de su dominio o con su nombre, como genérico (docs/03)."""
    from radar.buscar_emails import con_dominio_y_emails, ejecutar, genericos_sin_dominio, por_buscar
    from radar.config import carpeta_datos
    from radar.decisores import genericos_sin_web, reprocesar
    from radar.descarga.cache import Cache
    from radar.fuentes import crear_serpapi
    from radar.fuentes.cliente import ErrorFuente
    from radar.importar import id_de_lote

    con = conectar(ruta_bd())
    try:
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    empresas = por_buscar(con, lote_id)[:limite]
    typer.echo(f"Lote {lote}: {len(empresas)} empresas sin email y sin buscar en el buscador.")
    if not empresas:
        typer.echo("Nada que buscar. No se ha gastado ningún crédito.")
        return
    typer.echo(f"Créditos estimados: {len(empresas)} (una búsqueda por empresa) · límite: {max_creditos:g}")
    try:
        api = crear_serpapi()
    except ErrorRadar as error:
        _fallar(error)
    try:
        try:
            saldo = api.saldo()
        except ErrorFuente as error:
            _fallar(error)
        if saldo is not None:
            typer.echo(f"Saldo en SerpApi: {saldo:g} búsquedas.")
        if not si and not typer.confirm("¿Buscar ahora? Gasta créditos reales", default=False):
            typer.echo("Cancelado. No se ha gastado ningún crédito.")
            return
        r = ejecutar(con, lote_id, empresas, api, max_creditos=max_creditos,
                     avisar=lambda e, emails: emails and typer.echo(f"  {e.nombre}: {', '.join(emails)}"))
    finally:
        api.cerrar()
    metodos = " · ".join(f"{m} {n}" for m, n in sorted(r.por_metodo.items()))
    typer.echo(f"Búsquedas: {r.consultas} ({metodos}) · créditos gastados: {r.creditos:g} · empresas con algún"
               f" email suyo: {r.con_email} · webs propuestas: {r.webs_propuestas}.")
    con_web, _sin_leer = con_dominio_y_emails(con, lote_id)  # estas, en genericos_sin_web
    if con_web:
        reprocesar(con, lote_id, con_web, Cache(carpeta_datos()))
    nuevos = genericos_sin_web(con, lote_id) + genericos_sin_dominio(con, lote_id)
    typer.echo(f"Emails guardados: {len(con_web)} empresas con web vuelven a pasar por decisores (sin descargar"
               f" nada) y {nuevos} sin web legible ganan genérico. Verifícalos antes de exportar: radar verificar.")
    if r.webs_propuestas:
        typer.echo("Las webs propuestas se comprueban solas con: radar buscar-web --lote " + lote)
    if r.parada:
        typer.echo(f"Parada: {r.parada}. Quedan {r.sin_hacer} sin buscar.")
        if r.errores or "sin créditos" in r.parada:
            raise typer.Exit(code=1)


@app.command("buscar-instagram")
def buscar_instagram(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(..., "--max-creditos", min=0, help="Búsquedas de pago como mucho."),
    limite: int = typer.Option(None, "--limite", min=1, help="Buscar solo N empresas."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación antes de gastar créditos."),
) -> None:
    """Busca con SerpApi el Instagram de las empresas que no lo tienen (de pago: 1 búsqueda por empresa).

    Las cuentas que encajan con el nombre quedan propuestas: la extensión las lee y se confirman solas (teléfono o
    web) o a mano en el panel."""
    from radar.fuentes import crear_serpapi
    from radar.fuentes.cliente import ErrorFuente
    from radar.importar import id_de_lote
    from radar.instagram_busqueda import buscar_con_buscador, por_buscar_con_buscador

    con = conectar(ruta_bd())
    try:
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    empresas = por_buscar_con_buscador(con, lote_id)[:limite]
    typer.echo(f"Lote {lote}: {len(empresas)} empresas sin Instagram conocido y sin buscar.")
    if not empresas:
        typer.echo("Nada que buscar. No se ha gastado ningún crédito.")
        return
    typer.echo(f"Créditos estimados: {len(empresas)} (una búsqueda por empresa) · límite: {max_creditos:g}")
    try:
        api = crear_serpapi()
    except ErrorRadar as error:
        _fallar(error)
    try:
        try:
            saldo = api.saldo()
        except ErrorFuente as error:
            _fallar(error)
        if saldo is not None:
            typer.echo(f"Saldo en SerpApi: {saldo:g} búsquedas.")
        if not si and not typer.confirm("¿Buscar ahora? Gasta créditos reales", default=False):
            typer.echo("Cancelado. No se ha gastado ningún crédito.")
            return
        r = buscar_con_buscador(con, lote_id, empresas, api, max_creditos=max_creditos,
                                avisar=lambda nombre, texto: typer.echo(f"  {nombre}: {texto}"))
    finally:
        api.cerrar()
    typer.echo(f"Búsquedas: {r['consultas']} · créditos gastados: {r['creditos']:g} · con cuenta propuesta:"
               f" {r['con_propuesta']}. La extensión de Instagram las leerá en su próxima vuelta.")
    if r["parada"]:
        typer.echo(f"Parada: {r['parada']}. Quedan {r['sin_hacer']} sin buscar.")
        if r["errores"] or "sin créditos" in r["parada"]:
            raise typer.Exit(code=1)


def _buscar_web_con_buscador(con, lote, lote_id, limite, forzar, max_creditos, si, avisar, informar) -> None:
    from radar.buscar_web import ejecutar_buscador, sin_web
    from radar.descarga.cliente import ClienteDescarga
    from radar.fuentes import crear_serpapi
    from radar.fuentes.cliente import ErrorFuente

    empresas = sin_web(con, lote_id, forzar=forzar, metodo="buscador")
    if limite:
        empresas = empresas[:limite]
    typer.echo(f"\nBuscador (SerpApi): {len(empresas)} empresas siguen sin web y no se han buscado con el buscador.")
    if not empresas:
        typer.echo("Nada que buscar. No se ha gastado ningún crédito.")
        return
    typer.echo(f"Créditos estimados: {len(empresas)} (una búsqueda por empresa: nombre y municipio)"
               f" · límite de esta ejecución: {max_creditos:g}")
    if len(empresas) > max_creditos:
        typer.echo(f"Aviso: con ese límite se buscan como mucho {int(max_creditos)} empresas.")
    try:
        api = crear_serpapi()
    except ErrorRadar as error:
        _fallar(error)
    try:
        try:
            saldo = api.saldo()
        except ErrorFuente as error:
            _fallar(error)
        if saldo is not None:
            typer.echo(f"Saldo en SerpApi: {saldo:g} búsquedas.")
        if not si and not typer.confirm("¿Buscar ahora? Gasta créditos reales", default=False):
            typer.echo("Cancelado. No se ha gastado ningún crédito.")
            return
        r = ejecutar_buscador(con, lote_id, empresas, api, ClienteDescarga(contacto()), max_creditos=max_creditos,
                              avisar=avisar)
    finally:
        api.cerrar()
    typer.echo(f"Búsquedas: {r.consultas} · créditos gastados: {r.creditos:g}.")
    informar(r)
    if r.parada:
        typer.echo(f"Parada: {r.parada}. Quedan {r.sin_hacer} sin buscar.")
        if r.errores or "sin créditos" in r.parada:
            raise typer.Exit(code=1)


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
        typer.echo("Aviso: el cliente del lote no tiene ficha en clientes/; el sector objetivo y HIRING_ROLE"
                   " quedan como desconocidos.")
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
    if r.genericos_csv:
        typer.echo(f"Genéricos de la columna Email del CSV en empresas cuya web no se puede leer: {r.genericos_csv}.")
    if not r.ficha:
        typer.echo("Aviso: el cliente del lote no tiene ficha en clientes/; se usan los cargos por defecto.")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} errores internos de Radar. Revísalos arriba.")
    typer.echo(f"Siguiente: radar verificar --lote {lote} --max-creditos N. Detalle: radar informe <web>")
    typer.echo(f"Para las empresas sin persona: radar borme --lote {lote} --max-creditos N y, como último recurso,"
               f" radar hunter --lote {lote} --max-creditos N (gastan créditos).")


@app.command()
def direcciones(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
) -> None:
    """Saca la dirección física de cada empresa de las páginas ya descargadas (no descarga nada)."""
    from radar.descarga.cache import Cache
    from radar.direcciones import ejecutar_direcciones
    from radar.importar import id_de_lote

    con = conectar(ruta_bd())
    try:
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Lote {lote}: se buscan direcciones en las páginas ya descargadas (portada, contacto, aviso legal);"
               " ninguna petición nueva.")

    def avisar(dominio, mensaje):
        typer.echo(f"  {dominio}: {mensaje}")

    r = ejecutar_direcciones(con, lote_id, Cache(carpeta_datos()), limite=limite, avisar=avisar)
    typer.echo(f"Hecho: {r.procesadas} empresas · {r.con_direccion} con dirección ({r.con_calle} con calle,"
               f" {r.exactas} con coordenadas de su web) · {r.sin_web} sin web analizable.")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} errores internos de Radar. Revísalos arriba.")
    typer.echo("Para tener más páginas donde buscar (contacto, aviso legal): radar decisores antes que esto.")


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
    from radar.config import cargar_ficha

    try:
        lote_id = id_de_lote(con, lote)
        v = crear_verificador(verificador)
    except ErrorRadar as error:
        _fallar(error)
    try:  # solo para el plan B: una ficha con un error no debe impedir verificar
        ficha = cargar_ficha(con.execute("SELECT cliente FROM lotes WHERE id = ?", (lote_id,)).fetchone()["cliente"])
    except ErrorRadar as error:
        ficha = None
        typer.echo(f"Aviso: no se puede leer la ficha del cliente ({error}); se verifica sin el plan B.")
    try:
        plan = preparar(con, lote_id, genericos=genericos, forzar=forzar, limite=limite,
                        alternativa=bool(ficha and ficha.get("alternativa_generico")))
        typer.echo(f"Lote {lote} · verificador {v.nombre}.")
        typer.echo(f"Por comprobar: {len(plan.pendientes)} emails · ya comprobados (caché): {plan.en_cache}"
                   f" · excluidos: {plan.excluidos} · genéricos sin verificar: {plan.genericos_omitidos}"
                   f" · candidatos de personas ya verificadas: {plan.persona_ya_verificada}")
        if plan.sin_correo:
            typer.echo(f"Sin verificar porque su dominio no recibe correo (sin MX): {plan.sin_correo} emails.")
        if plan.alternativas:
            typer.echo(f"Plan B: {plan.alternativas} genéricos de empresas con persona, al final y solo si su persona"
                       " se queda sin email verificado.")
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
        typer.echo(f"No hizo falta comprobar {r.saltados} candidatos: su persona ya salió verificada"
                   " (o su empresa ya tiene email de persona, en los genéricos del plan B).")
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


def _fecha(texto: str, opcion: str):
    from datetime import date

    try:
        return date.fromisoformat(texto.strip())
    except ValueError:
        _fallar(ErrorRadar(f"{opcion} tiene que ser una fecha AAAA-MM-DD (p. ej. 2020-01-01): {texto}"))


@app.command("indexar-borme")
def indexar_borme(
    provincias: str = typer.Option(None, "--provincias", help="Provincias separadas por comas: Murcia,Alicante."),
    lote: str = typer.Option(None, "--lote", help="O las provincias de las empresas de este lote."),
    desde: str = typer.Option("2009-01-01", "--desde", help="Primer día (AAAA-MM-DD). Los datos abiertos empiezan"
                                                            " en 2009."),
    hasta: str = typer.Option(None, "--hasta", help="Último día (AAAA-MM-DD). Por defecto, hoy."),
    por_segundo: float = typer.Option(1.0, "--por-segundo", min=0.1, max=4.0,
                                      help="Peticiones por segundo al BOE (1 por defecto, 4 como mucho)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación."),
) -> None:
    """Llena el índice propio del BORME (gratis, datos abiertos del BOE): qué sociedades salen cada día."""
    import asyncio
    from datetime import date

    from radar.descarga.cliente import ClienteDescarga
    from radar.fuentes.boe import MAX_BYTES, PRIMER_DIA, cobertura, indexar, planear_indice
    from radar.zonas import mismas_provincias

    con = conectar(ruta_bd())
    try:
        if provincias:
            elegidas = sorted(mismas_provincias([p for p in provincias.split(",") if p.strip()]))
        elif lote:
            from radar.importar import id_de_lote
            from radar.puntuacion import cargar_empresas, provincia_empresa

            lote_id = id_de_lote(con, lote)
            elegidas = sorted({p for e in cargar_empresas(con, lote_id) if (p := provincia_empresa(e))})
        else:
            raise ErrorRadar("Di qué provincias indexar: --provincias Murcia,Alicante (o --lote para las del lote).")
        cliente = ClienteDescarga(contacto(), max_bytes=MAX_BYTES, intervalo_minimo=1 / por_segundo)
    except ValueError as error:
        _fallar(ErrorRadar(f"{error}. Escríbela como en la ficha: Murcia, Alicante, Valencia..."))
    except ErrorRadar as error:
        _fallar(error)
    if not elegidas:
        _fallar(ErrorRadar("Las empresas del lote no tienen provincia conocida: usa --provincias."))
    hoy = date.today()
    inicio = max(_fecha(desde, "--desde"), PRIMER_DIA)
    fin = min(_fecha(hasta, "--hasta") if hasta else hoy, hoy)
    if inicio > fin:
        _fallar(ErrorRadar(f"--desde ({inicio}) es posterior a --hasta ({fin})."))
    plan = planear_indice(con, elegidas, inicio, fin)
    typer.echo(f"Índice propio del BORME · {', '.join(elegidas)} · del {inicio} al {fin}.")
    for p in elegidas:
        c = cobertura(con, p)
        typer.echo(f"  {p}: " + (f"{c[2]} días revisados, del {c[0]} al {c[1]}" if c else "sin indexar"))
    if not plan.pendientes:
        typer.echo("Nada que indexar: esos días ya están revisados.")
        return
    peticiones = plan.peticiones()
    horas = peticiones / por_segundo / 3600
    minutos = round(peticiones / por_segundo / 60)
    duracion = (f"unas {horas:.1f} horas" if horas >= 1 else f"unos {minutos} minutos" if minutos > 1
                else "un minuto o menos")
    typer.echo(f"Días laborables por revisar: {len(plan.pendientes)} (del más reciente al más antiguo)."
               f" Peticiones al BOE: hasta {peticiones} a {por_segundo:g} por segundo, {duracion}. Gratis.")
    typer.echo("Solo se guarda qué sociedades salen (hoja registral, razón social, anuncios con cargos), ningún"
               " nombre de persona. Se puede cortar con Ctrl+C y seguir otro día.")
    typer.echo(f"Identificador: {cliente.user_agent}")
    if not si and not typer.confirm("¿Empezar?", default=True):
        typer.echo("Cancelado.")
        return
    async def correr():
        async with cliente:
            return await indexar(con, plan, cliente, hoy=hoy, avisar=lambda m: typer.echo(f"  {m}"))

    try:
        r = asyncio.run(correr())
    except KeyboardInterrupt:
        typer.echo("\nCortado. Lo indexado queda guardado: vuelve a lanzar el mismo comando para seguir.")
        raise typer.Exit(code=130)
    typer.echo(f"Hecho: {r.dias} días ({r.sin_boletin} sin boletín) · {r.documentos} documentos · {r.anuncios}"
               f" anuncios · {cliente.peticiones} peticiones.")
    if r.bloqueados:
        typer.echo(f"{r.bloqueados} documentos no se leen porque robots.txt del BOE no lo permite.")
    if r.errores:
        typer.echo(f"Aviso: {r.errores} días con error; se reintentan en la siguiente ejecución.")
    if r.parada:
        typer.echo(f"Parada: {r.parada}. Quedan {r.sin_hacer} días.")
        raise typer.Exit(code=1)
    typer.echo("Siguiente: radar borme --lote <lote>")


def _poner_al_dia_borme(con, lote_id: int) -> None:
    """Antes de buscar, los días nuevos del índice de las provincias del lote ya indexadas (docs/06, ampliación 4)."""
    import asyncio
    from datetime import date

    from radar.descarga.cliente import ClienteDescarga
    from radar.fuentes.boe import MAX_BYTES, indexar, plan_al_dia
    from radar.puntuacion import cargar_empresas, provincia_empresa

    provincias = sorted({p for e in cargar_empresas(con, lote_id) if (p := provincia_empresa(e))})
    hoy = date.today()
    plan = plan_al_dia(con, provincias, hoy)
    if plan is None or not plan.pendientes:
        return
    cliente = ClienteDescarga(contacto(), max_bytes=MAX_BYTES)
    typer.echo(f"Poniendo al día el índice del BORME ({', '.join(plan.provincias)}): {len(plan.pendientes)} días"
               f" desde el {plan.desde}, hasta {plan.peticiones()} peticiones al BOE, gratis."
               " (--sin-actualizar para saltarlo)")

    async def correr():
        async with cliente:
            return await indexar(con, plan, cliente, hoy=hoy)

    try:
        r = asyncio.run(correr())
    except KeyboardInterrupt:
        typer.echo("Cortado. Lo indexado queda guardado.")
        raise typer.Exit(code=130)
    typer.echo(f"Índice al día: {r.dias} días · {r.anuncios} anuncios nuevos."
               + (f" Parada: {r.parada}; se busca con lo que hay." if r.parada else ""))


def _borme_propio(lote: str, limite: int | None, todas: bool, forzar: bool, actualizar: bool = True) -> None:
    """`radar borme` con el índice propio (gratis)."""
    from radar.descarga.cache import Cache
    from radar.descarga.cliente import ClienteDescarga
    from radar.fuentes.boe import MAX_BYTES
    from radar.fuentes.ejecucion import ejecutar_boe, preparar

    con = conectar(ruta_bd())
    try:
        lote_id, _cliente, ficha = _lote_y_ficha(con, lote)
        if actualizar:
            _poner_al_dia_borme(con, lote_id)
        plan = preparar(con, lote_id, ficha, "boe", todas=todas, forzar=forzar, limite=limite)
        cliente = ClienteDescarga(contacto(), max_bytes=MAX_BYTES)
    except ErrorRadar as error:
        _fallar(error)
    typer.echo(f"Lote {lote} · BORME (índice propio, gratis).")
    typer.echo(f"Por consultar: {len(plan.objetivos)} empresas (por razón social)")
    typer.echo(f"No se consultan: ya tienen persona {plan.con_persona} · la ficha las descarta {plan.descartadas}"
               f" · ya consultadas {plan.ya_consultadas} · falta radar decisores {plan.sin_decisores}"
               f" · sin perfil ok {plan.sin_perfil_ok} · excluidas {plan.excluidas}"
               f" · sin razón social de sociedad {plan.sin_datos}")
    if plan.sin_indice:
        faltan = ", ".join(sorted(plan.provincias_sin_indice))
        como = ("se buscan igual, por si su domicilio social está en una indexada" if plan.objetivos
                else "no hay nada indexado")
        typer.echo(f"Aviso: {plan.sin_indice} empresas son de provincias sin indexar ({faltan}): {como}. Para"
                   f" buscarlas bien: radar indexar-borme --lote {lote}")
    if plan.sin_contenido:
        typer.echo(f"Aviso: {plan.sin_contenido} empresas tienen la web caducada en la caché y no se consultan. Antes:"
                   f" radar perfil --lote {lote} --forzar y radar decisores --lote {lote}.")
    if not plan.objetivos:
        typer.echo("Nada que consultar.")
        return
    r = ejecutar_boe(con, lote_id, plan, cliente, Cache(carpeta_datos()), avisar=lambda m: typer.echo(f"  {m}"))
    typer.echo(f"Consultadas: {r.consultadas} · con alguien que decide: {r.con_personas} ({r.personas} personas)"
               f" · sin resultado: {r.sin_resultado} · {cliente.peticiones} peticiones al BOE.")
    typer.echo(f"Decisores rehechos: {r.elegidas} personas de otras fuentes (CSV, BORME, Hunter) en las empresas"
               f" consultadas · {r.emails_nuevos} emails de persona nuevos.")
    if r.excluidas_al_momento:
        typer.echo(f"{r.excluidas_al_momento} empresas entraron en la lista de exclusión durante la consulta.")
    if r.parada:
        typer.echo(f"Parada: {r.parada}. Quedan {r.sin_hacer} sin consultar.")
    if r.emails_nuevos:
        typer.echo(f"Siguiente: radar verificar --lote {lote} --max-creditos N")
    if r.parada:
        raise typer.Exit(code=1)


@app.command()
def borme(
    lote: str = typer.Option(None, "--lote", help="Nombre del lote."),
    librebor: bool = typer.Option(False, "--librebor", help="Usar LibreBOR (de pago) en vez del índice propio."),
    max_creditos: float = typer.Option(None, "--max-creditos", min=0,
                                       help="Con --librebor: créditos como mucho en esta ejecución (obligatorio)."),
    limite: int = typer.Option(None, "--limite", min=1, help="Consultar solo N empresas."),
    todas: bool = typer.Option(False, "--todas",
                               help="También las que tienen persona pero ningún email de persona verificado."),
    forzar: bool = typer.Option(False, "--forzar", help="Repetir consultas ya hechas."),
    probar: bool = typer.Option(False, "--probar", help="Solo probar las credenciales de LibreBOR en su sandbox"
                                                        " (gratis)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación (LibreBOR)."),
    sin_actualizar: bool = typer.Option(False, "--sin-actualizar",
                                        help="No poner antes al día el índice propio con los días nuevos."),
) -> None:
    """Busca los administradores de cada sociedad en el BORME: con el índice propio (gratis; antes radar
    indexar-borme) o, con --librebor, vía LibreBOR (gasta créditos)."""
    if probar:
        _probar_librebor()
        return
    if not lote:
        _fallar(ErrorRadar("Falta --lote (o usa --probar para comprobar las credenciales de LibreBOR gratis)."))
    if librebor:
        if max_creditos is None:
            _fallar(ErrorRadar("Con --librebor hace falta --max-creditos."))
        _fuente_de_pago("librebor", lote, max_creditos, limite, todas, forzar, si)
        return
    if max_creditos is not None:
        _fallar(ErrorRadar("--max-creditos es para LibreBOR: añade --librebor. Sin él, radar borme usa el índice"
                           " propio, que es gratis."))
    _borme_propio(lote, limite, todas, forzar, actualizar=not sin_actualizar)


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
    if r.filas_alternativa is not None:
        typer.echo(f"  smartlead_generico.csv  {r.filas_alternativa} empresas (plan B: genérico verificado, a la"
                   " atención de quien decide; campaña aparte)")
    typer.echo(f"  completo.csv   {r.empresas} empresas")
    typer.echo(f"  descartes.csv  {r.descartadas} empresas")
    if r.sin_plantilla:
        typer.echo(f"Aviso: {r.sin_plantilla} filas sin plantilla (ninguna de la ficha encaja): columna `plantilla` vacía.")
    if r.ya_exportados:
        typer.echo(f"{r.ya_exportados} contactos ya se habían exportado antes y no se repiten (--repetir para incluirlos).")
    if r.anterior:
        typer.echo(f"El smartlead.csv anterior se ha guardado como {r.anterior}.")


@app.command()
def redes(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(20, "--limite", min=1, help="Empresas por revisar que se listan."),
) -> None:
    """Cola del estudio de redes: qué empresas revisar a mano y dónde está su perfil (se rellena en el panel)."""
    from radar.estudio_redes import cola

    con = conectar(ruta_bd())
    try:
        lote_id, cliente, ficha = _lote_y_ficha(con, lote)
        elementos = cola(con, lote_id, ficha)
    except ErrorRadar as error:
        _fallar(error)
    cuenta = {estado: sum(x.estado == estado for x in elementos) for estado in ("pendiente", "caducada", "revisada")}
    typer.echo(f"Lote {lote} · ficha {cliente}: {len(elementos)} empresas pueden salir en una campaña →"
               f" {cuenta['pendiente']} por revisar, {cuenta['caducada']} con la revisión caducada y"
               f" {cuenta['revisada']} revisadas.")
    por_revisar = [x for x in elementos if x.estado != "revisada"]
    for i, x in enumerate(por_revisar[:limite], start=1):
        caducada = f" · revisada el {x.revisada_en.isoformat()} (caducada)" if x.estado == "caducada" else ""
        typer.echo(f"\n{i}. {x.nombre or x.dominio} · {x.dominio}{' · ' + x.municipio if x.municipio else ''}"
                   f" · grupo {x.grupo} ({x.puntos} puntos){caducada}")
        if x.instagram_no_existe:
            typer.echo("   El Instagram que enlaza su web no existe (lo vio la extensión): la extensión lo busca por su nombre; si no lo encuentra, búscalo a mano.")
        for enlace in x.enlaces:
            origen = {"web": "enlazado en su web", "revisión": "anotado antes", "búsqueda": "buscar"}[enlace.origen]
            typer.echo(f"   {enlace.nombre} ({origen}): {enlace.url}")
    if len(por_revisar) > limite:
        typer.echo(f"\n… y {len(por_revisar) - limite} más (--limite para ver más).")
    if por_revisar:
        typer.echo("\nRadar no visita las redes ni busca en Google: abre cada enlace en tu navegador y anota lo que ves"
                   " en el panel (radar panel → el lote → Estudio de redes). Después, radar puntuar y radar exportar.")


@app.command()
def todo(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    max_creditos: float = typer.Option(..., "--max-creditos", min=0,
                                       help="Créditos como mucho para la verificación (obligatorio)."),
    verificador: str = typer.Option("reoon", "--verificador", help="reoon, zerobounce, hunter o reacher."),
    limite: int = typer.Option(None, "--limite", min=1, help="Procesar solo N empresas."),
    sin_gtm: bool = typer.Option(False, "--sin-gtm", help="No descargar el contenedor de Google Tag Manager."),
    borme_propio: bool = typer.Option(False, "--borme", help="Buscar administradores en el índice propio del"
                                                             " BORME (gratis; antes radar indexar-borme)."),
    max_creditos_borme: float = typer.Option(0, "--max-creditos-borme", min=0,
                                             help="Créditos de LibreBOR para buscar administradores (0 = no se busca)."),
    max_creditos_hunter: float = typer.Option(0, "--max-creditos-hunter", min=0,
                                              help="Búsquedas de Hunter para las que sigan sin persona (0 = no)."),
    max_creditos_buscador: float = typer.Option(0, "--max-creditos-buscador", min=0,
                                                help="Búsquedas de SerpApi para encontrar webs (0 = no se busca)."),
    si: bool = typer.Option(False, "--si", help="No pedir confirmación antes de gastar créditos."),
) -> None:
    """Ejecuta todas las fases en orden: buscar web, perfil, señales, decisores, direcciones, [borme], [hunter],
    verificar y exportar."""
    if borme_propio and max_creditos_borme:
        _fallar(ErrorRadar("Elige una forma de buscar en el BORME: --borme (índice propio) o --max-creditos-borme"
                           " (LibreBOR)."))
    pasos = [
        ("buscar web", lambda: buscar_web(lote=lote, limite=limite, forzar=False,
                                          buscador="serpapi" if max_creditos_buscador else None,
                                          max_creditos=max_creditos_buscador, si=si)),
        ("perfil", lambda: perfil(lote=lote, limite=limite, forzar=False, sin_gtm=sin_gtm)),
        ("señales", lambda: senales(lote=lote, limite=limite, forzar=False)),
        ("decisores", lambda: decisores(lote=lote, limite=limite, forzar=False, max_candidatos=1)),
        # Otra vez: HIRING_ROLE lee la página de empleo que descarga `decisores`.
        ("señales (con la página de empleo)", lambda: senales(lote=lote, limite=limite, forzar=False)),
        ("direcciones", lambda: direcciones(lote=lote, limite=limite)),
    ]
    if borme_propio:
        pasos.append(("borme (índice propio)", lambda: _borme_propio(lote, limite, False, False)))
    if max_creditos_borme:
        pasos.append(("borme (LibreBOR)", lambda: _fuente_de_pago("librebor", lote, max_creditos_borme, limite, False, False, si)))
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


ARCHIVO_PANEL = "panel_abierto.txt"  # dirección del panel abierto (con su token), solo en datos/ de este equipo


def _es_radar(puerto: int) -> bool:
    """El puerto lo tiene un panel de Radar (y no otro programa): sin token contesta con su aviso de acceso."""
    import urllib.error
    import urllib.request

    try:
        urllib.request.urlopen(f"http://127.0.0.1:{puerto}/", timeout=3)
    except urllib.error.HTTPError as error:
        return error.code == 403 and "radar" in error.read(2000).decode("utf-8", "replace").lower()
    except OSError:
        return False
    return False


def _puerto_libre(puerto: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", puerto))
        except OSError:
            return False
    return True


@app.command(name="anuncios-meta")
def anuncios_meta(
    lote: str = typer.Option(..., "--lote", help="Nombre del lote."),
    limite: int = typer.Option(None, "--limite", min=1, help="Solo N empresas."),
    si: bool = typer.Option(False, "--si", help="Confirma la ejecución real (sin él no se visita nada)."),
) -> None:
    """Lee la Biblioteca de anuncios de Meta de las empresas del lote (activos e inactivos; docs/05)."""
    import asyncio

    from radar.anuncios_meta import Bloqueo, PideCuenta, pendientes, recoger_lote
    from radar.descarga.cliente import user_agent
    from radar.importar import id_de_lote

    con = conectar(ruta_bd())
    try:
        lote_id = id_de_lote(con, lote)
    except ErrorRadar as error:
        _fallar(error)
    identificador = user_agent(contacto())
    n = len(pendientes(con, lote_id))
    previsto = min(n, limite) if limite else n
    tiempo = previsto * 10 / 60
    typer.echo(f"Lote {lote}: {previsto} empresas sin buscar todavía, una cada 10 s (unos {tiempo:.0f} min sin contar los"
               f" anuncios con Transparencia de la UE). Identificador: {identificador}")
    if not si:
        typer.echo("No se ha visitado nada. Repite el comando con --si para ejecutarlo.")
        return

    def avisar(mensaje: str) -> None:
        typer.echo(f"  {mensaje}")

    try:
        cuenta = asyncio.run(recoger_lote(con, lote_id, identificador, limite=limite, avisar=avisar))
    except PideCuenta as error:
        _fallar(ErrorRadar(f"Facebook pide iniciar sesión o verificar la cuenta ({error}): parado. Lo buscado queda"
                           " guardado; vuelve a probar dentro de unas horas."))
    except Bloqueo as error:
        _fallar(ErrorRadar(f"Facebook no enseña resultados ({error}): parado. Vuelve a probar dentro de unas horas."))
    typer.echo(f"Listo: {cuenta['empresas']} empresas buscadas, {cuenta['anuncios']} anuncios,"
               f" {cuenta['sin_anuncios']} sin anuncios, {cuenta['errores']} con error (se reintentan más tarde).")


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

    abierto = carpeta_datos() / ARCHIVO_PANEL
    if not _puerto_libre(puerto):
        # Ya hay un panel abierto (p. ej., doble clic otra vez en «Abrir Radar.bat»): se abre ese, con su dirección.
        anterior = abierto.read_text(encoding="utf-8").strip() if abierto.exists() else ""
        if anterior.startswith(f"http://127.0.0.1:{puerto}/?t=") and abrir and _es_radar(puerto):
            typer.echo("Radar ya está abierto: abro su panel en el navegador. Esta ventana se puede cerrar.")
            webbrowser.open(anterior)
            return
        _fallar(ErrorRadar(f"El puerto {puerto} está ocupado (¿ya hay un panel abierto?). Prueba con --puerto 8766."))
    conectar(ruta_bd()).close()  # crea la base o aplica migraciones antes de servir
    token = secrets.token_urlsafe(24)
    url = f"http://127.0.0.1:{puerto}/?t={token}"
    abierto.parent.mkdir(parents=True, exist_ok=True)
    abierto.write_text(url, encoding="utf-8")  # para abrir este mismo panel con otro doble clic
    typer.echo(f"Panel en {url}")
    typer.echo("Solo se puede abrir desde este equipo y con esta dirección (lleva un token nuevo en cada arranque).")
    typer.echo("Ctrl+C para cerrarlo.")
    temporizador = threading.Timer(1.0, webbrowser.open, (url,))
    temporizador.daemon = True
    if abrir:
        temporizador.start()
    try:
        uvicorn.run(crear_app(token, automatico=True), host="127.0.0.1", port=puerto, log_level="warning")
    finally:
        temporizador.cancel()  # si el servidor no llega a arrancar, no se abre el navegador
        if abierto.exists() and abierto.read_text(encoding="utf-8").strip() == url:
            abierto.unlink()
