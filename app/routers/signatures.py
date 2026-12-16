"""Captura de firma (reunión 2026-09-21, ítem 10): la firma dibujada en el formulario de una
persona se guarda como PNG por (evento, persona, campo) en
`data/<tenant>/signatures/<event_id>/<cédula>__<campo>.png` — mismo patrón de archivos en disco que
las fotos de `known_people`, sin tabla nueva. Es POR EVENTO a propósito (el mismo asistente firma
de nuevo en otro evento), a diferencia de `User.extra_fields` que es por tenant."""
import base64
import io
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy.orm import Session

from app.auth import get_event_for_staff, require_role
from app import event_archive
from app.database import get_db
from app.eventpeople import require_person_of_event
from app.models import StaffUser
from app import audit_actions, safe_limits
from app.storage import get_storage, key_of

router = APIRouter()

MAX_SIGNATURE_BYTES = 600_000


def signature_key(tenant_id: str, event_id: int, user_id: str, field_key: str) -> str:
    return key_of(tenant_id, "signatures", event_id, f"{user_id}__{field_key}.png")

def delete_signatures(tenant_id: str, event_id: int, user_id: str) -> None:
    for key in get_storage().list(key_of(tenant_id, "signatures", event_id)):
        if key.rsplit("/", 1)[-1].startswith(f"{user_id}__"):
            get_storage().delete(key)


def rename_signatures(tenant_id: str, old_id: str, new_id: str, event_ids=None) -> None:
    """Cambio de cédula: las firmas de esa persona la siguen. 0188 (opción B): el cambio de cédula es de UN espacio de personas, así que se pasa
    `event_ids = person_space.event_ids_in_space(db, tenant, espacio)` y solo se tocan las carpetas de esos eventos (la misma cédula en otro evento es otra persona).
    Sin `event_ids` (compatibilidad) recorre todos los eventos del cliente."""
    st = get_storage()
    if event_ids is None:
        keys = st.list(key_of(tenant_id, "signatures"))
    else:
        keys = [k for eid in event_ids for k in st.list(key_of(tenant_id, "signatures", int(eid)) + "/")]          # «/» final: la carpeta 1 no debe traer la 12
    for key in keys:
        folder, name = key.rsplit("/", 1)
        if name.startswith(f"{old_id}__"):
            st.move(key, f"{folder}/{new_id}{name[len(old_id):]}")


def _resolve(db: Session, event_id: int, user_id: str, field_key: str, staff: StaffUser):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    if not field_key.startswith("opcional_"):
        raise HTTPException(status_code=400, detail="Campo de firma inválido")
    require_person_of_event(db, event, user_id)            # Fase 3: la firma es de alguien de ESTE evento
    return event


@router.put("/events/{event_id}/users/{user_id}/signature/{field_key}")
def put_signature(
    event_id: int, user_id: str, field_key: str, data: dict, db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_role("digitador")),
):
    event = _resolve(db, event_id, user_id, field_key, staff)
    raw = str(data.get("image", ""))
    if not raw.startswith("data:image/png;base64,"):
        raise HTTPException(status_code=400, detail="La firma debe enviarse como imagen PNG (data URL)")
    try:
        blob = base64.b64decode(raw.split(",", 1)[1], validate=True)
        if len(blob) > MAX_SIGNATURE_BYTES:
            raise ValueError("demasiado grande")
        safe_limits.check_image_dimensions(blob)
        img = Image.open(io.BytesIO(blob))
        img.verify()
    except Exception:
        raise HTTPException(status_code=400, detail="La imagen de la firma no es válida")
    get_storage().put(signature_key(event.tenant_id, event_id, user_id, field_key), blob)
    return {"message": "Firma guardada"}


@router.get("/events/{event_id}/users/{user_id}/signature/{field_key}")
def get_signature(
    event_id: int, user_id: str, field_key: str, db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_role("digitador")),
):
    event = _resolve(db, event_id, user_id, field_key, staff)
    key = signature_key(event.tenant_id, event_id, user_id, field_key)
    if not get_storage().exists(key):
        raise HTTPException(status_code=404, detail="Sin firma")
    return get_storage().response(key, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.delete("/events/{event_id}/users/{user_id}/signature/{field_key}")
def delete_signature(
    event_id: int, user_id: str, field_key: str, db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_role("digitador")),
):
    event = _resolve(db, event_id, user_id, field_key, staff)
    get_storage().delete(signature_key(event.tenant_id, event_id, user_id, field_key))
    audit_actions.record(db, staff, "delete", "signature", event.id, None, f"evento {event.id}, campo {field_key[:40]}")          # sin cédula
    db.commit()
    return {"message": "Firma eliminada"}
