"""Configuración del evento compartida entre servidores locales (1-dic-2026, pedido de Juan David: «las configuraciones también se sincronicen, los parámetros del evento y todo lo
que se puede hacer en el kiosco, para que los dos servidores estén manejando el evento unificado»). Complementa a app/peer_changes.py (que mueve PERSONAS y lo que les pasa).

Qué viaja, por SECCIÓN (cada una se manda entera cuando cambia; gana el último cambio de esa sección):
    evento       columnas de configuración de la fila del evento (Parámetros, Editar evento, categorías, impresión, código, formulario de persona, turnos…). NUNCA: identidad
                 (id, cliente, código), estado, personal asignado, archivo/finalización, facturación, datos legales del precálculo ni la contabilidad de la sincronización.
    campos       Parámetros › Campos (event_field_configs, por `field_key`).
    zonas        Control de zonas: zonas y subcategorías (por nombre y grupo; las que desaparecen se ARCHIVAN, nunca se borran: tienen movimientos).
    inventario   ítems del inventario del evento (igual que zonas).
    escarapelas  plantillas de escarapela y certificado (por tipo + categoría + nombre), con sus imágenes (hasta MAX_ASSET_BYTES por envío).

Cómo (camino «nube como puente», el único que existe; docs/23_EVENTO_COMPARTIDO_NUBE.md):
  - Nube: `events.config_sync_json` = {"v": {sección: versión}, "h": {sección: huella}}. Cada consulta recalcula la huella: si alguien cambió la configuración directamente en la nube,
    la versión sube sola. `push` aplica lo que manda un servidor y sube la versión; `pull` devuelve lo que tenga versión mayor que la que el servidor ya conoce.
  - Servidor local: el mismo campo guarda la versión conocida y la huella de lo que tenía al sincronizar. Si la huella actual es distinta, hubo un cambio aquí y se SUBE; después se BAJA lo
    nuevo de los demás. La primera vez (sin línea base) solo se BAJA: un servidor con la configuración vieja nunca pisa la de la nube.
  - Las huellas no usan ids (cada base tiene los suyos): solo nombres y valores, así la misma configuración da la misma huella en todas partes.
Nada de datos personales: es solo configuración. En los logs, solo nombres de sección."""
import base64
import hashlib
import json
import logging
from datetime import date, datetime, time
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models import BadgeTemplate, Event, EventArea, EventFieldConfig, InventoryItem
from app.timeutil import utcnow

log = logging.getLogger("golden.config_sync")
SECTIONS = ("evento", "campos", "zonas", "inventario", "escarapelas")
MAX_ASSET_BYTES = 8 * 1024 * 1024
EVENT_EXCLUDE = frozenset({
    "id", "tenant_id", "event_code", "status", "state_id", "event_type_id", "super_event_id", "created_at", "created_by_id",
    "coordinator_staff_id", "commercial_staff_id", "accounting_staff_id", "inventory_staff_id", "certificates_token", "accept_mail_run", "biometrics_locked", "roster_uploaded", "faces_version",
    "archived_at", "archived_by_id", "data_archived_at", "finalized_at", "biometrics_purged_at", "report_pdf_path", "report_uploaded_at", "logo_path",
    "billed_at", "billed_by_id", "final_db_key", "final_db_name", "final_db_uploaded_at", "final_db_uploaded_by_id", "public_slug",
    "precalculo_garantia", "precalculo_autorizado", "precalculo_anexo_ref", "precalculo_anexo_fecha",
    "local_node_name", "local_since", "local_by_id", "local_last_upload_at", "local_mode", "local_shared", "peer_cursor", "cloud_event_id", "config_sync_json",
})
ROW_EXCLUDE = frozenset({"id", "event_id", "tenant_id", "created_at", "updated_at", "archived_by_id", "parent_id", "imported_from_saved_template_id"})


# ------------------------------------------------------------------------------------------------ valores
def _ser(v):
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def _parse(col, v):
    if v is None:
        return None
    t = col.type
    try:
        if isinstance(t, sa.DateTime):
            return datetime.fromisoformat(v) if isinstance(v, str) else v
        if isinstance(t, sa.Date):
            return date.fromisoformat(v[:10]) if isinstance(v, str) else v
        if isinstance(t, sa.Time):
            return time.fromisoformat(v) if isinstance(v, str) else v
        if isinstance(t, sa.Boolean):
            return bool(v)
        if isinstance(t, sa.Integer):
            return int(v)
        if isinstance(t, sa.Float):
            return float(v)
        if isinstance(t, sa.Numeric):
            return Decimal(str(v))
    except (TypeError, ValueError):
        return None
    return v


def _cols(model, exclude) -> list:
    return [c for c in model.__table__.columns if c.name not in exclude and not (model is Event and c.name.startswith(("sync_", "local_")))]          # la contabilidad de la sincronización es de cada base


def _row(obj, cols) -> dict:
    return {c.name: _ser(getattr(obj, c.name)) for c in cols}


def digest(data) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:32]


def load_state(event) -> dict:
    try:
        raw = json.loads(event.config_sync_json or "{}")
    except (TypeError, ValueError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    return {"v": {k: int(x) for k, x in (raw.get("v") or {}).items() if k in SECTIONS and str(x).lstrip("-").isdigit()},
            "h": {k: str(x) for k, x in (raw.get("h") or {}).items() if k in SECTIONS}}


def save_state(event, state: dict) -> None:
    event.config_sync_json = json.dumps({"v": state.get("v") or {}, "h": state.get("h") or {}}, sort_keys=True)


# ------------------------------------------------------------------------------------------------ foto de la configuración (sin ids)
def _tree(db: Session, model, event) -> list:
    rows = db.query(model).filter(model.event_id == event.id).order_by(model.id).all()
    names = {r.id: r.name for r in rows}
    cols = _cols(model, ROW_EXCLUDE | {"archived_at"})
    out = [{**_row(r, cols), "parent": names.get(r.parent_id), "archived": r.archived_at is not None} for r in rows]
    return sorted(out, key=lambda d: (d["parent"] is not None, d["parent"] or "", d["name"]))


def snapshot(db: Session, event) -> dict:
    ev = {c.name: _ser(getattr(event, c.name)) for c in _cols(Event, EVENT_EXCLUDE)}
    fcols = _cols(EventFieldConfig, ROW_EXCLUDE)
    fields = sorted((_row(r, fcols) for r in db.query(EventFieldConfig).filter(EventFieldConfig.event_id == event.id)), key=lambda d: d["field_key"])
    bcols = _cols(BadgeTemplate, ROW_EXCLUDE)
    badges = sorted((_row(r, bcols) for r in db.query(BadgeTemplate).filter(BadgeTemplate.event_id == event.id)), key=lambda d: (d.get("kind") or "", d.get("category") or "", d.get("name") or ""))
    return {"evento": ev, "campos": fields, "zonas": _tree(db, EventArea, event), "inventario": _tree(db, InventoryItem, event), "escarapelas": badges}


# ------------------------------------------------------------------------------------------------ aplicar una sección
def _apply_event(event, data: dict) -> None:
    for c in _cols(Event, EVENT_EXCLUDE):
        if c.name in data:
            setattr(event, c.name, _parse(c, data[c.name]))


def _apply_fields(db: Session, event, rows: list) -> None:
    cols = _cols(EventFieldConfig, ROW_EXCLUDE | {"field_key"})
    have = {r.field_key: r for r in db.query(EventFieldConfig).filter(EventFieldConfig.event_id == event.id)}
    keep = set()
    for d in rows:
        key = d.get("field_key")
        if not key:
            continue
        keep.add(key)
        r = have.get(key)
        if r is None:
            r = EventFieldConfig(event_id=event.id, field_key=key)
            db.add(r)
        for c in cols:
            if c.name in d:
                setattr(r, c.name, _parse(c, d[c.name]))
    for key, r in have.items():          # un campo que el otro servidor quitó de Parámetros: se quita su configuración (los datos de las personas no se tocan aquí)
        if key not in keep:
            db.delete(r)


def _apply_tree(db: Session, model, event, rows: list) -> None:
    cols = _cols(model, ROW_EXCLUDE | {"archived_at", "name"})
    have = db.query(model).filter(model.event_id == event.id).all()
    by_key = {}
    names = {r.id: r.name for r in have}
    for r in have:
        by_key[(names.get(r.parent_id), r.name)] = r
    keep = set()
    for d in sorted(rows, key=lambda x: x.get("parent") is not None):          # primero los grupos: las subcategorías necesitan a su grupo
        name, parent = d.get("name"), d.get("parent")
        if not name:
            continue
        keep.add((parent, name))
        r = by_key.get((parent, name))
        if r is None:
            r = model(event_id=event.id, name=name)
            db.add(r)
            db.flush()
            by_key[(parent, name)] = r
        for c in cols:
            if c.name in d:
                setattr(r, c.name, _parse(c, d[c.name]))
        if parent is None:
            r.parent_id = None
        else:
            grp = by_key.get((None, parent))
            r.parent_id = grp.id if grp is not None else None
        if d.get("archived") and r.archived_at is None:
            r.archived_at = utcnow()
        elif not d.get("archived") and r.archived_at is not None:
            r.archived_at = None
    for key, r in by_key.items():          # lo que el otro servidor ya no tiene: se ARCHIVA (conserva entregas y movimientos)
        if key not in keep and r.archived_at is None:
            r.archived_at = utcnow()


def _apply_badges(db: Session, event, rows: list) -> None:
    cols = _cols(BadgeTemplate, ROW_EXCLUDE)
    k = lambda d: (d.get("kind") or "badge", d.get("category"), d.get("name") or "Escarapela")          # noqa: E731
    have = {(r.kind or "badge", r.category, r.name): r for r in db.query(BadgeTemplate).filter(BadgeTemplate.event_id == event.id)}
    keep = set()
    for d in rows:
        key = k(d)
        keep.add(key)
        r = have.get(key)
        if r is None:
            r = BadgeTemplate(event_id=event.id, tenant_id=event.tenant_id)
            db.add(r)
        for c in cols:
            if c.name in d:
                setattr(r, c.name, _parse(c, d[c.name]))
    for key, r in have.items():
        if key not in keep:
            db.delete(r)


def apply_section(db: Session, event, name: str, data) -> None:
    if name == "evento" and isinstance(data, dict):
        _apply_event(event, data)
    elif name == "campos" and isinstance(data, list):
        _apply_fields(db, event, data)
    elif name == "zonas" and isinstance(data, list):
        _apply_tree(db, EventArea, event, data)
    elif name == "inventario" and isinstance(data, list):
        _apply_tree(db, InventoryItem, event, data)
    elif name == "escarapelas" and isinstance(data, list):
        _apply_badges(db, event, data)
    db.flush()


# ------------------------------------------------------------------------------------------------ imágenes de las escarapelas
def _asset_keys(event, badges: list) -> list:
    from app.event_transfer import _asset_re
    from app.storage import badge_asset_key
    names = set()
    rx = _asset_re(event.tenant_id)
    for d in badges or []:
        for col in ("elements_json", "background_value"):
            names.update(m.group("name") for m in rx.finditer(str(d.get(col) or "")))
    return [badge_asset_key(event.tenant_id, n) for n in sorted(names)]


def pack_assets(event, badges: list) -> dict:
    """Las imágenes que usan las plantillas (las que existan aquí), en base64, hasta MAX_ASSET_BYTES en total."""
    from app.storage import get_storage
    st, out, total = get_storage(), {}, 0
    for key in _asset_keys(event, badges):
        try:
            if not st.exists(key):
                continue
            data = st.get(key)
        except Exception:          # noqa: BLE001 — una imagen que no se puede leer no frena la configuración
            continue
        if total + len(data) > MAX_ASSET_BYTES:
            log.warning("config_sync: imágenes de escarapela por encima del límite; se envían las primeras")
            break
        total += len(data)
        out[key] = base64.b64encode(data).decode("ascii")
    return out


def store_assets(event, files) -> int:
    """Guarda las imágenes que lleguen y falten aquí. Solo claves de imágenes de escarapela de ESTE cliente."""
    from app.storage import badge_asset_key, get_storage
    if not isinstance(files, dict):
        return 0
    st, n = get_storage(), 0
    prefix = badge_asset_key(event.tenant_id, "x")[:-1]
    for key, b64 in files.items():
        if not isinstance(key, str) or not key.startswith(prefix) or "/" in key[len(prefix):] or ".." in key:
            continue
        try:
            if st.exists(key):
                continue
            st.put(key, base64.b64decode(b64))
            n += 1
        except Exception:          # noqa: BLE001
            log.warning("config_sync: no se pudo guardar una imagen de escarapela")
    return n


# ------------------------------------------------------------------------------------------------ NUBE
def cloud_versions(db: Session, event) -> dict:
    """Versiones al día: si la configuración cambió directamente en la nube (su huella ya no es la guardada), esa sección sube de versión."""
    state, snap, changed = load_state(event), snapshot(db, event), False
    for s in SECTIONS:
        h = digest(snap[s])
        if state["h"].get(s) != h:
            state["h"][s] = h
            state["v"][s] = state["v"].get(s, 0) + 1
            changed = True
    if changed:
        save_state(event, state)
    return {"state": state, "snapshot": snap}


def cloud_pull(db: Session, event, known: dict) -> dict:
    cur = cloud_versions(db, event)
    state, snap = cur["state"], cur["snapshot"]
    out = {s: snap[s] for s in SECTIONS if state["v"].get(s, 0) > int((known or {}).get(s) or 0)}
    files = pack_assets(event, snap["escarapelas"]) if "escarapelas" in out else {}
    return {"versions": state["v"], "sections": out, "files": files}


def cloud_push(db: Session, event, sections: dict, files=None) -> dict:
    cur = cloud_versions(db, event)          # primero lo que cambió en la nube cuenta como su propia versión
    state = cur["state"]
    store_assets(event, files)
    applied = []
    for s in SECTIONS:
        if isinstance(sections, dict) and s in sections:
            apply_section(db, event, s, sections[s])
            applied.append(s)
    snap = snapshot(db, event)
    for s in applied:
        state["h"][s] = digest(snap[s])
        state["v"][s] = state["v"].get(s, 0) + 1
    save_state(event, state)
    if applied:
        log.info("config_sync: evento %s, secciones recibidas de un servidor: %s", event.id, ",".join(applied))
    return {"versions": state["v"], "applied": applied}


# ------------------------------------------------------------------------------------------------ SERVIDOR LOCAL
def local_cycle(db: Session, event, call) -> dict:
    """Un ciclo en el servidor local. `call(method, path, body=None)` habla con la nube (node_sync._call). Devuelve {"sent": [...], "got": [...]}. Lanza el error de `call` si no hay red."""
    base = f"/api/node/events/{event.cloud_event_id}/config"
    state = load_state(event)
    sent, got = [], []
    if state["v"]:                                    # con línea base: lo que cambió AQUÍ se sube
        snap = snapshot(db, event)
        changed = {s: snap[s] for s in SECTIONS if digest(snap[s]) != state["h"].get(s)}
        if changed:
            body = {"sections": changed}
            if "escarapelas" in changed:
                body["files"] = pack_assets(event, changed["escarapelas"])
            out = call("POST", base, body)
            for s in changed:
                state["h"][s] = digest(snap[s])
                if s in (out.get("versions") or {}):
                    state["v"][s] = int(out["versions"][s])
            sent = list(changed)
    known = "&".join(f"{s}={state['v'].get(s, 0)}" for s in SECTIONS)
    data = call("GET", f"{base}?{known}")
    sections = data.get("sections") or {}
    if sections:
        store_assets(event, data.get("files"))
        for s in SECTIONS:
            if s in sections:
                apply_section(db, event, s, sections[s])
                got.append(s)
        snap = snapshot(db, event)
        for s in got:
            state["h"][s] = digest(snap[s])
    for s, v in (data.get("versions") or {}).items():
        if s in SECTIONS:
            state["v"][s] = max(state["v"].get(s, 0), int(v))
    if any(s not in state["h"] for s in SECTIONS):          # primera vez: la línea base es lo que quedó aquí después de bajar lo de la nube
        snap = snapshot(db, event)
        for s in SECTIONS:
            state["h"].setdefault(s, digest(snap[s]))
    save_state(event, state)
    db.commit()
    if sent or got:
        log.info("config_sync: evento %s, subido %s, bajado %s", event.id, ",".join(sent) or "-", ",".join(got) or "-")
    return {"sent": sent, "got": got}
