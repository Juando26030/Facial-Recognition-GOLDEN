# Rutas y utilidades comunes del servidor local de Windows (Fase 6). Lo cargan los demás scripts con:  . "$PSScriptRoot\config.ps1"
# Diseño: TODO vive en C:\GoldenLocal (sin Docker). Subcarpetas:
#   app\        la aplicación (se reemplaza entera al actualizar)         python\   Python embebido
#   pgsql\      PostgreSQL (binarios)                                      tools\    WinSW (servicios)
#   scripts\    estos scripts                                              config\   local.env (secretos; solo SYSTEM y Administradores)
#   data\       pgdata (la base), files (fotos y documentos), update (peticiones de actualización)
#   backups\    copias de la base (antes de cada actualización y diarias)  logs\     registros   certs\ certificados
$ErrorActionPreference = 'Stop'
$Root      = if ($env:GOLDEN_LOCAL_ROOT) { $env:GOLDEN_LOCAL_ROOT } else { 'C:\GoldenLocal' }
$AppDir    = Join-Path $Root 'app'
$PyDir     = Join-Path $Root 'python'
$PgDir     = Join-Path $Root 'pgsql'
$ToolsDir  = Join-Path $Root 'tools'
$ScriptsDir= Join-Path $Root 'scripts'
$ConfigDir = Join-Path $Root 'config'
$DataDir   = Join-Path $Root 'data'
$PgData    = Join-Path $DataDir 'pgdata'
$FilesDir  = Join-Path $DataDir 'files'
$UpdateDir = Join-Path $DataDir 'update'
$BackupDir = Join-Path $Root 'backups'
$LogDir    = Join-Path $Root 'logs'
$CertDir   = Join-Path $Root 'certs'
$EnvFile   = Join-Path $ConfigDir 'local.env'
$Python    = Join-Path $PyDir 'python.exe'
$PgPort    = 5433                      # distinto de 5432 para no chocar con un Postgres que el equipo ya tenga
$AppPort   = 8443
$SvcPg     = 'GoldenLocalDB'
$SvcApp    = 'GoldenLocalApp'
$SvcUpd    = 'GoldenLocalUpdater'

function Write-Log([string]$Msg, [string]$File = 'instalador.log') {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $Msg
    Add-Content -Path (Join-Path $LogDir $File) -Value $line -Encoding UTF8
    Write-Host $line
}

function Read-EnvFile([string]$Path = $EnvFile) {
    $h = @{}
    if (Test-Path $Path) {
        Get-Content $Path -Encoding UTF8 | ForEach-Object {
            if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') { $h[$Matches[1]] = $Matches[2] }
        }
    }
    return $h
}

function Set-EnvKey([string]$Key, [string]$Value) {
    New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
    $lines = @(); if (Test-Path $EnvFile) { $lines = @(Get-Content $EnvFile -Encoding UTF8) }
    $found = $false
    # @(...) fuerza una lista: con una sola línea PowerShell devuelve un texto suelto y «+=» pegaba las variables en una sola línea
    $lines = @($lines | ForEach-Object { if ($PSItem -match "^\s*$Key\s*=") { $found = $true; "$Key=$Value" } else { $PSItem } })
    if (-not $found) { $lines = @($lines) + @("$Key=$Value") }
    Set-Content -Path $EnvFile -Value $lines -Encoding UTF8
}

function Protect-File([string]$Path) {
    # Solo SYSTEM y Administradores pueden leer los secretos.
    & icacls $Path /inheritance:r /grant:r '*S-1-5-18:(F)' '*S-1-5-32-544:(F)' | Out-Null
}

function New-RandomSecret([int]$Bytes = 32) {
    $b = New-Object byte[] $Bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return ([BitConverter]::ToString($b) -replace '-', '').ToLower()
}

function Import-GoldenEnv {
    # Carga local.env en las variables de entorno del proceso actual (lo usan la app, las migraciones y el respaldo).
    (Read-EnvFile).GetEnumerator() | ForEach-Object { Set-Item -Path "Env:$($_.Key)" -Value $_.Value }
}

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    # JSON/archivos que lee Python: UTF-8 SIN marca de orden de bytes (con ella json.loads falla).
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function Write-UpdateStatus([string]$State, [string]$Message, [hashtable]$Extra = @{}) {
    New-Item -ItemType Directory -Force -Path $UpdateDir | Out-Null
    $o = @{ state = $State; message = $Message; at = (Get-Date).ToUniversalTime().ToString('s') } + $Extra
    Write-Utf8NoBom (Join-Path $UpdateDir 'update-status.json') ($o | ConvertTo-Json -Compress)
    Write-Log "[actualización] $State - $Message" 'actualizador.log'
}

function Get-LanAddresses {
    # 24-nov-2026 (decisión de Juan David): la dirección principal SIEMPRE es la de la red de los routers del evento (192.168.1.x) aunque el equipo también esté en otro Wi‑Fi (p. ej. 192.168.0.x con internet).
    # Antes salía en el orden que diera Windows y el instalador podía guardar la del Wi‑Fi de la casa como PUBLIC_BASE_URL. Otra red: variable LOCAL_PREFERRED_SUBNET en local.env (p. ej. 10.0.0.).
    $all = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.PrefixOrigin -ne 'WellKnown' } |
        ForEach-Object { $_.IPAddress })
    $pref = '192.168.1.'
    try { $e = Read-EnvFile; if ($e['LOCAL_PREFERRED_SUBNET']) { $pref = $e['LOCAL_PREFERRED_SUBNET'] } } catch { }
    @($all | Where-Object { $_.StartsWith($pref) }) + @($all | Where-Object { -not $_.StartsWith($pref) })
}

function Update-RouteMetrics {
    # Servidor con DOS redes: el cable al router del evento (sin internet; los demás equipos entran por ahí) y otra con internet (Wi-Fi, zona del celular, otro cable). Windows, al ver un cable con puerta de enlace, manda TODO el tráfico
    # por él aunque no tenga salida, y la sincronización con producción se queda sin internet. Aquí, si Windows ve que una conexión SÍ tiene internet y otra solo red local, la de solo red local pasa a prioridad baja (métrica 700):
    # la red local sigue igual (los demás equipos entran sin cambio) y el internet sale por la que lo tiene. Si deja de haber dos redes (o la otra consigue internet), se devuelve a automático. Idempotente; devuelve cuántos cambios hizo.
    $mark = 700
    $changed = 0
    $beat = Join-Path $UpdateDir 'net-doctor.json'          # 1-dic-2026: la app (app/local_net.py) prueba cada red contra la nube y decide; con su latido reciente este paso no hace nada
    if ((Test-Path $beat) -and ((Get-Date) - (Get-Item $beat).LastWriteTime).TotalMinutes -lt 3) { return 0 }
    try {
        $profiles = @(Get-NetConnectionProfile -ErrorAction Stop | Where-Object { $_.IPv4Connectivity -ne 'Disconnected' })
        $withNet = @($profiles | Where-Object { $_.IPv4Connectivity -eq 'Internet' })
        foreach ($p in $profiles) {
            $ifc = Get-NetIPInterface -InterfaceIndex $p.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
            if (-not $ifc) { continue }
            $ours = ($ifc.AutomaticMetric -eq 'Disabled' -and $ifc.InterfaceMetric -eq $mark)
            $noNet = ($p.IPv4Connectivity -ne 'Internet')
            if ($noNet -and $withNet.Count -gt 0 -and -not $ours) {
                Set-NetIPInterface -InterfaceIndex $p.InterfaceIndex -AddressFamily IPv4 -AutomaticMetric Disabled -InterfaceMetric $mark
                Write-Log "Red «$($p.Name)» (solo red local): prioridad baja para que el internet salga por la otra red" 'actualizador.log'
                $changed++
            } elseif ($ours -and ((-not $noNet) -or $withNet.Count -eq 0)) {
                Set-NetIPInterface -InterfaceIndex $p.InterfaceIndex -AddressFamily IPv4 -AutomaticMetric Enabled
                Write-Log "Red «$($p.Name)»: prioridad devuelta a automática" 'actualizador.log'
                $changed++
            }
        }
    } catch { Write-Log "Prioridad de redes: $_" 'actualizador.log' }
    return $changed
}

function Update-ServerCert {
    # Si este equipo cambió de dirección IP (de fija a automática o al revés, otro router), el certificado HTTPS ya no cubre la nueva y el navegador de los otros equipos avisaría.
    # Se vuelve a firmar con la MISMA autoridad (los celulares que ya la instalaron no repiten nada) y conserva las direcciones anteriores. Devuelve $true si regeneró (hay que reiniciar la app para que lo lea).
    $serverPem = Join-Path $CertDir 'server.pem'
    if (-not (Test-Path $serverPem)) { return $false }
    $ips = @(Get-LanAddresses)
    if ($ips.Count -eq 0) { return $false }
    try {
        $missing = "$(& $Python (Join-Path $ScriptsDir 'gen_cert.py') --missing $serverPem @ips)".Trim()
        if (-not $missing) { return $false }
        Write-Log "Certificado HTTPS: falta cubrir la(s) dirección(es) $missing; se vuelve a firmar" 'actualizador.log'
        & $Python (Join-Path $ScriptsDir 'gen_cert.py') $CertDir $env:COMPUTERNAME @ips | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Log 'Certificado HTTPS: no se pudo volver a firmar' 'actualizador.log'; return $false }
        return $true
    } catch { Write-Log "Certificado HTTPS: $_" 'actualizador.log'; return $false }
}

function Invoke-Pg([string]$Tool, [string[]]$Arguments) {
    # Herramientas cliente de PostgreSQL (psql, pg_dump, pg_restore) con la clave del archivo de configuración.
    $e = Read-EnvFile
    $env:PGPASSWORD = $e['LOCAL_DB_PASSWORD']
    & (Join-Path $PgDir "bin\$Tool.exe") -h 127.0.0.1 -p $PgPort -U golden @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Tool terminó con error ($LASTEXITCODE)" }
}

function Backup-Database([string]$Prefix) {
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    $f = Join-Path $BackupDir ("{0}-{1:yyyyMMdd-HHmmss}.dump" -f $Prefix, (Get-Date))
    Invoke-Pg 'pg_dump' @('-Fc', '-f', $f, 'golden')
    if (-not (Test-Path $f) -or (Get-Item $f).Length -lt 1024) { throw 'La copia de la base salió vacía' }
    return $f
}

# ---------------------------------------------------------------------------------------------- Visual C++ y PostgreSQL (4-dic-2026: error 0xC0000005 al instalar)
# En algunos equipos initdb fallaba con «el proceso hijo fue terminado por una excepción 0xC0000005»: postgres.exe se cae al arrancar. Causa típica: el componente «Visual C++ 2015-2022 x64»
# del equipo es más viejo que el que necesita PostgreSQL 18, o está dañado. Antes solo se miraba Installed=1 y, si estaba, no se tocaba. Ahora (lo usan install.ps1 y prereq.ps1, que es también
# el acceso directo «verificar y reparar»): se compara la versión del equipo con la del tools\vc_redist.x64.exe que trae el instalador (más vieja o ausente = /install), se prueban postgres.exe e
# initdb.exe con «-V» y, si se caen, se REPARA el componente (/repair) y se vuelve a probar (máximo 2 intentos).
$VcRegKey     = 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
$VcRedist     = Join-Path $ToolsDir 'vc_redist.x64.exe'
# Código de salida de Windows de un programa que se cae al arrancar: 0xC0000005 (acceso inválido), 0xC0000135 (falta una DLL), 0xC000007B (DLL de otra arquitectura o dañada)
$PgCrashCodes = @(-1073741819, -1073741515, -1073741701)
$RunOnceKey   = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce'
$ContinueName = 'GoldenLocalContinuar'

function Format-ExitCode([int]$Code) { '{0} (0x{1:X8})' -f $Code, $Code }

function Set-QuietErrorMode {
    # Si a postgres.exe le falta una DLL, Windows abre la ventana «Error del sistema» y espera un clic: el instalador (oculto) quedaría colgado. SEM_FAILCRITICALERRORS (0x1) + SEM_NOOPENFILEERRORBOX (0x8000)
    # en este proceso; los programas que lance lo heredan. NO se apaga el informe de errores de Windows: el Visor de eventos sigue anotando la caída (lo usa el diagnóstico).
    try {
        if (-not ('Golden.ErrMode' -as [type])) { Add-Type -Namespace Golden -Name ErrMode -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetErrorMode(uint uMode);' }
        [void][Golden.ErrMode]::SetErrorMode(0x8001)
    } catch { }
}

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    # Corre un programa de consola y devuelve su código y su salida como texto. Dos cuidados:
    #  - Con $ErrorActionPreference='Stop', Windows PowerShell 5.1 convierte la primera línea de stderr (con 2>&1) en una excepción: el error de initdb salía como «Motivo» SIN pasar por nuestro manejo.
    #  - LC_MESSAGES=C y LANGUAGE=en: PostgreSQL escribe sus mensajes en inglés (ASCII). En español salían en la página ANSI y PowerShell los leía con la de la consola (OEM 850): «excepción» → «excepci¾n».
    #    Nuestros mensajes siguen en español; los de PostgreSQL quedan en inglés y se leen bien en cualquier Windows.
    $ErrorActionPreference = 'Continue'
    if (-not (Test-Path $Exe)) { return [pscustomobject]@{ Code = -1; Output = "no existe $Exe" } }
    $saved = @{ LC_MESSAGES = $env:LC_MESSAGES; LANGUAGE = $env:LANGUAGE }
    try {
        $env:LC_MESSAGES = 'C'; $env:LANGUAGE = 'en'
        $global:LASTEXITCODE = -1                     # que no quede el código de un programa anterior
        $out = @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = -1 }
        return [pscustomobject]@{ Code = [int]$code; Output = ($out -join "`n").Trim() }
    } catch {
        return [pscustomobject]@{ Code = -1; Output = "$($_.Exception.Message)" }
    } finally {
        foreach ($k in @($saved.Keys)) { [Environment]::SetEnvironmentVariable($k, $saved[$k], 'Process') }
    }
}

function Get-VcInstalledVersion {
    # Versión del componente instalado según el registro (Major.Minor.Bld.Rbld). Sin la clave o con Installed distinto de 1 = no instalado ($null).
    try {
        if (-not (Test-Path $VcRegKey)) { return $null }
        $p = Get-ItemProperty $VcRegKey -ErrorAction Stop
        if ($p.Installed -ne 1) { return $null }
        return [version]('{0}.{1}.{2}.{3}' -f [int]$p.Major, [int]$p.Minor, [int]$p.Bld, [int]$p.Rbld)
    } catch { return $null }
}

function Get-VcBundledVersion {
    # Versión del tools\vc_redist.x64.exe que trae el instalador (FileVersion o, si no, ProductVersion; p. ej. 14.42.34433.0).
    if (-not (Test-Path $VcRedist)) { return $null }
    $vi = (Get-Item $VcRedist).VersionInfo
    foreach ($t in @($vi.FileVersion, $vi.ProductVersion)) {
        if ("$t" -match '(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?') { return [version]('{0}.{1}.{2}.{3}' -f $Matches[1], $Matches[2], $Matches[3], $(if ($Matches[4]) { $Matches[4] } else { '0' })) }
    }
    return $null
}

function Invoke-VcRedist([ValidateSet('install', 'repair')][string]$Mode) {
    # Códigos: 0 bien · 1638 ya hay una versión igual o más nueva (bien) · 3010/1641 bien pero Windows pide reiniciar · cualquier otro = error con mensaje claro.
    if (-not (Test-Path $VcRedist)) { throw 'Falta el componente Visual C++ dentro del instalador (tools\vc_redist.x64.exe). Vuelve a descargar el instalador.' }
    $argsVc = if ($Mode -eq 'repair') { '/repair /quiet /norestart' } else { '/install /quiet /norestart' }
    $p = Start-Process $VcRedist -ArgumentList $argsVc -Wait -PassThru
    $code = [int]$p.ExitCode
    Write-Log "Visual C++ x64: vc_redist $argsVc terminó con código $code"
    if ($code -in 0, 1638, 3010, 1641) { return $code }
    $verb = if ($Mode -eq 'repair') { 'reparar' } else { 'instalar' }
    if ($code -eq 1618) { throw "No se pudo $verb el componente Visual C++ de Windows: Windows está instalando otra cosa en este momento (código 1618). Espera a que termine (o reinicia el equipo) y vuelve a ejecutar el instalador." }
    throw "No se pudo $verb el componente Visual C++ 2015-2022 x64 de Windows (código $code). Reinicia el equipo y vuelve a ejecutar el instalador; si se repite, pásale logs\resultado-instalacion.txt al equipo de Golden."
}

function Update-VcRuntime([switch]$ForceRepair) {
    # Deja Visual C++ al día: si el del equipo es MÁS VIEJO que el del instalador (o no está) → /install. Si es igual o más nuevo no se toca, salvo con -ForceRepair (PostgreSQL se cae) → /repair.
    # Con una versión más nueva en el equipo, /repair del paquete viejo responde 1638 y no cambia nada (es lo correcto: no se baja de versión).
    $inst = Get-VcInstalledVersion
    $mine = Get-VcBundledVersion
    $r = [pscustomobject]@{ Installed = $inst; Bundled = $mine; Action = 'ninguna'; Code = 0; RebootPending = $false }
    $older = (-not $inst) -or ($mine -and $inst -lt $mine)
    if ($older) { $r.Action = 'install' }
    elseif ($ForceRepair) { $r.Action = 'repair' }
    else { Write-Log "Visual C++ x64: al día ($inst; el del instalador es $mine)"; return $r }
    Write-Log ("Visual C++ x64: en el equipo {0}, en el instalador {1} → {2}" -f $(if ($inst) { $inst } else { 'no instalado' }), $(if ($mine) { $mine } else { 'desconocida' }), $r.Action)
    $r.Code = Invoke-VcRedist $r.Action
    $r.RebootPending = ($r.Code -in 3010, 1641)
    return $r
}

function Test-PgBinaries {
    # Prueba previa: «postgres.exe -V» e «initdb.exe -V». Si se caen (0xC0000005 / 0xC0000135 / 0xC000007B) o no responden «PostgreSQL», initdb fallaría igual.
    $bad = @()
    foreach ($exe in @('postgres.exe', 'initdb.exe')) {
        $r = Invoke-Native (Join-Path $PgDir "bin\$exe") @('-V')
        $crashed = $r.Code -in $PgCrashCodes
        $ok = (-not $crashed) -and ($r.Code -eq 0) -and ($r.Output -match 'PostgreSQL')
        $first = (($r.Output -split "`n") | Select-Object -First 1)
        Write-Log ("Prueba de PostgreSQL: {0} -V → código {1}{2}" -f $exe, (Format-ExitCode $r.Code), $(if ($first) { " · $first" } else { '' }))
        if (-not $ok) { $bad += ("{0} -V terminó con código {1}{2}" -f $exe, (Format-ExitCode $r.Code), $(if ($crashed) { ' (se cayó al arrancar)' } else { '' })) }
    }
    return [pscustomobject]@{ Ok = ($bad.Count -eq 0); Detail = ($bad -join '; ') }
}

function Repair-PgRuntime {
    # Prueba postgres.exe/initdb.exe; si se caen, repara (o instala) Visual C++ y vuelve a probar. Máximo 2 intentos de reparación; cada intento queda en logs\instalador.log.
    $reboot = $false
    $attempt = 0
    $t = Test-PgBinaries
    while ((-not $t.Ok) -and $attempt -lt 2) {
        $attempt++
        Write-Log "PostgreSQL no arranca ($($t.Detail)): intento $attempt de 2 de reparar Visual C++ x64"
        $v = Update-VcRuntime -ForceRepair
        if ($v.RebootPending) { $reboot = $true }
        $t = Test-PgBinaries
    }
    if ($t.Ok -and $attempt -gt 0) { Write-Log "PostgreSQL arranca después de reparar Visual C++ ($attempt intento(s))" }
    return [pscustomobject]@{ Ok = $t.Ok; RebootPending = $reboot; Detail = $t.Detail; Attempts = $attempt }
}

function Get-InstallDiagnostics([int]$Minutes = 30) {
    # Diagnóstico para resultado-instalacion.txt cuando PostgreSQL no arranca. Sin datos personales: versión de Windows, versiones de Visual C++, NOMBRES de antivirus y, del Visor de eventos
    # (Aplicación, Id 1000), solo programa, módulo con errores y código de excepción de la última caída de postgres.exe/initdb.exe en los últimos 30 min. Todo con try/catch: nunca tumba nada.
    $lines = @()
    try { $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop; $lines += "Windows: $($os.Caption) (compilación $($os.BuildNumber))" } catch { $lines += 'Windows: no se pudo leer la versión' }
    $vi = Get-VcInstalledVersion; $vb = Get-VcBundledVersion
    $lines += "Visual C++ 2015-2022 x64 en el equipo: $(if ($vi) { $vi } else { 'no instalado' }) · el que trae el instalador: $(if ($vb) { $vb } else { 'desconocido' })"
    $av = @()
    try { $av = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop | ForEach-Object { "$($_.displayName)".Trim() } | Where-Object { $_ } | Sort-Object -Unique) } catch { }
    $lines += "Antivirus: $(if ($av.Count) { $av -join ', ' } else { 'no se pudo leer (en Windows Server no aparece)' })"
    $crash = $null
    try {
        $ev = Get-WinEvent -FilterHashtable @{ LogName = 'Application'; Id = 1000; StartTime = (Get-Date).AddMinutes(-$Minutes) } -ErrorAction Stop |
            Where-Object { $_.Properties.Count -gt 6 -and "$($_.Properties[0].Value)" -match '^(postgres|initdb)\.exe$' } | Select-Object -First 1
        if ($ev) {
            $exc = "$($ev.Properties[6].Value)"; if ($exc -match '^[0-9a-fA-F]{8}$') { $exc = "0x$exc" }
            $crash = [pscustomobject]@{ App = "$($ev.Properties[0].Value)"; Module = "$($ev.Properties[3].Value)"; ModuleVersion = "$($ev.Properties[4].Value)"; Code = $exc }
            $lines += ("Visor de eventos ({0:yyyy-MM-dd HH:mm}): {1} se cayó · módulo con errores: {2} {3} · código de excepción: {4}" -f $ev.TimeCreated, $crash.App, $crash.Module, $crash.ModuleVersion, $crash.Code)
        }
    } catch { }
    if (-not $crash) { $lines += "Visor de eventos: sin caídas de postgres.exe/initdb.exe anotadas en los últimos $Minutes min" }
    $thirdAv = @($av | Where-Object { $_ -notmatch 'Defender' })
    $avName = if ($thirdAv.Count) { $thirdAv -join ', ' } else { '' }
    if ($crash -and $crash.Module -match '^(vcruntime140|msvcp140|concrt140|ucrtbase|api-ms-win-crt)') {
        $cause = "Posible causa: el componente Visual C++ 2015-2022 x64 de Windows está dañado (PostgreSQL se cae dentro de «$($crash.Module)»)."
    } elseif ($crash -and $crash.Module -and $crash.Module -notmatch '^(postgres|initdb|ntdll|kernelbase|kernel32|lib|icu|zlib|unknown)') {
        $cause = "Posible causa: un programa ajeno se mete en PostgreSQL y lo tumba (módulo «$($crash.Module)»; suele ser un antivirus$(if ($avName) { ": $avName" }))."
    } elseif ($avName) {
        $cause = "Posible causa: componente Visual C++ dañado o el antivirus «$avName» bloqueando a PostgreSQL."
    } else {
        $cause = 'Posible causa: el componente Visual C++ 2015-2022 x64 de Windows está dañado o incompleto.'
    }
    $advice = 'Qué hacer: reinicia el equipo y vuelve a ejecutar el instalador (repara Visual C++ solo; es repetible).'
    if ($avName) { $advice += " Si sigue igual, pide a quien administra el antivirus «$avName» que agregue C:\GoldenLocal a sus exclusiones." }
    $advice += ' Y pásale este archivo al equipo de Golden.'
    return [pscustomobject]@{ Cause = $cause; Advice = $advice; Lines = $lines }
}

function Register-ContinueAfterReboot([string]$ProductionUrl = '') {
    # Reinicio pendiente (vc_redist devolvió 3010/1641 y PostgreSQL sigue sin arrancar): se deja una entrada RunOnce en HKLM que vuelve a correr install.ps1 al iniciar sesión.
    # Por qué RunOnce de HKLM y no una tarea programada como SYSTEM: Windows solo la procesa cuando inicia sesión un ADMINISTRADOR y la corre con sus permisos elevados, que es el mismo contexto en
    # que corre hoy el instalador (initdb suelta los privilegios de administrador y deja la base a nombre de NetworkService; como SYSTEM se comporta distinto), y las tareas programadas ya se nos
    # quedaron en «Queued» sin correr en algunos equipos. Windows BORRA la entrada antes de ejecutarla (corre una sola vez). Si aun así no quedara elevado, install.ps1 -Continuar pide permisos (UAC).
    # «cmd /c start» la suelta en su propia ventana para no frenar el escritorio mientras instala.
    $cmd = 'cmd.exe /c start "Golden Local" powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $ScriptsDir 'install.ps1') + '" -Continuar'
    if ($ProductionUrl) { $cmd += ' -ProductionUrl "' + $ProductionUrl + '"' }
    if (-not (Test-Path $RunOnceKey)) { New-Item -Path $RunOnceKey -Force | Out-Null }
    Set-ItemProperty -Path $RunOnceKey -Name $ContinueName -Value $cmd -Type String
    Write-Log "Continuación tras reiniciar programada (RunOnce $ContinueName)"
}

function Unregister-ContinueAfterReboot {
    try { if ((Get-ItemProperty -Path $RunOnceKey -ErrorAction Stop).$ContinueName) { Remove-ItemProperty -Path $RunOnceKey -Name $ContinueName -ErrorAction Stop } } catch { }
}
