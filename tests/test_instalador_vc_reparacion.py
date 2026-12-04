"""Instalador de Windows: «el proceso hijo fue terminado por una excepción 0xC0000005» al crear la base (4-dic-2026).

postgres.exe se caía al arrancar en equipos con el componente Visual C++ 2015-2022 x64 viejo o dañado y prereq.ps1 solo miraba Installed=1. Sin Windows aquí:
se fija el TEXTO de los scripts (comparación de versión, /repair, prueba previa, reintentos, continuación tras reiniciar, diagnóstico y codificación).
"""
from pathlib import Path

WIN = Path(__file__).resolve().parent.parent / "deploy" / "windows"


def _ps(name):
    return (WIN / name).read_text(encoding="utf-8-sig")


def _code(text):
    """Solo código (sin líneas de comentario), para no dar por buena una regla que solo está explicada."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("#", "//")))


def test_vc_se_compara_por_version_con_el_del_instalador():
    cfg = _code(_ps("config.ps1"))
    assert "'HKLM:\\SOFTWARE\\Microsoft\\VisualStudio\\14.0\\VC\\Runtimes\\x64'" in cfg
    for part in ("$p.Major", "$p.Minor", "$p.Bld", "$p.Rbld", "$p.Installed -ne 1"):
        assert part in cfg
    assert "VersionInfo" in cfg and "FileVersion" in cfg and "ProductVersion" in cfg
    # más vieja o ausente → /install; igual o más nueva → nada, salvo -ForceRepair → /repair
    assert "$older = (-not $inst) -or ($mine -and $inst -lt $mine)" in cfg
    assert "elseif ($ForceRepair) { $r.Action = 'repair' }" in cfg
    assert "'/repair /quiet /norestart'" in cfg and "'/install /quiet /norestart'" in cfg
    # códigos: 0 y 1638 bien; 3010/1641 = reinicio pendiente; otro = error claro
    assert "$code -in 0, 1638, 3010, 1641" in cfg and "$r.Code -in 3010, 1641" in cfg
    assert "No se pudo $verb el componente Visual C++" in cfg


def test_prereq_ya_no_se_conforma_con_installed_1():
    pre = _code(_ps("prereq.ps1"))
    assert "function Test-Vc" not in pre                     # el comportamiento viejo: si Installed=1 no hacía nada
    assert "Update-VcRuntime" in pre and "Repair-PgRuntime" in pre
    # el acceso directo «verificar y reparar» corre prereq.ps1: usa las mismas funciones (config.ps1)
    iss = (WIN / "GoldenLocal.iss").read_text(encoding="utf-8")
    assert "verificar y reparar" in iss and "scripts\\prereq.ps1" in iss


def test_prueba_previa_de_postgres_con_codigos_de_caida_y_maximo_dos_intentos():
    cfg = _code(_ps("config.ps1"))
    assert "@(-1073741819, -1073741515, -1073741701)" in cfg          # 0xC0000005, 0xC0000135, 0xC000007B
    assert "@('postgres.exe', 'initdb.exe')" in cfg and "@('-V')" in cfg
    assert "$r.Output -match 'PostgreSQL'" in cfg
    assert "$attempt -lt 2" in cfg and "Update-VcRuntime -ForceRepair" in cfg
    assert "intento $attempt de 2" in cfg                              # cada intento queda en el registro
    inst = _code(_ps("install.ps1"))
    # en install.ps1 la prueba va justo antes de crear la base
    db = inst.index("$script:Step = 'Base de datos PostgreSQL'")
    assert db < inst.index("$pgCheck = Repair-PgRuntime") < inst.index("bin\\initdb.exe")


def test_initdb_con_0xc0000005_repara_una_vez_y_reintenta_desde_cero():
    inst = _code(_ps("install.ps1"))
    loop = inst[inst.index("foreach ($try in 1..2)"):inst.index("& icacls $PgData /reset")]
    assert "Remove-Item $PgData -Recurse -Force" in loop                 # la carpeta a medias se borra en cada intento (como ya se hacía)
    assert "$try -eq 1 -and $init.Output -match 'C0000005'" in loop
    assert "Update-VcRuntime -ForceRepair" in loop
    assert "No se pudo crear la base de datos" in loop
    assert "Write-Log \"initdb intento $try de 2" in loop


def test_reinicio_pendiente_deja_la_instalacion_programada_y_el_asistente_lo_distingue():
    cfg = _code(_ps("config.ps1"))
    inst = _code(_ps("install.ps1"))
    iss = (WIN / "GoldenLocal.iss").read_text(encoding="utf-8")
    assert "'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\RunOnce'" in cfg and "'GoldenLocalContinuar'" in cfg
    assert "-ExecutionPolicy Bypass -File" in cfg and "-Continuar" in cfg
    assert "[switch]$Continuar" in inst
    assert "Reinicia el equipo; la instalación continúa sola al encender" in inst
    assert "REINICIO PENDIENTE" in inst and "exit 3010" in inst
    # al continuar sin permisos, se piden (UAC) en vez de fallar; y no se vuelve a programar en bucle
    assert "Start-Process powershell -Verb RunAs" in inst and "if ($Continuar) { throw" in inst
    # el asistente: 3010 es «falta reiniciar» (información), no el error; y ofrece reiniciar
    assert "InstallResultCode = 3010" in iss and "FALTA REINICIAR EL EQUIPO" in iss and "mbInformation" in iss
    assert "function NeedRestart(): Boolean;" in iss
    assert iss.index("InstallResultCode = 3010") < iss.index("LA INSTALACIÓN NO QUEDÓ BIEN")
    # la continuación es de una sola vez: se quita al empezar una corrida y al desinstalar
    assert "Unregister-ContinueAfterReboot" in inst and "Unregister-ContinueAfterReboot" in _ps("uninstall.ps1")


def test_diagnostico_sin_datos_personales_si_aun_asi_falla():
    cfg = _code(_ps("config.ps1"))
    inst = _code(_ps("install.ps1"))
    assert "Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct" in cfg
    assert "LogName = 'Application'; Id = 1000" in cfg and "AddMinutes(-$Minutes)" in cfg and "[int]$Minutes = 30" in cfg
    assert "'^(postgres|initdb)\\.exe$'" in cfg
    assert "BuildNumber" in cfg and "Caption" in cfg
    assert "Posible causa:" in cfg and "Defender" in cfg
    # solo nombres: nada de rutas de usuario, nombre del equipo ni del usuario
    diag = cfg[cfg.index("function Get-InstallDiagnostics"):cfg.index("function Register-ContinueAfterReboot")]
    for bad in ("USERNAME", "COMPUTERNAME", "UserName", "Properties[10]"):
        assert bad not in diag
    # en el archivo de resultado, la causa «para dummies» va ARRIBA del paso y del motivo
    trap = inst[inst.index("trap {"):inst.index("Remove-Item $ResultFile")]
    assert "Get-InstallDiagnostics" in trap
    assert trap.index("$diag.Cause") < trap.index('"Paso: $($script:Step)"')
    # nunca se desactiva el antivirus ni se toca Defender
    for f in ("config.ps1", "install.ps1", "prereq.ps1"):
        code = _code(_ps(f))
        assert "Set-MpPreference" not in code and "Add-MpPreference" not in code and "DisableRealtimeMonitoring" not in code


def test_codificacion_sin_tildes_danadas():
    cfg = _code(_ps("config.ps1"))
    inst = _ps("install.ps1")
    iss = (WIN / "GoldenLocal.iss").read_text(encoding="utf-8")
    # mensajes de PostgreSQL en inglés/ASCII y stderr sin volverse excepción
    assert "$env:LC_MESSAGES = 'C'; $env:LANGUAGE = 'en'" in cfg
    assert "$ErrorActionPreference = 'Continue'" in cfg[cfg.index("function Invoke-Native"):]
    assert "Invoke-Native (Join-Path $PgDir 'bin\\initdb.exe')" in inst
    assert "& (Join-Path $PgDir 'bin\\initdb.exe')" not in inst            # el llamado viejo con 'Stop' convertía el error de initdb en «Motivo» con tildes dañadas
    # el resultado se escribe en ANSI (lo que lee LoadStringFromFile del .iss), todo por la misma función
    assert "Set-Content -Path $ResultFile -Value $Lines -Encoding Default" in inst
    assert inst.count("Set-Content -Path $ResultFile") == 1
    assert "LoadStringFromFile" in inst and "LoadStringFromFile(ResFile, Res)" in iss and "CODIFICACIÓN" in iss
    # la ventana «Error del sistema» por una DLL que falta no deja colgado al instalador oculto
    assert "SetErrorMode" in cfg and "Set-QuietErrorMode" in _code(inst) and "Set-QuietErrorMode" in _code(_ps("prereq.ps1"))
