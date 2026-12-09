@echo off
rem Abre el panel de Radar con doble clic (README: «Abrir Radar sin comandos»).
rem Para cerrarlo, cierra esta ventana. Tras actualizar Radar, cierrala y vuelve a abrir este archivo.
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo No encuentro .venv\Scripts\python.exe: Radar no esta instalado en esta carpeta ^(README, Instalacion^).
  pause
  exit /b 1
)
title Radar - panel (no cierres esta ventana mientras lo uses)
".venv\Scripts\python.exe" -m radar panel
echo.
echo El panel se ha cerrado. Si ves un error arriba, copialo y pasaselo a quien lleve Radar.
pause
