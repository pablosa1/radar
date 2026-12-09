@echo off
rem Abre el panel de Radar con doble clic (README: «Abrir Radar sin comandos»).
rem Para cerrarlo, cierra esta ventana. Tras actualizar Radar, cierrala y vuelve a abrir este archivo.
rem Vigilante: si el panel se cae por un error, se vuelve a abrir solo al cabo de 30 segundos (el modo automatico
rem sigue donde estaba). Si se cierra bien o falta algo de configuracion, no se repite.
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo No encuentro .venv\Scripts\python.exe: Radar no esta instalado en esta carpeta ^(README, Instalacion^).
  pause
  exit /b 1
)
title Radar - panel (no cierres esta ventana mientras lo uses)
:arrancar
".venv\Scripts\python.exe" -m radar panel
set CODIGO=%ERRORLEVEL%
if %CODIGO%==0 goto cerrado
if %CODIGO%==2 goto cerrado
echo.
echo %date% %time% El panel se ha caido ^(codigo %CODIGO%^). Se vuelve a abrir en 30 segundos; cierra esta ventana para no hacerlo.
timeout /t 30 /nobreak >nul
goto arrancar
:cerrado
echo.
echo El panel se ha cerrado. Si ves un error arriba, copialo y pasaselo a quien lleve Radar.
pause
