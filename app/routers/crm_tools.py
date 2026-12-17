"""API de herramientas del CRM (C3): búsqueda global, filtros guardados y exportación CSV. Con CRM_ENABLED apagado responde 404."""
from fastapi import APIRouter, Body, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app import audit_actions, crm_xlsx, heavy, report_limits
from app.auth import require_platform_role
from app.crm import tools
from app.database import get_db
from app.models import StaffUser
from app.routers import crm as crm_router
from app.routers.crm import _run, admin_staff, view_staff
from app.timeutil import to_local, utcnow

router = APIRouter(prefix="/crm", tags=["crm-tools"], dependencies=[Depends(crm_router._require_crm_enabled)])
router.dependencies.append(Depends(crm_router._check_path_ids))


@router.get("/search")
def global_search(q: str = "", db: Session = Depends(get_db), staff: StaffUser = Depends(view_staff)):
    return _run(db, lambda: tools.search(db, q))


@router.get("/filters")
def list_filters(scope: str = "", db: Session = Depends(get_db), staff: StaffUser = Depends(view_staff)):
    return {"items": tools.list_filters(db, staff, scope)}


@router.post("/filters")
def create_filter(data: dict = Body(...), db: Session = Depends(get_db), staff: StaffUser = Depends(view_staff)):
    return _run(db, lambda: tools.serialize_filter(tools.create_filter(db, staff, data), staff.id))


@router.delete("/filters/{filter_id}")
def delete_filter(filter_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(view_staff)):
    def work():
        tools.delete_filter(db, staff, filter_id)
        return {"message": "Filtro borrado"}
    return _run(db, work)


@router.get("/export/{scope}")
def export(scope: str, db: Session = Depends(get_db), staff: StaffUser = Depends(admin_staff)):
    """Solo administradores. La auditoría guarda el tipo y el NÚMERO de filas, nunca los datos."""
    def work():
        data, n = tools.export_csv(db, tools.clean_scope(scope))
        audit_actions.record(db, staff, "export", "crm_export", 0, scope, f"{n} filas")
        return data
    data = _run(db, work)
    return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="crm-{scope}.csv"', "Cache-Control": "no-store"})


xlsx_staff = require_platform_role("admin")          # 16-dic-2026: los Excel consolidados llevan datos personales; solo administradores (la CSV de arriba sigue como estaba)


@router.get("/export-xlsx/{scope}")
def export_xlsx(scope: str, estado: str = "", tipo: str = "", archivados: bool = False, db: Session = Depends(get_db), staff: StaffUser = Depends(xlsx_staff)):
    """Excel consolidado de cuentas (con sus contactos), contactos, oportunidades o tareas (app/crm_xlsx.py). La auditoría guarda el tipo y el NÚMERO de filas, nunca los datos."""
    report_limits.check(db, staff)
    try:
        wb, n = crm_xlsx.build(db, scope, staff.full_name or staff.username, include_archived=archivados, status=estado, kind=tipo)
    except crm_xlsx.ReportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit_actions.record(db, staff, "export", "crm_export_xlsx", 0, scope, f"{n} filas")
    report_limits.done(db, staff)
    response = heavy.workbook_response(wb, f"crm_{scope}_{to_local(utcnow()).strftime('%Y%m%d')}.xlsx")
    response.headers["Cache-Control"] = "no-store"
    return response
