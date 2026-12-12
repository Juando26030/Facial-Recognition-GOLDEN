"""Panel de sincronización del servidor LOCAL (Fase 6): estado de lo bajado y lo subido, subir ahora y «Pasar a internet». Solo existe con LOCAL_SERVER=1; en la nube responde 404.
Quién: los mismos roles que llevan eventos a local (coordinador, comercial, admin, super_admin, almacén, contabilidad)."""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app import event_lease, node_sync, peer_changes, versioning
from app.auth import require_role_or_any
from app.database import get_db
from app.models import Event, StaffUser

router = APIRouter()
_who = require_role_or_any("coordinador", event_lease.LEASE_ROLES)


def _only_local() -> None:
    if not node_sync.is_local_server():
        raise HTTPException(status_code=404, detail="No disponible")


def _event_row(db: Session, e: Event) -> dict:
    return {"id": e.id, "name": e.name, "code": e.event_code, "cloud_event_id": e.cloud_event_id,
            "package_at": e.sync_package_at.isoformat() if e.sync_package_at else None,
            "last_upload_at": e.local_last_upload_at.isoformat() if e.local_last_upload_at else None,
            "last_attempt_at": e.sync_attempt_at.isoformat() if e.sync_attempt_at else None,
            "error": e.sync_error, "pending": node_sync.pending_counts(db, e), "local_only": node_sync.local_only_changes(db, e),
            "shared": bool(e.local_shared), "last_pull_at": peer_changes.last_pull_at(e),
            "released_at": e.sync_released_at.isoformat() if e.sync_released_at else None,          # 0182: pasó a internet desde otro servidor (aquí ya no se registra)
            "late_deadline": node_sync.late_deadline(e).isoformat() if e.sync_released_at else None}


@router.get("/node-sync/status")
def status(db: Session = Depends(get_db), staff: StaffUser = Depends(_who)):
    _only_local()
    rows = [_event_row(db, e) for e in node_sync.synced_events(db)]
    from app import local_net
    return {"configured": node_sync.configured(), "interval_minutes": node_sync.interval_minutes(), "version": versioning.check(),
            "events": rows, "pending_total": sum(r["pending"]["total"] for r in rows), "network": local_net.status()}


@router.post("/node-sync/run")
def run_now(db: Session = Depends(get_db), staff: StaffUser = Depends(_who)):
    """«Subir ahora»: un ciclo completo sin esperar los 30 minutos."""
    _only_local()
    if not node_sync.configured():
        raise HTTPException(status_code=400, detail="Este servidor no tiene configurado el token ni la dirección de producción (NODE_TOKEN y PRODUCTION_URL)")
    return node_sync.upload_all(db, force=True)


@router.post("/node-sync/events/{event_id}/run")
def run_event(event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(_who)):
    """«Sincronizar» un evento: sube ahora lo pendiente de ESE evento (sin esperar los 30 minutos) y pone al día su checklist de inventario. NO libera el evento."""
    _only_local()
    event = db.get(Event, event_id)
    if event is None or event.cloud_event_id is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado entre los bajados de la nube")
    if not node_sync.configured():
        raise HTTPException(status_code=400, detail="Este servidor no tiene configurado el token ni la dirección de producción (NODE_TOKEN y PRODUCTION_URL)")
    out = node_sync.upload_event(db, event, force=True)
    node_sync.refresh_checklist(db, event)
    if not out["ok"]:
        raise HTTPException(status_code=409, detail=out.get("error") or "No se pudo subir")
    return {"ok": True, "pending": out["pending"]}


@router.post("/node-sync/events/{event_id}/release")
def release(event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(_who)):
    """«Pasar a internet»: sube todo y, si quedó todo confirmado, la nube libera el evento. Si algo falla no se libera y se explica por qué."""
    _only_local()
    event = db.get(Event, event_id)
    if event is None or event.cloud_event_id is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado entre los bajados de la nube")
    out = node_sync.release_event(db, event)
    if not out["ok"]:
        raise HTTPException(status_code=409, detail=out["error"])
    return out


def _synced(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None or event.cloud_event_id is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado entre los bajados de la nube")
    return event


@router.get("/node-sync/events/{event_id}/nodes")
def nodes(event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(_who)):
    """0182: la lista de servidores del evento con su último reporte y pendientes (la da la nube), para la ventana «Pasar a internet»."""
    _only_local()
    event = _synced(db, event_id)
    try:
        return node_sync.nodes_status(event)
    except node_sync.SyncError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/node-sync/events/{event_id}/release-all")
def release_all(event_id: int, data: dict = Body(default=None), db: Session = Depends(get_db), staff: StaffUser = Depends(_who)):
    """0182: «Pasar todo el evento a internet» desde este servidor ({"confirm": "PASAR"} si algún otro servidor no está al día)."""
    _only_local()
    event = _synced(db, event_id)
    out = node_sync.release_all_event(db, event, str((data or {}).get("confirm") or ""))
    if not out["ok"]:
        raise HTTPException(status_code=409, detail=out["error"])
    return out
