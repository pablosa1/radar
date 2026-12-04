"""Permite ejecutar Radar con `python -m radar`.

En equipos con Control de aplicaciones de Windows (Smart App Control), el
lanzador radar.exe que genera pip puede quedar bloqueado por no estar firmado.
"""

from radar.cli import app

app(prog_name="radar")
