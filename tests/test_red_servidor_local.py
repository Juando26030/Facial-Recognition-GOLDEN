"""1-dic-2026: la red del servidor local se revisa y se arregla sola (app/local_net.py + app/windows/net_doctor.ps1): varias redes, mismo rango, DNS y portal del lugar.
Lo que depende de Windows no corre aquí; se prueba la lógica pura, los textos y que todo esté conectado (actualización, instalador, Sincronización)."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
read = lambda *p: (ROOT.joinpath(*p)).read_text(encoding="utf-8")          # noqa: E731


def test_problems_are_explained_in_plain_words():
    from app import local_net
    assert local_net.problems(None) == []
    ok = {"ok": True, "adapters": [{"name": "Wi-Fi 2", "works": True}], "dns": {"system": True, "public": True}}
    assert local_net.problems(ok) == []
    bad = {"ok": False, "adapters": [{"name": "Wi-Fi 2", "works": False}, {"name": "Ethernet 2", "works": False}], "portal": ["Wi-Fi 2"],
           "same_subnet": [["Wi-Fi 2", "Ethernet 2", "192.168.1.20", "192.168.1.30"]], "dns": {"system": False, "public": False}}
    text = " ".join(local_net.problems(bad))
    assert "iniciar sesión" in text and "mismo rango" in text and "192.168.50.1" in text and "DNS" in text and "Ninguna de las redes" in text


def test_domain_for_the_dns_rule():
    from app import local_net
    assert local_net.domain_of("app.golden-eventos.com") == "golden-eventos.com" and local_net.domain_of("localhost") == "localhost"


def test_off_outside_windows():
    from app import local_net
    assert local_net.enabled() is False and local_net.start() is False and local_net.status() == {"enabled": False, "problems": []}


def test_doctor_script_covers_the_three_causes():
    ps = read("app", "windows", "net_doctor.ps1")
    assert "--interface $ip" in ps and "InterfaceMetric $Mark" in ps                       # 1. prueba cada red de verdad y baja la que no llega
    assert "same_subnet" in ps                                                                # 2. mismo rango: se avisa
    assert "Add-DnsClientNrptRule" in ps and "Remove-DnsClientNrptRule" in ps and "Orum-DNS" in ps          # 3. DNS solo para la nube, y se quita sola
    assert "msftconnecttest" in ps                                                            # portal del lugar


def test_wired_into_update_installer_and_screen():
    assert "local_net.start()" in read("app", "node_sync.py")
    assert '"network": local_net.status()' in read("app", "routers", "node_sync.py")
    assert "net.problems" in read("static", "js", "sincronizacion-page.js")
    assert '"winscripts"' in read("deploy", "windows", "build_cross.py")
    assert "net-doctor.json" in read("deploy", "windows", "config.ps1")          # el script viejo no le pelea las prioridades a la app


def test_no_connection_says_why():
    import socket
    from app import node_sync
    e = node_sync.no_connection(OSError("x"))
    assert node_sync.is_offline_error(e) and str(e).startswith("Sin conexión con la nube (")
    assert "DNS" in node_sync._why(socket.gaierror(11001, "getaddrinfo failed"))
    assert "a tiempo" in node_sync._why(socket.timeout("timed out"))
