"""Red del servidor local (1-dic-2026, Juan David: «sea cual sea, mandemos un arreglo a servidores locales y al instalador que cubra estas 3 para que no vuelva a pasar»).

Cada minuto, en el servidor local de Windows, corre app/windows/net_doctor.ps1 (como SYSTEM, igual que el servicio de la app) y:
  1. si hay varias redes, PRUEBA cuál llega de verdad a la nube y deja a las demás en prioridad baja (la red local de los quioscos no cambia);
  2. si dos redes usan el mismo rango de direcciones, lo AVISA en Sincronización con lo que hay que hacer (no se puede arreglar desde el equipo);
  3. si el DNS de la red no resuelve la nube y uno público sí, agrega una regla de DNS solo para el dominio de la nube (y la quita si deja de servir);
  y además avisa si una red pide iniciar sesión en una página (portal cautivo).
Va en la aplicación (no en los scripts del instalador) para que llegue a los servidores YA instalados con la actualización normal; el instalador nuevo trae lo mismo.
Al arrancar también copia los scripts nuevos de Windows (app/winscripts, los empaca deploy/windows/build_cross.py) a la carpeta de scripts del servidor: valen desde el próximo reinicio.
Se apaga con LOCAL_NET_FIX=0. Fuera de Windows o en la nube no hace nada. Sin datos personales."""
import json
import logging
import os
import pathlib
import shutil
import subprocess
import threading
import time
from typing import Optional
from urllib.parse import urlparse

log = logging.getLogger("golden.local_net")
HERE = pathlib.Path(__file__).resolve().parent
DOCTOR = HERE / "windows" / "net_doctor.ps1"
WINSCRIPTS = HERE / "winscripts"
INTERVAL = 60
_state = {"at": None, "result": None, "thread": None}
_stop = threading.Event()


def enabled() -> bool:
    from app import localmode
    return os.name == "nt" and localmode.is_local_server() and (os.getenv("LOCAL_NET_FIX") or "1").strip() != "0" and DOCTOR.exists()


def cloud_host() -> str:
    from app import versioning
    return urlparse(versioning.production_url()).hostname or ""


def domain_of(host: str) -> str:
    """El dominio de la nube para la regla de DNS: las dos últimas partes (app.golden-eventos.com -> golden-eventos.com)."""
    parts = [p for p in (host or "").split(".") if p]
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def problems(result: Optional[dict]) -> list:
    """Lo que el coordinador tiene que saber, en palabras simples (para Sincronización). Lista vacía = todo bien o sin datos."""
    if not result:
        return []
    out = []
    adapters = result.get("adapters") or []
    for name in result.get("portal") or []:
        out.append(f"La red «{name}» pide iniciar sesión en una página (portal del lugar). Abre el navegador EN ESTE EQUIPO, entra a cualquier página y acepta las condiciones de esa red.")
    for pair in result.get("same_subnet") or []:
        if isinstance(pair, list) and len(pair) >= 4:
            out.append(f"Las redes «{pair[0]}» ({pair[2]}) y «{pair[1]}» ({pair[3]}) usan el mismo rango de direcciones y Windows no sabe por cuál salir. Cambia el rango del router del "
                       "evento (por ejemplo a 192.168.50.1) o conecta el internet por otra red.")
    dns = result.get("dns") or {}
    if dns and not dns.get("system") and not dns.get("public"):
        out.append("Ninguna red resuelve el nombre de la nube (DNS). Revisa que la red con internet esté bien conectada.")
    if adapters and not result.get("ok"):
        out.append("Ninguna de las redes de este equipo llega a la nube. Revisa el internet (abre una página en el navegador de este equipo) o conéctalo a otra red con internet.")
    elif not adapters and result.get("ok") is False and not result.get("error"):
        out.append("Este equipo no tiene ninguna red con salida a internet.")
    return out


def run_once() -> Optional[dict]:
    host = cloud_host()
    if not host:
        return None
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(DOCTOR), "-CloudHost", host, "-Domain", domain_of(host)],
                           capture_output=True, text=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = (p.stdout or "").strip().splitlines()
        result = json.loads(text[-1]) if text else None
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        log.warning("médico de red: no se pudo correr (%s)", type(e).__name__)
        return None
    if isinstance(result, dict):
        for line in result.get("changed") or []:
            log.info("red: %s", line)
        _state.update(at=time.time(), result=result)
        _heartbeat(result)
    return result


def _heartbeat(result: dict) -> None:
    """Deja constancia para el actualizador (deploy/windows/config.ps1 › Update-RouteMetrics): si la app está cuidando la red, el script viejo no le pelea las prioridades."""
    folder = os.getenv("LOCAL_UPDATE_DIR")
    if not folder:
        return
    try:
        pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(folder) / "net-doctor.json").write_text(json.dumps({"at": time.time(), "ok": bool(result.get("ok"))}), encoding="utf-8")
    except OSError:
        pass


def status() -> dict:
    """Para la pantalla de Sincronización."""
    if not enabled():
        return {"enabled": False, "problems": []}
    r = _state["result"]
    return {"enabled": True, "checked_at": _state["at"], "ok": bool(r and r.get("ok")), "problems": problems(r), "changed": (r or {}).get("changed") or [],
            "adapters": [{"name": a.get("name"), "ip": a.get("ip"), "works": bool(a.get("works")), "portal": bool(a.get("portal"))} for a in (r or {}).get("adapters") or []]}


def sync_winscripts() -> int:
    """Copia los scripts de Windows que traiga la actualización a la carpeta de scripts del servidor (solo los que ya existen allí y cambiaron)."""
    if os.name != "nt" or not WINSCRIPTS.is_dir():
        return 0
    target = HERE.parent.parent / "scripts"          # <raíz>\app\app\local_net.py -> <raíz>\scripts
    if not target.is_dir():
        return 0
    n = 0
    for src in WINSCRIPTS.iterdir():
        dst = target / src.name
        try:
            if src.is_file() and dst.exists() and dst.read_bytes() != src.read_bytes():
                shutil.copy2(src, dst)
                n += 1
        except OSError:
            log.warning("no se pudo actualizar el script %s", src.name)
    if n:
        log.info("scripts de Windows actualizados: %s (valen desde el próximo reinicio del equipo)", n)
    return n


def _loop() -> None:
    _stop.wait(20)
    while not _stop.is_set():
        try:
            run_once()
        except Exception:          # noqa: BLE001 — el reloj nunca se cae
            log.exception("médico de red falló")
        _stop.wait(INTERVAL)


def start() -> bool:
    if not enabled() or _state["thread"] is not None:
        return False
    try:
        sync_winscripts()
    except Exception:          # noqa: BLE001
        log.exception("no se pudieron copiar los scripts de Windows")
    t = threading.Thread(target=_loop, name="local-net", daemon=True)
    _state["thread"] = t
    t.start()
    return True
