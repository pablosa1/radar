"""Comandos de Radar.

Los comandos que aún no existen están registrados para que `radar --help`
muestre el plan completo; al ejecutarlos avisan de en qué fase llegarán.
"""

import typer

from radar import __version__

app = typer.Typer(
    help="Radar: señales, decisores y emails verificados a partir de un CSV de webs.",
    no_args_is_help=True,
    add_completion=False,
)
exclusiones_app = typer.Typer(help="Lista de exclusión central (dominios y emails).", no_args_is_help=True)
app.add_typer(exclusiones_app, name="exclusiones")


def _pendiente(fase: int) -> None:
    typer.echo(f"Todavía no está implementado (llega en la fase {fase}).", err=True)
    raise typer.Exit(code=1)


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


@app.command()
def iniciar() -> None:
    """Crea datos/radar.db y aplica las migraciones."""
    _pendiente(1)


@app.command()
def importar() -> None:
    """Importa un CSV de empresas en un lote."""
    _pendiente(1)


@app.command()
def estado() -> None:
    """Resume el avance de cada fase de un lote."""
    _pendiente(1)


@exclusiones_app.command("importar")
def exclusiones_importar() -> None:
    """Importa exclusiones desde un CSV (tipo, valor, motivo)."""
    _pendiente(1)


@exclusiones_app.command("anadir")
def exclusiones_anadir() -> None:
    """Añade un dominio o un email a la lista de exclusión."""
    _pendiente(1)


@app.command()
def perfil() -> None:
    """Descarga portada, robots.txt, sitemap y GTM de cada empresa."""
    _pendiente(2)


@app.command()
def senales() -> None:
    """Detecta las señales de cada empresa con lo ya descargado."""
    _pendiente(3)


@app.command()
def decisores() -> None:
    """Busca quién decide y deduce su email."""
    _pendiente(4)


@app.command()
def verificar() -> None:
    """Verifica los emails con el proveedor elegido (gasta créditos)."""
    _pendiente(5)


@app.command()
def puntuar() -> None:
    """Asigna grupo A, B, C o descartada según la ficha del cliente."""
    _pendiente(6)


@app.command()
def exportar() -> None:
    """Genera smartlead.csv, completo.csv y descartes.csv."""
    _pendiente(6)


@app.command()
def todo() -> None:
    """Ejecuta todas las fases en orden."""
    _pendiente(6)


@app.command()
def olvidar() -> None:
    """Borra a una persona y deja su email excluido (derecho de supresión)."""
    _pendiente(6)


@app.command()
def panel() -> None:
    """Abre el panel local en 127.0.0.1."""
    _pendiente(7)
