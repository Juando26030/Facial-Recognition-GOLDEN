# Requisitos de Windows para el servidor local. Lo corre install.ps1 (siempre, con permisos de administrador) y también el acceso directo «Golden Local - verificar y reparar».
# No hace falta ninguna «función de Windows Server»: la app lleva su propio Python y su propia base PostgreSQL. Aquí se comprueba y se deja listo lo único que Windows debe tener:
#   1) Windows 10/11 (o Server 2016+) de 64 bits   2) componente «Visual C++ 2015-2022 x64» AL DÍA (lo necesita PostgreSQL; si falta o es más viejo se instala el que viene incluido, sin internet)
#      y prueba de que PostgreSQL arranca (postgres.exe -V / initdb.exe -V; si se cae con 0xC0000005 se repara Visual C++, máximo 2 intentos; funciones en config.ps1)
#   3) servicio de cortafuegos activo y red del equipo en modo que permita entrar desde la red local   4) puerto de la app libre   5) reloj en hora (los certificados dependen de él)
. "$PSScriptRoot\config.ps1"
$ErrorActionPreference = 'Continue'
$notes = @()
function Note([string]$t) { $script:notes += $t; Write-Log $t }
# Desde el acceso directo (ventana propia): si algo falla, se muestra el motivo y se espera Enter en vez de cerrar la ventana de golpe. Desde install.ps1 el error sigue hacia su trap (break).
trap {
    if (-not $env:GOLDEN_SILENT -and $Host.Name -eq 'ConsoleHost') { Write-Host ($notes -join "`n"); Write-Host "ERROR: $($_.Exception.Message)"; Read-Host 'Pulsa Enter para cerrar' | Out-Null }
    break
}

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"" ; exit 0
}

# 1) Sistema operativo
$os = Get-CimInstance Win32_OperatingSystem
if (-not [Environment]::Is64BitOperatingSystem -or [int]($os.BuildNumber) -lt 14393) { throw 'Este equipo no sirve: se necesita Windows 10/11 (o Server 2016 en adelante) de 64 bits.' }
Note "Windows: $($os.Caption) (compilación $($os.BuildNumber))"

# 2) Visual C++ 2015-2022 x64 al día y prueba de PostgreSQL (4-dic-2026: en algunos equipos initdb fallaba con 0xC0000005 porque el Visual C++ del equipo era viejo o estaba dañado)
Set-QuietErrorMode
$vcr = Update-VcRuntime
if ($vcr.Action -eq 'ninguna') { Note "Visual C++ x64: al día ($($vcr.Installed))" } else { Note "Visual C++ x64: $(if ($vcr.Action -eq 'install') { 'instalado/actualizado' } else { 'reparado' }) (código $($vcr.Code))" }
$pgr = Repair-PgRuntime
if ($pgr.Ok) {
    Note 'PostgreSQL: los programas arrancan bien (postgres.exe -V, initdb.exe -V)'
    if ($vcr.RebootPending -or $pgr.RebootPending) { Note 'Visual C++ pide reiniciar el equipo para terminar; hazlo cuando puedas.' }
} elseif ($vcr.RebootPending -or $pgr.RebootPending) {
    # install.ps1 lo lee y deja programado que la instalación siga sola después de reiniciar (RunOnce). Desde el acceso directo solo se avisa.
    $global:GoldenRebootPending = $true
    Note $(if ($env:GOLDEN_SILENT) { 'Reinicia el equipo; la instalación continúa sola al encender (Visual C++ quedó esperando el reinicio).' } else { 'Reinicia el equipo para terminar de reparar Visual C++ y vuelve a abrir «Golden Local - verificar y reparar».' })
} else {
    throw "PostgreSQL no arranca en este equipo ($($pgr.Detail)) ni después de reparar Visual C++ 2 veces. Reinicia el equipo y vuelve a intentar; si se repite, pásale logs\resultado-instalacion.txt al equipo de Golden."
}

# 3) Cortafuegos y tipo de red: una red marcada «Pública» bloquea la entrada; la regla propia de la app (install.ps1) ya limita a la red local, así que se pasa a «Privada» solo las conexiones activas con red local
$svc = Get-Service MpsSvc -ErrorAction SilentlyContinue
if ($svc -and $svc.Status -ne 'Running') { Set-Service MpsSvc -StartupType Automatic; Start-Service MpsSvc; Note 'Servicio de cortafuegos de Windows: encendido' }
foreach ($c in @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq 'Public' -and $_.IPv4Connectivity -ne 'Disconnected' })) {
    try { Set-NetConnectionProfile -InterfaceIndex $c.InterfaceIndex -NetworkCategory Private; Note "Red «$($c.Name)»: pasada a Privada para que los demás equipos puedan entrar" } catch { Note "No se pudo cambiar la red «$($c.Name)»: $_" }
}

# 4) Puerto libre (solo si la app aún no está instalada/corriendo)
$appSvc = Get-Service $SvcApp -ErrorAction SilentlyContinue
if (-not $appSvc -or $appSvc.Status -ne 'Running') {
    $busy = Get-NetTCPConnection -LocalPort $AppPort -State Listen -ErrorAction SilentlyContinue
    if ($busy) { throw "El puerto $AppPort ya lo usa otro programa. Ciérralo y vuelve a intentar." }
}

# 4b) Dos redes a la vez: por defecto Windows desconecta/descarta el Wi-Fi al enchufar un cable («minimizar conexiones simultáneas») y manda el tráfico por el cable aunque no tenga internet. El servidor necesita las dos:
#     el cable al router del evento (los demás equipos) y otra red con internet (sincronización). Se apaga esa política y se ordenan las prioridades (el servicio actualizador lo repite cada minuto).
try {
    $k = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WcmSvc\GroupPolicy'
    if (-not (Test-Path $k)) { New-Item -Path $k -Force | Out-Null }
    if ((Get-ItemProperty $k -ErrorAction SilentlyContinue).fMinimizeConnections -ne 0) { Set-ItemProperty -Path $k -Name fMinimizeConnections -Value 0 -Type DWord; Note 'Windows ya no apaga el Wi-Fi al conectar el cable (puede requerir reiniciar para aplicarse)' }
} catch { Note "No se pudo ajustar «minimizar conexiones»: $_" }
$n = Update-RouteMetrics
if ($n -gt 0) { Note "Prioridad de redes ajustada ($n cambio(s)): el internet sale por la red que lo tiene y la red local sigue igual" }

# 5) Reloj
try { Start-Service W32Time -ErrorAction SilentlyContinue; & w32tm /resync /nowait 2>$null | Out-Null } catch {}

Note 'Requisitos listos.'
if ($Host.Name -eq 'ConsoleHost' -and $MyInvocation.InvocationName -ne '.' -and -not $env:GOLDEN_SILENT) { Write-Host ($notes -join "`n"); Read-Host 'Pulsa Enter para cerrar' | Out-Null }
