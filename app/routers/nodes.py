"""Servidores locales vistos desde la NUBE (Fase 6): crear/revocar su token (admin) y recibir lo que suben (con el token del nodo).

Lo que sube un nodo reutiliza la lógica idempotente que ya existe (`access-logs/sync`, `outbox/sync`: cada registro trae su identificador único, repetir un lote nunca duplica). El nodo
solo puede escribir en eventos que la nube tiene ARRENDADOS a su nombre (`Event.local_node_name`). Nada de datos personales en logs.
"""
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import event_lease, node_auth, node_extra, person_space, server_keys, versioning
from app.auth import require_role
from app.tenant_scope import staff_tenant_enforced
from app.database import get_db
from app.models import AuditAction, Event, EventLocalNode, LocalNode, LocalServerKey, PersonChange, PrintLog, StaffUser, User
from app.routers import api
from app.timeutil import utcnow

log = logging.getLogger("golden.nodes")
router = APIRouter()
ADMIN = require_role("admin")


# ------------------------------------------------------------------------------------------------ administración (sesión de admin / super_admin)
def _row(n: LocalNode) -> dict:
    return {"id": n.id, "name": n.name, "created_at": n.created_at.isoformat() if n.created_at else None, "revoked": n.revoked_at is not None,
            "last_seen_at": n.last_seen_at.isoformat() if n.last_seen_at else None, "last_version": n.last_version,
            "created_by_name": (n.created_by.full_name or n.created_by.username) if n.created_by else None, "tenant_id": n.tenant_id}


@router.get("/nodes")
def list_nodes(db: Session = Depends(get_db), staff: StaffUser = Depends(ADMIN)):
    q = db.query(LocalNode)
    if staff_tenant_enforced(staff):          # 23-nov-2026 (Fase 4): una cuenta de otra empresa solo ve los servidores de su cliente
        q = q.filter(LocalNode.tenant_id == staff.tenant_id)
    return {"nodes": [_row(n) for n in q.order_by(LocalNode.created_at.desc(), LocalNode.id.desc()).all()]}


@router.post("/nodes")
def create_node(data: dict, db: Session = Depends(get_db), staff: StaffUser = Depends(ADMIN)):
    """Crea un servidor local y devuelve su token UNA sola vez (después solo queda el hash): se pega en la configuración del servidor local."""
    name = event_lease.clean_node_name((data or {}).get("name"))
    if db.query(LocalNode).filter(LocalNode.name == name).first():
        raise HTTPException(status_code=409, detail="Ya existe un servidor local con ese nombre")
    token, digest = node_auth.generate_token()
    node = LocalNode(name=name, token_hash=digest, created_by_id=staff.id)
    db.add(node)
    db.flush()
    db.add(AuditAction(actor_id=staff.id, actor_role=staff.role, action="node_create", entity="local_node", entity_id=str(node.id), entity_name=name, detail="Servidor local creado"))
    db.commit()
    return {**_row(node), "token": token, "notice": "Guarda este token ahora: no se vuelve a mostrar."}


ENROLL_ROLES = node_auth.ENROLL_ROLES          # una sola lista: quien puede vincular es quien puede subir (app/node_auth.py)


@router.post("/node/enroll")
def enroll_node(data: dict, request: Request, db: Session = Depends(get_db)):
    """Vinculación del servidor local la PRIMERA vez: una cuenta de producción con rol de coordinación en adelante entrega usuario y contraseña y recibe el token del nodo
    (se devuelve una sola vez; en la nube solo queda el hash). Mismos límites y bloqueo que el login; nunca dice cuál de los dos datos falló."""
    from app import security
    from app.auth import effective_roles, verify_password
    username = str((data or {}).get("username") or "").strip()[:150]
    password = str((data or {}).get("password") or "")[:200]
    ip = security.limit_ip(request)
    if security.login_minutes_locked(db, username, ip):
        raise HTTPException(status_code=429, detail="Demasiados intentos fallidos. Espera unos minutos.")
    staff = db.query(StaffUser).filter(StaffUser.username == username, StaffUser.is_active == True).first() if username else None   # noqa: E712
    security.record_event(db, "login_fail", username or "-", ip)
    if staff is None or staff.event_only or not verify_password(password, staff.password_hash) or not (effective_roles(staff) & set(ENROLL_ROLES)):
        db.commit()
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos, o la cuenta no puede vincular un servidor local")
    security.clear_events(db, "login_fail", username)
    # Llave de producto (20-nov-2026): sin una llave reclamada por el instalador de ESTA instalación no se vincula ningún servidor.
    code = server_keys.normalize((data or {}).get("key"))
    inst = server_keys.clean_install_id((data or {}).get("installation_id"))
    if not code:
        db.commit()
        raise HTTPException(status_code=400, detail="Falta la llave de producto del servidor. Instálalo con el instalador y su llave (te la da un administrador).")
    key = db.query(LocalServerKey).filter(LocalServerKey.code == code).with_for_update().first()
    if key is None:
        db.commit()
        raise HTTPException(status_code=404, detail=server_keys.MSG["unknown"])
    ok, _why, msg = server_keys.check_activate(key, inst or "", utcnow())
    if not ok:
        db.commit()
        raise HTTPException(status_code=403, detail=msg)
    base = event_lease.clean_node_name((data or {}).get("name") or key.label or "Servidor local")
    name, n = base, 1
    while db.query(LocalNode).filter(LocalNode.name == name).first():          # cada instalación es un nodo propio: nunca pisa a otro
        n += 1
        name = f"{base[:50]} ({n})"
    token, digest = node_auth.generate_token()
    node = LocalNode(name=name, token_hash=digest, created_by_id=staff.id, tenant_id=key.tenant_id)          # 0163: hereda el cliente de su llave (None = sin restricción)
    db.add(node)
    db.flush()
    key.activated_at, key.node_id = utcnow(), node.id
    db.add(AuditAction(actor_id=staff.id, actor_role=staff.role, action="node_enroll", entity="local_node", entity_id=str(node.id), entity_name=name, detail=f"Servidor local vinculado con su cuenta (llave {key.code})"))
    db.commit()
    return {"token": token, "name": name, "server_id": key.code}


@router.post("/nodes/{node_id}/revoke")
def revoke_node(node_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ADMIN)):
    node = db.get(LocalNode, node_id)
    if node is None or (staff_tenant_enforced(staff) and node.tenant_id != staff.tenant_id):          # 23-nov (E3): una cuenta de otra empresa no revoca servidores ajenos
        raise HTTPException(status_code=404, detail="Servidor local no encontrado")
    if node.revoked_at is None:
        node.revoked_at = utcnow()
        db.add(AuditAction(actor_id=staff.id, actor_role=staff.role, action="node_revoke", entity="local_node", entity_id=str(node.id), entity_name=node.name, detail="Token revocado"))
        db.commit()
    return _row(node)


# ------------------------------------------------------------------------------------------------ lo que usa el servidor local (token de nodo)
def _leased_event(db: Session, event_id: int, node: LocalNode, lock: bool = False, late_ok: bool = False) -> Event:
    """El evento, si este servidor lo tiene. 0182 (Pieza 4): con `late_ok` (rutas de SUBIDA) también si quedó fuera cuando el evento pasó entero a internet y sigue en plazo
    (LATE_UPLOAD_DAYS): «subida tardía», con las mismas reglas de fusión de siempre. Marca `event.late_upload = True` (atributo de paso, no se guarda).
    Fuera de plazo: 409 con X-Node-Code «released_expired»; nunca fue del grupo: el 409 de siempre."""
    q = db.query(Event).filter(Event.id == event_id)
    event = (q.with_for_update() if lock else q).first()          # F5-9 A-06: liberar con la fila bloqueada
    if event is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado")
    from app.routers.node_api import node_tenant_allows
    if not node_tenant_allows(getattr(node, "tenant_id", None), event.tenant_id):          # 0163: servidor con cliente fijo: nada de eventos de otro cliente (aunque un arriendo viejo lo nombre)
        raise HTTPException(status_code=404, detail="Evento no encontrado")
    event.late_upload = False
    if not event_lease.is_writer(event, node.name):          # el que lo tiene (o uno del grupo, si el evento es compartido: 0160)
        late_check(event, node.name, late_ok)
    return event


def late_check(event: Event, node_name: str, late_ok: bool) -> None:
    """Este servidor NO tiene el evento: ¿es una subida tardía permitida? Si no, el 409 que corresponde."""
    from app.routers.node_api import RELEASED_CODE, released_error
    if event_lease.late_allowed(event, node_name):
        if late_ok:
            event.late_upload = True
            return
        released_error(event, node_name)                     # quedó fuera y sigue en plazo, pero esto no es una subida (liberar, ver servidores…): «ya pasó a internet»
    if event_lease.was_left_out(event, node_name):
        raise HTTPException(status_code=409, headers={"X-Node-Code": RELEASED_CODE + "_expired"},
                            detail=f"Este evento pasó a internet desde otro servidor hace más de {event_lease.late_upload_days()} días: la nube ya no recibe lo que quedó aquí. "
                                   "La copia completa sigue en este servidor; avisa a soporte.")
    raise HTTPException(status_code=409, detail="Este evento no está asignado a este servidor local")


def _upload_staff(db: Session, node: LocalNode, event: Event) -> StaffUser:
    """La cuenta con la que sube este servidor. Si NO es de administración (coordinador/comercial, 04 #5), solo sube datos de un evento que esa cuenta puede ver
    (`get_event_for_staff`: cliente + pertenencia). Admin/super_admin, como siempre."""
    staff = node_auth.node_staff(db, node, via=True)
    if staff.role not in ("admin", "super_admin"):
        from app.auth import get_event_for_staff
        get_event_for_staff(event.id, db, staff)
    return staff


@router.get("/node/ping")
def node_ping(request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """El servidor local pregunta si la nube lo acepta: versión de la nube y si la suya es compatible. Además (0160) los eventos COMPARTIDOS que tiene: así un servidor que ya tenía el
    evento se entera (en su siguiente ciclo) de que ahora es compartido y empieza a bajar lo de los demás. Una lectura liviana más (índice por evento)."""
    ok, msg = node_auth.schema_compatible(request.headers.get("X-Node-Schema"))
    shared = [eid for (eid,) in db.query(Event.id).join(EventLocalNode, EventLocalNode.event_id == Event.id).filter(Event.local_shared.is_(True), EventLocalNode.node_name == node.name)]
    # 0182 (Pieza 4): eventos que pasaron ENTEROS a internet dejando fuera a este servidor (en plazo de subida tardía): así se entera aunque no sea compartido.
    since = utcnow() - timedelta(days=event_lease.late_upload_days())
    released = [e.id for e in db.query(Event).filter(Event.local_left_out_at.isnot(None), Event.local_left_out_at >= since)
                if not event_lease.is_writer(e, node.name) and event_lease.late_allowed(e, node.name)]
    return {"ok": True, "node": node.name, "cloud": versioning.local_version(), "compatible": ok, "message": msg, "shared_events": shared, "released_events": released}


@router.post("/node/events/{event_id}/access-logs")
def node_access_logs(event_id: int, body: dict, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    node_auth.require_compatible(request)
    _leased_event(db, event_id, node, late_ok=True)
    return api.sync_access_logs(event_id, body, db, node_auth.node_staff(db, node, via=True))


@router.post("/node/events/{event_id}/outbox")
def node_outbox(event_id: int, body: dict, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    node_auth.require_compatible(request)
    _leased_event(db, event_id, node, late_ok=True)
    return api.outbox_sync(event_id, body, db, node_auth.node_staff(db, node, via=True))


def _when(value):
    try:
        d = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return d.replace(tzinfo=None) if d.tzinfo is None else d.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None)


@router.post("/node/events/{event_id}/records")
def node_records(event_id: int, body: dict, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """Historial hecho en el servidor local: impresiones de escarapela (`print_logs`) y cambios de personas (`person_changes`). Desde 0160 el cambio también se APLICA: «No registrado» borra los
    registros de la persona hechos hasta ese momento y la fecha de nacimiento se pone (app/node_extra.py). Idempotente por llave natural (persona + momento + tipo): repetir un lote no duplica. Si la persona no existe en la nube, el registro se da por recibido sin guardarlo."""
    node_auth.require_compatible(request)
    event = _leased_event(db, event_id, node, late_ok=True)
    staff = _upload_staff(db, node, event)
    prints, changes = (body or {}).get("print_logs") or [], (body or {}).get("person_changes") or []
    if len(prints) + len(changes) > 1000:
        raise HTTPException(status_code=413, detail="Lote demasiado grande")
    known: dict = {}

    def exists(uid):
        if uid not in known:
            known[uid] = db.query(User.id).filter(User.id == uid, User.tenant_id == event.tenant_id, User.space_key == person_space.space_of(event)).first() is not None          # 0188: en el espacio del evento de la nube
        return known[uid]

    saved_p = saved_c = 0
    stats = {"rejected": 0}
    for r in prints:
        uid, at = str(r.get("cedula") or ""), _when(r.get("printed_at"))
        kind = "pre" if r.get("kind") == "pre" else "normal"
        if not uid or at is None or not exists(uid):
            continue
        if db.query(PrintLog.id).filter(PrintLog.event_id == event.id, PrintLog.user_id == uid, PrintLog.printed_at == at, PrintLog.kind == kind).first():
            continue
        db.add(PrintLog(tenant_id=event.tenant_id, user_id=uid, event_id=event.id, printed_at=at, printed_by_staff_id=staff.id, kind=kind))
        saved_p += 1
    for r in changes:
        uid, at = (str(r.get("cedula")) if r.get("cedula") else None), _when(r.get("at"))
        kind = str(r.get("kind") or "")[:24]
        if not kind or at is None:
            continue
        if uid and not exists(uid):
            if db.query(User.id).filter(User.id == uid, User.tenant_id == event.tenant_id).first() is not None:
                stats["rejected"] += 1          # 0188: la cédula es de OTRO espacio del cliente (otro evento): rechazada y contada, como antes (04 #4); si no existe en ninguno, recibida sin guardar
            continue
        q = db.query(PersonChange.id).filter(PersonChange.event_id == event.id, PersonChange.kind == kind, PersonChange.at == at, PersonChange.new_value == (r.get("new_value") or None))
        q = q.filter(PersonChange.user_id == uid) if uid else q.filter(PersonChange.user_id.is_(None))
        if q.first():
            continue
        db.add(PersonChange(tenant_id=event.tenant_id, event_id=event.id, user_id=uid, staff_user_id=staff.id, kind=kind, at=at,
                            old_value=(r.get("old_value") or None), new_value=(r.get("new_value") or None), detail=(str(r.get("detail"))[:200] if r.get("detail") else None)))
        node_extra.apply_person_change_effect(db, event, kind, uid, at, r.get("new_value") or None, attendee_only=True, stats=stats)          # 0160: «deshacer registro» y fecha de nacimiento también se APLICAN (antes solo historial)
        saved_c += 1
    db.commit()
    return {"ok": True, "saved": {"print_logs": saved_p, "person_changes": saved_c}, "rejected": stats["rejected"]}


@router.post("/node/events/{event_id}/extra")
def node_extra_upload(event_id: int, body: dict, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """0160: lo que antes se quedaba en el servidor local: ediciones de datos de personas, movimientos de áreas, entregas de inventario, turnos (y su estado) y llamados.
    Idempotente por llave natural (repetir un lote no duplica). Ver app/node_extra.py."""
    node_auth.require_compatible(request)
    event = _leased_event(db, event_id, node, late_ok=True)
    _upload_staff(db, node, event)
    if node_extra.count(body) > 2000:
        raise HTTPException(status_code=413, detail="Lote demasiado grande")
    saved = node_extra.apply_all(db, event, body)
    db.commit()
    if saved.get("rejected"):
        log.warning("node_extra event=%s node=%s rejected=%s (personas que no son asistentes del evento)", event.id, node.id, saved["rejected"])
    return {"ok": True, "saved": saved, "rejected": saved.get("rejected", 0)}


def _store_backup(event_id: int, node_name: str, data: bytes, file_key: str = "", node_tenant=None) -> dict:
    from app import local_backup
    from app.database import SessionLocal
    from app.storage import get_storage, normalize_key
    with SessionLocal() as db:
        event = db.get(Event, event_id)
        if event is None or (node_tenant and event.tenant_id != node_tenant):          # 0163: servidor con cliente fijo
            raise HTTPException(status_code=404, detail="Evento no encontrado")
        if not event_lease.is_writer(event, node_name):
            late_check(event, node_name, True)          # 0182: la copia completa también sube como subida tardía
        folder = local_backup.prefix(event.tenant_id, event.id, node_name)
        st = get_storage()
        if file_key:
            key = folder + "files/" + normalize_key(file_key)
            st.put(key, data)
            return {"ok": True}
        key = folder + utcnow().strftime("%Y%m%dT%H%M%SZ") + ".json.gz"
        st.put(key, data)
        local_backup.prune(st, folder)
        db.add(AuditAction(actor_role="nodo", action="local_backup", entity="event", entity_id=str(event.id), entity_name=event.name, detail=f"Copia completa desde «{node_name}» ({len(data)} bytes)"))
        db.commit()
    log.info("local_backup event=%s bytes=%s", event_id, len(data))
    return {"ok": True}


@router.post("/node/events/{event_id}/backup")
async def node_backup(event_id: int, request: Request, node: LocalNode = Depends(node_auth.require_node)):
    """0160: COPIA COMPLETA del evento tal como está en el servidor local (gzip de JSON, app/local_backup.py). Se guarda en el almacenamiento privado (últimas 20 por servidor).
    Async solo para leer el cuerpo crudo (como el webhook de pagos); el trabajo va en un hilo."""
    from starlette.concurrency import run_in_threadpool
    from app import local_backup
    node_auth.require_compatible(request)
    data = await request.body()
    if len(data) > local_backup.MAX_BACKUP_BYTES:
        raise HTTPException(status_code=413, detail="Copia demasiado grande")
    if data[:2] != b"\x1f\x8b":
        raise HTTPException(status_code=400, detail="Copia vacía o dañada")
    return await run_in_threadpool(_store_backup, event_id, node.name, data, "", node.tenant_id)


@router.post("/node/events/{event_id}/backup-file")
async def node_backup_file(event_id: int, request: Request, key: str, node: LocalNode = Depends(node_auth.require_node)):
    """0160: un ARCHIVO del evento (documento, evidencia, foto…) que nombra la copia completa. Se guarda junto a ella, una vez."""
    from starlette.concurrency import run_in_threadpool
    from app import local_backup
    node_auth.require_compatible(request)
    if not key or ".." in key or len(key) > 500:
        raise HTTPException(status_code=400, detail="Archivo no válido")
    data = await request.body()
    if len(data) > local_backup.MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="Archivo demasiado grande")
    return await run_in_threadpool(_store_backup, event_id, node.name, data, key, node.tenant_id)


@router.post("/node/events/{event_id}/uploaded")
def node_uploaded(event_id: int, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """El nodo avisa que terminó una subida completa: solo actualiza «última subida» (la que ve el equipo en la nube)."""
    node_auth.require_compatible(request)
    event = _leased_event(db, event_id, node, late_ok=True)
    if event.late_upload:
        return {**event_lease.serialize(event), "released": True}          # 0182: subida tardía terminada; el evento ya está en internet (nada que marcar)
    event_lease.mark_uploaded(event)
    db.commit()
    return event_lease.serialize(event)


@router.post("/node/events/{event_id}/release")
def node_release(event_id: int, body: dict, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """«Pasar a internet»: el nodo ya subió TODO (`pending` = 0 que él mismo contó tras la última confirmación) y la nube libera el evento. Con pendientes no se libera."""
    node_auth.require_compatible(request)
    event = _leased_event(db, event_id, node, lock=True)
    pending = (body or {}).get("pending")
    if not isinstance(pending, int) or pending != 0:
        raise HTTPException(status_code=409, detail="Todavía hay datos pendientes de subir: no se puede pasar a internet")
    event_lease.mark_uploaded(event)
    released = event_lease.leave(event, node.name)          # compartido: solo sale ESTE servidor; el evento vuelve a internet cuando sale el último (0160)
    detail = (f"Volvió a internet desde el servidor local «{node.name}» (sincronizado)" if released
              else f"El servidor local «{node.name}» devolvió su parte (sincronizado); el evento sigue en: {', '.join(event_lease.writers(event))}")
    db.add(AuditAction(actor_id=node.created_by_id, actor_role="nodo", action="lease_release", entity="event", entity_id=str(event.id), entity_name=event.name, detail=detail[:500]))
    db.commit()
    log.info("node_release event=%s node=%s", event.id, node.id)
    return event_lease.serialize(event)


# ------------------------------------------------------------------------------------------------ 0182: «Pasar todo el evento a internet» desde UN servidor (docs/23 § 4-dic-2026)
CONFIRM_WORD = "PASAR"


def confirm_ok(body) -> bool:
    """¿Escribió PASAR? (mayúsculas, tildes y espacios de más no cuentan, como en las demás confirmaciones «con palabra»)."""
    import unicodedata
    raw = str((body or {}).get("confirm") or "")
    norm = "".join(c for c in unicodedata.normalize("NFD", raw) if unicodedata.category(c) != "Mn")
    return " ".join(norm.split()).upper() == CONFIRM_WORD


def nodes_payload(event: Event, caller=None) -> dict:
    states = event_lease.node_states(event, caller)
    return {"shared": event_lease.is_shared(event), "leased": event_lease.is_leased(event), "fresh_minutes": event_lease.report_fresh_minutes(),
            "nodes": states, "needs_word": any(not (s["ok"] or s["is_caller"]) for s in states), "word": CONFIRM_WORD}


@router.get("/node/events/{event_id}/nodes")
def node_nodes(event_id: int, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """Estado de cada servidor del evento (último reporte, pendientes, si es el que pregunta): lo que muestra la ventana «Pasar a internet» del servidor local."""
    node_auth.require_compatible(request)
    event = _leased_event(db, event_id, node)
    return nodes_payload(event, node.name)


@router.post("/node/events/{event_id}/release-all")
def node_release_all(event_id: int, body: dict, request: Request, db: Session = Depends(get_db), node: LocalNode = Depends(node_auth.require_node)):
    """«Pasar todo el evento a internet» desde UN servidor del grupo: el evento entero vuelve a la nube. El que llama debe estar al día (`pending` = 0, como en /release).
    Si algún OTRO servidor no reportó hace poco (≤ SHARED_REPORT_FRESH_MINUTES) con 0 pendientes, hace falta {"confirm": "PASAR"}. Los que quedan fuera pueden seguir subiendo lo suyo
    LATE_UPLOAD_DAYS días (subida tardía). Queda en la auditoría quién, cuándo y cómo estaba cada servidor."""
    node_auth.require_compatible(request)
    event = _leased_event(db, event_id, node, lock=True)
    pending = (body or {}).get("pending")
    if not isinstance(pending, int) or pending != 0:
        raise HTTPException(status_code=409, detail="Todavía hay datos pendientes de subir en este servidor: no se puede pasar a internet")
    event_lease.note_report(event, node.name, 0)
    event_lease.mark_uploaded(event)
    info = nodes_payload(event, node.name)
    word = confirm_ok(body)
    if info["needs_word"] and not word:
        raise HTTPException(status_code=409, detail="Hay servidores que no han reportado hace poco o tienen datos sin subir. Para pasar todo el evento a internet de todas formas, "
                                                    "escribe PASAR (lo que tengan sin subir llegará cuando vuelvan a tener internet).")
    states = event_lease.release_all(event, node.name)
    detail = (f"Todo el evento volvió a internet desde el servidor local «{node.name}»{' (confirmado con PASAR)' if info['needs_word'] else ''}. "
              f"Servidores: {event_lease.states_summary(states)}")
    db.add(AuditAction(actor_id=node.created_by_id, actor_role="nodo", action="lease_release_all", entity="event", entity_id=str(event.id), entity_name=event.name, detail=detail[:500]))
    db.commit()
    log.info("node_release_all event=%s node=%s nodes=%s", event.id, node.id, len(states))
    return {**event_lease.serialize(event), "nodes": states}
