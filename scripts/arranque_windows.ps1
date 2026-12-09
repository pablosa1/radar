# Radar arranca solo al iniciar sesión en Windows (modo automático; docs/04, «Este ordenador como servidor»).
#
# Crea en el Programador de tareas de Windows la tarea «Radar», que abre «Abrir Radar.bat» al iniciar sesión este
# usuario. No necesita permisos de administrador. El panel abre el navegador, y con él las extensiones, que siguen
# solas con el modo automático.
#
#   powershell -ExecutionPolicy Bypass -File scripts\arranque_windows.ps1           # instalar
#   powershell -ExecutionPolicy Bypass -File scripts\arranque_windows.ps1 -Quitar   # quitar
#
# Para que trabaje de noche, el equipo no debe suspenderse: Configuración > Sistema > Inicio/apagado y batería >
# «Suspender» en «Nunca» con el cargador conectado.
param([switch]$Quitar)

$nombre = "Radar"
if ($Quitar) {
    Unregister-ScheduledTask -TaskName $nombre -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Quitada la tarea «$nombre»: Radar ya no arranca solo al iniciar sesión."
    exit 0
}

$raiz = Split-Path -Parent $PSScriptRoot
$lanzador = Join-Path $raiz "Abrir Radar.bat"
if (-not (Test-Path $lanzador)) {
    Write-Host "No encuentro $lanzador"
    exit 1
}
$accion = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$lanzador`"" -WorkingDirectory $raiz
$disparador = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger $disparador -Settings $ajustes `
    -Description "Abre el panel de Radar al iniciar sesión (modo automático)." -Force | Out-Null
Write-Host "Lista la tarea «$nombre»: Radar se abrirá solo cada vez que inicies sesión en Windows."
Write-Host "Para quitarla: powershell -ExecutionPolicy Bypass -File scripts\arranque_windows.ps1 -Quitar"
