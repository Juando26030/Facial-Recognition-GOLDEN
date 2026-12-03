"""Contable e inventario ASIGNADOS a un evento (docs/30, fase 1; 0174). Igual que el comercial y el coordinador, pero opcionales: `events.accounting_staff_id` (rol «contabilidad») y
`events.inventory_staff_id` (rol «almacén»). El rol puede ser el principal de la cuenta o estar sumado. Sirven para saber a quién avisar y, desde la fase 3, quién lleva las cuentas del evento.

  candidates(db, which)                 cuentas activas que se pueden asignar ("accounting" | "inventory")
  check(db, staff, which, staff_id)     400 si el id no es una cuenta válida para ese papel (None = sin asignar, siempre válido)
"""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.auth import staff_with_role
from app.models import StaffUser
from app.tenant_scope import staff_tenant_enforced

ROLE_OF = {"accounting": "contabilidad", "inventory": "almacen"}
WORD = {"accounting": "El contable asignado", "inventory": "El responsable de inventario"}
COLUMN = {"accounting": "accounting_staff_id", "inventory": "inventory_staff_id"}


def candidates(db: Session, which: str, viewer: Optional[StaffUser] = None) -> list:
    rows = [s for s in staff_with_role(db, ROLE_OF[which]) if not getattr(s, "event_only", False)]
    if viewer is not None and staff_tenant_enforced(viewer):          # una cuenta de otra empresa no ve al personal de Golden
        rows = [s for s in rows if s.tenant_id == viewer.tenant_id]
    return rows


def check(db: Session, staff: StaffUser, which: str, staff_id: Optional[int]) -> None:
    if staff_id is None:
        return
    if int(staff_id) not in {s.id for s in candidates(db, which, staff)}:
        raise HTTPException(status_code=400, detail=f"{WORD[which]} no es válido: debe ser una cuenta activa con ese rol")


def options(db: Session, viewer: Optional[StaffUser] = None) -> dict:
    return {which: [{"id": s.id, "name": (s.full_name or "").strip() or s.username} for s in candidates(db, which, viewer)] for which in ROLE_OF}
