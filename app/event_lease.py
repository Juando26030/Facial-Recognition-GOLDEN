"""Arrendamiento de un evento por un servidor local (Fase 6, docs/FASE_6_SERVIDOR_LOCAL.md).

Regla: un evento tiene UN solo escritor. Mientras `Event.local_node_name` esté puesto, el evento vive en ese servidor local y la nube lo muestra en SOLO LECTURA
(nada de registrar ni editar). «Pasar a internet» libera el arrendamiento (el servidor local sube antes lo pendiente). Sin tablas nuevas: son 4 columnas del evento,
así que comprobarlo no cuesta una consulta más.

Evento COMPARTIDO (0160, docs/23_EVENTO_COMPARTIDO_NUBE.md): si `Event.local_shared` está encendido, VARIOS servidores locales pueden tenerlo a la vez (dos entradas lejos entre sí).
El primero queda en `local_node_name` (el «principal», para todo lo que ya lo lee) y TODOS en `event_local_nodes`. Cada uno sube lo suyo y baja lo de los demás por la nube.
La nube sigue en solo lectura mientras quede al menos uno. Un evento NO compartido funciona exactamente como antes (no se consulta la tabla nueva).
"""
import json
import os
from datetime import timedelta

from fastapi import HTTPException

from app.timeutil import to_local, utcnow


def fmt_local(dt) -> str:
    return to_local(dt).strftime("%d/%m/%Y %I:%M %p")

# «Usará servidores locales» (21-nov-2026, pedido de Juan David): cómo se conectan los servidores del evento (2 o más en los tres casos). Solo `cloud` está construido;
# los otros dos (sin internet) se muestran como «Próximamente» y la nube los rechaza.
MODES = {"cloud": "Conectados con puente por la nube", "peer": "Un servidor se conecta a otro", "hub": "Un tercer servidor hace de puente"}
READY_MODES = ("cloud",)

LEASE_ROLES = ("coordinador", "comercial")      # además de admin/super_admin (jerarquía). F5-9 D5: almacén y contabilidad NO (no ven datos de asistentes); una cuenta coordinador+almacén sí, por ser coordinador (effective_roles)
NODE_NAME_MAX = 60


def is_leased(event) -> bool:
    return bool(getattr(event, "local_node_name", None))


def is_shared(event) -> bool:
    return bool(getattr(event, "local_shared", False))


def writers(event) -> list:
    """Nombres de los servidores locales que tienen el evento (el principal primero). Sin compartir: solo el principal (sin consultar la tabla nueva)."""
    if not is_leased(event):
        return []
    names = [event.local_node_name]
    if is_shared(event):
        names += [n.node_name for n in sorted(event.shared_nodes, key=lambda n: (n.joined_at, n.id or 0)) if n.node_name != event.local_node_name]
    return names


def is_writer(event, node_name) -> bool:
    """¿Este servidor local tiene el evento? (el principal, o uno del grupo si es compartido)."""
    if not node_name or not is_leased(event):
        return False
    if event.local_node_name == node_name:
        return True
    return is_shared(event) and any(n.node_name == node_name for n in event.shared_nodes)


def clean_node_name(raw) -> str:
    name = " ".join(str(raw or "").split())[:NODE_NAME_MAX]
    if not name:
        raise HTTPException(status_code=400, detail="Falta el nombre del servidor local")
    return name


def message(event) -> str:
    """Texto para mostrar a quien intenta editar: dónde está el evento y cuándo se subió lo último."""
    up = getattr(event, "local_last_upload_at", None)
    when = f"; última subida a la nube: {fmt_local(up)}" if up else "; aún no ha subido nada a la nube"
    return f"Este evento está en el servidor local «{event.local_node_name}»{when}. Solo se puede ver. Para editarlo aquí, pásalo a internet."


RELEASED_HERE_MSG = ("Este evento ya está en internet: lo pasaron desde otro servidor. Lo que quedó aquí se está subiendo solo; en este servidor ya no se puede registrar ni editar. "
                     "Trabájalo en la nube.")


def assert_not_released_here(event) -> None:
    """0182 (servidor local): 423 si el evento pasó a internet desde OTRO servidor (`sync_released_at`). En la nube esa columna siempre es NULL: no cambia nada."""
    if getattr(event, "sync_released_at", None) is not None:
        raise HTTPException(status_code=423, detail=RELEASED_HERE_MSG)


def assert_editable(event) -> None:
    """423 si el evento está en un servidor local (solo lectura en la nube) o, en un servidor local, si ya pasó a internet desde otro servidor (0182)."""
    assert_not_released_here(event)
    if is_leased(event):
        raise HTTPException(status_code=423, detail=message(event))


def assert_writable_by(event, staff) -> None:
    """423 si el evento está en un servidor local y quien escribe NO es ese servidor (su sincronización entra con el token del nodo: `staff.via_node_name`)."""
    assert_not_released_here(event)
    if is_leased(event) and not is_writer(event, getattr(staff, "via_node_name", None)):
        assert_editable(event)


def serialize(event) -> dict:
    leased = is_leased(event)
    return {
        "leased": leased,
        "node_name": event.local_node_name if leased else None,
        "since": event.local_since.isoformat() if leased and event.local_since else None,
        "last_upload_at": event.local_last_upload_at.isoformat() if leased and event.local_last_upload_at else None,
        "by_name": ((event.local_by.full_name or event.local_by.username) if getattr(event, "local_by", None) else None) if leased else None,
        "message": message(event) if leased else None,
        "shared": is_shared(event),
        "mode": getattr(event, "local_mode", None) or ("cloud" if is_shared(event) else None),
        "nodes": writers(event) if leased else [],
    }


def take(event, node_name: str, staff_id: int) -> None:
    if is_leased(event):
        if is_writer(event, node_name):
            return                                           # el mismo servidor lo pide otra vez: idempotente
        if not is_shared(event):
            raise HTTPException(status_code=409, detail=f"El evento ya está en el servidor local «{event.local_node_name}». Pásalo a internet antes de llevarlo a otro "
                                                        "(o márcalo como «compartido entre varios servidores locales» en la nube).")
        _join(event, node_name)                              # evento compartido: este servidor se suma al grupo
        return
    event.local_node_name = node_name
    event.local_since = utcnow()
    event.local_by_id = staff_id
    event.local_last_upload_at = None
    if is_shared(event):
        _join(event, node_name)


def _join(event, node_name: str) -> None:
    from app.models import EventLocalNode
    if not any(n.node_name == node_name for n in event.shared_nodes):
        event.shared_nodes.append(EventLocalNode(node_name=node_name, joined_at=utcnow()))


def leave(event, node_name: str) -> bool:
    """Un servidor del grupo devuelve el evento. Si quedan otros, el evento sigue en local (si se fue el principal, el siguiente pasa a serlo) y devuelve False;
    si era el último, libera el arrendamiento y devuelve True. Sin compartir: equivale a `release`."""
    if not is_shared(event):
        release(event)
        return True
    for n in [n for n in event.shared_nodes if n.node_name == node_name]:
        event.shared_nodes.remove(n)
    rest = [n.node_name for n in sorted(event.shared_nodes, key=lambda n: (n.joined_at, n.id or 0))]
    if event.local_node_name == node_name or event.local_node_name not in rest:
        if not rest:
            release(event)
            return True
        event.local_node_name = rest[0]
    return False


def mark_uploaded(event) -> None:
    if not is_leased(event):
        raise HTTPException(status_code=409, detail="El evento no está en un servidor local")
    event.local_last_upload_at = utcnow()


def release(event) -> None:
    event.local_node_name = None
    event.local_since = None
    event.local_by_id = None
    if is_shared(event):
        event.shared_nodes.clear()


# ------------------------------------------------------------------------------------------------ 0182: a prueba de fallas (docs/23 § «4-dic-2026: a prueba de fallas»)
STATUS_ORDER = {"creado": 0, "en_proceso": 1, "finalizado": 2}


def status_forward(current, new) -> bool:
    """¿`new` va DESPUÉS de `current` (creado → en proceso → finalizado)? La sincronización solo avanza el estado; reabrir es a mano."""
    return new in STATUS_ORDER and STATUS_ORDER[new] > STATUS_ORDER.get(current, -1)


def _env_int(name: str, default: int, low: int) -> int:
    try:
        return max(low, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def report_fresh_minutes() -> int:
    """Un reporte de un servidor «cuenta» si tiene a lo sumo estos minutos (SHARED_REPORT_FRESH_MINUTES, 5 por defecto)."""
    return _env_int("SHARED_REPORT_FRESH_MINUTES", 5, 1)


def late_upload_days() -> int:
    """Días que un servidor que quedó fuera puede seguir subiendo lo suyo (LATE_UPLOAD_DAYS, 7 por defecto). Se lee igual en la nube y en el servidor local."""
    return _env_int("LATE_UPLOAD_DAYS", 7, 1)


def apply_node_status(db, event, status, manual: bool) -> bool:
    """Pieza 2 (nube): un servidor del grupo reporta el estado de su copia. Solo un cambio hecho ALLÁ a mano (`manual`) mueve la nube, y solo hacia adelante.
    El estado configurable pasa al primero activo de ese tipo (igual que al cambiar el estado sin elegir uno). True si cambió."""
    if not manual or status == event.status or not status_forward(event.status, status):
        return False
    from app import event_rules
    event.status = status
    st = event_rules.default_state(db, status)
    if st is not None:
        event.state_id = st.id
    return True


def _node_row(event, node_name):
    return next((n for n in event.shared_nodes if n.node_name == node_name), None) if is_shared(event) else None


def note_report(event, node_name, pending, now=None) -> None:
    """Pieza 3 (nube): el servidor reportó en su sincronización cuántos cambios tiene sin subir. Solo eventos compartidos (cada servidor tiene su fila)."""
    row = _node_row(event, node_name)
    if row is None:
        return
    now = now or utcnow()
    row.last_seen_at = now
    if isinstance(pending, int) and pending >= 0:
        row.pending_count, row.pending_reported_at = pending, now


def node_states(event, caller=None, now=None) -> list:
    """Pieza 3: el estado de cada servidor que tiene el evento, para decidir si se puede pasar TODO a internet sin perder nada.
    `ok` = reportó hace poco (≤ report_fresh_minutes) con 0 pendientes. Sin compartir hay un solo servidor y su «reporte» es la última subida completa (siempre con 0 pendientes)."""
    if not is_leased(event):
        return []
    now = now or utcnow()
    fresh = timedelta(minutes=report_fresh_minutes())

    def row(name, at, pending, last_seen=None):
        recent = at is not None and now - at <= fresh
        mins = int((now - at).total_seconds() // 60) if at is not None else None
        seen = last_seen or at
        return {"name": name, "principal": name == event.local_node_name, "is_caller": bool(caller) and name == caller,
                "last_report_at": at.isoformat() if at else None, "last_seen_at": seen.isoformat() if seen else None, "minutes_ago": mins,
                "pending": pending, "recent": recent, "ok": recent and pending == 0}
    if not is_shared(event):
        at = event.local_last_upload_at
        return [row(event.local_node_name, at, 0 if at else None)]
    nodes = sorted(event.shared_nodes, key=lambda n: (n.joined_at, n.id or 0))
    return [row(n.node_name, n.pending_reported_at, n.pending_count, n.last_seen_at) for n in nodes]


def left_out(event) -> list:
    try:
        data = json.loads(getattr(event, "local_left_out_json", None) or "{}")
    except ValueError:
        return []
    nodes = data.get("nodes") if isinstance(data, dict) else None
    return [n for n in (nodes or []) if isinstance(n, dict) and n.get("node")]


def _left_at(entry):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(entry.get("left_at")))
    except (TypeError, ValueError):
        return None


def was_left_out(event, node_name) -> bool:
    """¿Este servidor quedó fuera cuando el evento pasó entero a internet (en cualquier momento)?"""
    return bool(node_name) and any(n["node"] == node_name for n in left_out(event))


def late_allowed(event, node_name, now=None) -> bool:
    """Pieza 4 (nube): un servidor que quedó fuera puede seguir SUBIENDO lo suyo (subida tardía) durante late_upload_days() días, por las mismas rutas y reglas de siempre."""
    if not node_name:
        return False
    now = now or utcnow()
    limit = timedelta(days=late_upload_days())
    for n in left_out(event):
        at = _left_at(n)
        if n["node"] == node_name and at is not None and now - at <= limit:
            return True
    return False


def release_all(event, caller=None, now=None) -> list:
    """Pieza 3: el evento ENTERO vuelve a internet (todos los servidores a la vez). Antes de soltar, guarda en el evento quiénes quedaron fuera (todos menos `caller`) y cómo estaban,
    para la subida tardía (Pieza 4). Devuelve el estado de cada servidor en ese momento (para la auditoría)."""
    now = now or utcnow()
    states = node_states(event, caller, now)
    keep = [n for n in left_out(event) if not any(n["node"] == s["name"] for s in states) and _left_at(n) is not None
            and now - _left_at(n) <= timedelta(days=late_upload_days())]          # alguien que había quedado fuera antes y sigue en plazo: se conserva
    new = [{"node": s["name"], "pending": s["pending"], "reported_at": s["last_report_at"], "ok": s["ok"], "left_at": now.isoformat()} for s in states if not s["is_caller"]]
    if new or keep:
        event.local_left_out_json = json.dumps({"nodes": keep + new}, ensure_ascii=False)
        if new:
            event.local_left_out_at = now
    release(event)
    return states


def states_summary(states) -> str:
    """Texto corto para la auditoría (solo nombres de servidores, sin datos de personas)."""
    parts = []
    for s in states:
        when = "sin reporte" if s["minutes_ago"] is None else f"reporte hace {s['minutes_ago']} min"
        pend = "?" if s["pending"] is None else s["pending"]
        parts.append(f"{s['name']}: {pend} pendientes, {when} {'✓' if s['ok'] or s['is_caller'] else '⚠'}")
    return "; ".join(parts)
