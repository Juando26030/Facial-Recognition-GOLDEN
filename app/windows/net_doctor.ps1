# Orum · Médico de red del servidor local (1-dic-2026). Lo corre la aplicación (app/local_net.py) cada minuto, como SYSTEM, en el servidor local de Windows.
# Resuelve o explica las tres causas por las que un servidor «conectado» no llega a la nube:
#   1. RUTA: con dos redes (cable al router del evento + Wi-Fi o celular con internet), Windows saca el tráfico por la que NO tiene salida. Se PRUEBA de verdad cada red contra la nube
#      (curl atado a la dirección de esa red) y las que no llegan pasan a prioridad baja (métrica 750); las que llegan, a automática. La red local de los quioscos no cambia.
#   2. MISMO RANGO: las dos redes usan las mismas direcciones (p. ej. 192.168.1.x): Windows no sabe por cuál salir. No se puede arreglar desde el equipo: se AVISA (cambiar el rango del router del evento).
#   3. DNS: el nombre de la nube no se resuelve con el DNS de las redes pero sí con un DNS público: se agrega una regla SOLO para el dominio de la nube (NRPT, comentario «Orum-DNS»).
#      Si después el DNS de la red vuelve a funcionar y el público no, la regla se quita sola.
#   Además detecta el PORTAL CAUTIVO (Wi-Fi de hotel/centro de eventos que pide iniciar sesión en una página): se avisa para abrir el navegador en este equipo.
# Imprime un JSON con lo que vio y lo que cambió. Nunca toca la configuración de los quioscos ni del router. Desactivar: LOCAL_NET_FIX=0 en el .env.
param([Parameter(Mandatory = $true)][string]$CloudHost, [string]$Domain = '')
$ErrorActionPreference = 'SilentlyContinue'
$Mark = 750
$out = [ordered]@{ ok = $true; adapters = @(); changed = @(); same_subnet = @(); dns = [ordered]@{}; portal = @() }

function Probe([string]$ip) {
    $code = & curl.exe -s -o NUL -m 8 --interface $ip -w '%{http_code}' "https://$CloudHost/health" 2>$null
    return ("$code" -eq '200')
}
function Portal([string]$ip) {
    $body = & curl.exe -s -m 6 --interface $ip 'http://www.msftconnecttest.com/connecttest.txt' 2>$null
    return ($body -and ("$body" -notmatch 'Microsoft Connect Test'))
}
function NetOf([string]$ip, [int]$len) {
    $b = ([Net.IPAddress]::Parse($ip)).GetAddressBytes(); [Array]::Reverse($b); $n = [BitConverter]::ToUInt32($b, 0)
    $m = if ($len -le 0) { 0 } else { [uint32]([math]::Pow(2, 32) - [math]::Pow(2, 32 - $len)) }
    return ($n -band $m)
}

try {
    $routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -AddressFamily IPv4 | Where-Object { $_.NextHop -ne '0.0.0.0' })
    $seen = @{}
    foreach ($r in $routes) {
        if ($seen.ContainsKey($r.InterfaceIndex)) { continue }
        $seen[$r.InterfaceIndex] = $true
        $ad = Get-NetAdapter -InterfaceIndex $r.InterfaceIndex
        if (-not $ad -or $ad.Status -ne 'Up') { continue }
        $addr = Get-NetIPAddress -InterfaceIndex $r.InterfaceIndex -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1
        if (-not $addr) { continue }
        $ifc = Get-NetIPInterface -InterfaceIndex $r.InterfaceIndex -AddressFamily IPv4
        $works = Probe $addr.IPAddress
        $out.adapters += [ordered]@{ name = $ad.Name; index = $r.InterfaceIndex; ip = $addr.IPAddress; prefix = $addr.PrefixLength; gateway = $r.NextHop; metric = $ifc.InterfaceMetric
                                     auto = ($ifc.AutomaticMetric -eq 'Enabled'); works = $works; portal = $false }
    }
    $good = @($out.adapters | Where-Object { $_.works })
    foreach ($a in $out.adapters) {
        if (-not $a.works) { if (Portal $a.ip) { $a.portal = $true; $out.portal += $a.name } }
        $ours = (-not $a.auto) -and ($a.metric -eq $Mark)
        if ($good.Count -gt 0 -and -not $a.works -and -not $ours) {
            Set-NetIPInterface -InterfaceIndex $a.index -AddressFamily IPv4 -AutomaticMetric Disabled -InterfaceMetric $Mark
            $out.changed += "Red «$($a.name)» sin salida a la nube: prioridad baja"
        } elseif ($a.works -and -not $a.auto -and $a.metric -ge 700) {
            Set-NetIPInterface -InterfaceIndex $a.index -AddressFamily IPv4 -AutomaticMetric Enabled
            $out.changed += "Red «$($a.name)» sí llega a la nube: prioridad automática"
        }
    }
    for ($i = 0; $i -lt $out.adapters.Count; $i++) {
        for ($j = $i + 1; $j -lt $out.adapters.Count; $j++) {
            $x = $out.adapters[$i]; $y = $out.adapters[$j]; $len = [math]::Min([int]$x.prefix, [int]$y.prefix)
            if ((NetOf $x.ip $len) -eq (NetOf $y.ip $len)) { $out.same_subnet += , @($x.name, $y.name, $x.ip, $y.ip) }
        }
    }
    # DNS: ¿se resuelve el nombre de la nube con el DNS de las redes? ¿y con uno público?
    $sys = [bool](Resolve-DnsName $CloudHost -Type A -DnsOnly -QuickTimeout -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress })
    $pub = [bool](Resolve-DnsName $CloudHost -Type A -DnsOnly -Server '1.1.1.1' -QuickTimeout -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress })
    if (-not $pub) { $pub = [bool](Resolve-DnsName $CloudHost -Type A -DnsOnly -Server '8.8.8.8' -QuickTimeout -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress }) }
    $ns = if ($Domain) { ".$Domain" } else { ".$CloudHost" }
    $rule = @(Get-DnsClientNrptRule | Where-Object { $_.Comment -eq 'Orum-DNS' })
    if ($rule.Count -gt 0) {
        if (-not $pub) { $rule | ForEach-Object { Remove-DnsClientNrptRule -Name $_.Name -Force }; $out.changed += 'DNS público no responde: se quitó la regla de DNS de la nube'; $rule = @() }
    } elseif (-not $sys -and $pub) {
        Add-DnsClientNrptRule -Namespace $ns -NameServers '1.1.1.1', '8.8.8.8' -Comment 'Orum-DNS' | Out-Null
        Clear-DnsClientCache
        $out.changed += "El DNS de la red no resolvía la nube: «$ns» ahora usa DNS público (1.1.1.1 / 8.8.8.8)"
        $rule = @(1)
    }
    $out.dns = [ordered]@{ system = $sys; public = $pub; rule = ($rule.Count -gt 0) }
    $out.ok = ($good.Count -gt 0)
} catch {
    $out.ok = $false; $out.error = "$_"
}
$out | ConvertTo-Json -Depth 5 -Compress
