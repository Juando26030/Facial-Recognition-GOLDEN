"""Módulo de Estadísticas (Sprint 2.2 Fase D, 2026-09-16) — pedido explícito: elegir variables
de un checklist y sacar un gráfico por cada una, detectando automáticamente si conviene un
gráfico categórico (barras/pie) o numérico (histograma). Alcance de esta entrega: UNA variable a
la vez (confirmado con Juan David) — cruces de 2+ variables (ej. pirámide edad×género) quedan
para una fase futura, ver CLAUDE.md.
"""
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import effective_roles, get_event_for_staff, require_role_or_client
from app import person_space
from app import event_archive
from app.database import get_db
from app import subcat, testperson
from app.models import AccessLog, EventAttendee, StaffUser, User
from app.routers.parametros import STAT_SCOPES, field_configs_for_event

router = APIRouter()


def is_staff_view(staff: StaffUser) -> bool:
    """El personal (coordinador, comercial, admin, super admin) ve de dónde salió la gente de la base; el cliente no."""
    return bool(effective_roles(staff) & {"coordinador", "comercial", "admin", "super_admin"})

# Variables fijas ofrecidas siempre (además de los opcional_N configurados del evento). Se
# excluyen a propósito id/first_name/last_name/phone/email: son identificadores, prácticamente
# únicos por persona — un gráfico de barras con 500 barras distintas no aporta nada.
_FIXED_VARIABLES = [
    ("entity", "Entidad"),
    ("role", "Cargo"),
    ("opt_1", "Tipo de Asistente"),
    ("status", "Estado de registro"),
    ("origin", "Origen de carga"),          # B1 (0073): Base (Excel) / Creado nuevo / Autoregistro / Desconocido, aparte del estado
]

# Hotfix 24-nov-2026: ninguna variable agrupa categorías en «Otros»; salen TODAS (de mayor a menor). El panel dibuja las muchas opciones en filas (static/js/stats-event.js).
_NUMERIC_BINS = 8


def _event_directory_users(db: Session, event_id: int, tenant_id: str):
    """Mismo universo que el Directorio (GET /api/users): EventAttendee ∪ AccessLog de este
    evento, no todo el tenant."""
    attendee_ids = {a.user_id for a in db.query(EventAttendee).filter(EventAttendee.event_id == event_id)}
    log_ids = {l.user_id for l in db.query(AccessLog).filter(AccessLog.event_id == event_id)}
    all_ids = testperson.drop_test(attendee_ids | log_ids)          # la persona de prueba nunca cuenta en las estadísticas
    if not all_ids:
        return []
    space = person_space.space_of_event_id(db, event_id)          # opción B: la base de personas de ESTE evento (o de su super evento)
    return db.query(User).filter(User.tenant_id == tenant_id, User.space_key == space, User.id.in_(all_ids)).all()


def registered_ids(db: Session, event_id: int) -> set:
    """Personas REGISTRADAS en el evento: tienen al menos un registro que no es «Actualizado» (misma regla que `_status_of` y que el reporte). Una sola consulta."""
    return {uid for (uid,) in db.query(AccessLog.user_id).filter(AccessLog.event_id == event_id, AccessLog.record_type != "Actualizado").distinct()}


def scope_users(users: list, registered: set, scope: str) -> list:
    """Filtra las personas según el alcance pedido. `all` (o cualquier valor desconocido) = toda la base."""
    if scope == "registered":
        return [u for u in users if u.id in registered]
    if scope == "unregistered":
        return [u for u in users if u.id not in registered]
    return users


def _status_of(db: Session, event_id: int, user_id: str) -> str:
    # Mismo bug corregido en routers/api.py (2026-09-17, reportado en QA): "Actualizado" es una
    # edición de perfil, no una acreditación — contarla acá inflaba "Registrado" en la variable de
    # Estadísticas "Estado de registro" para alguien que en realidad nunca se presentó.
    logs = db.query(AccessLog).filter(
        AccessLog.event_id == event_id, AccessLog.user_id == user_id, AccessLog.record_type != "Actualizado"
    ).all()
    if not logs:
        return "No registrado"
    return "Registrado"                     # B1: el estado es solo Registrado / No registrado; el alta manual se ve en «Origen de carga»


def _origin_of(db: Session, event_id: int, user_id: str) -> str:
    from app.reports import ORIGIN_LABELS
    att = db.query(EventAttendee.origin).filter(EventAttendee.event_id == event_id, EventAttendee.user_id == user_id).first()
    origin = att[0] if att else None
    if not origin and db.query(AccessLog.id).filter(AccessLog.event_id == event_id, AccessLog.user_id == user_id, AccessLog.record_type == "Nuevo").first():
        origin = "manual"
    return ORIGIN_LABELS.get(origin, "Desconocido")


def _value_of(db: Session, event_id: int, user: User, variable: str, registered: "set | None" = None):
    if variable == "status":
        if registered is not None:
            return "Registrado" if user.id in registered else "No registrado"
        return _status_of(db, event_id, user.id)
    if variable == "origin":
        return _origin_of(db, event_id, user.id)
    if variable.startswith("opcional_"):
        return user.get_extras().get(variable)
    return getattr(user, variable, None)


def variables_for(db: Session, event, staff_view: bool = False) -> list:
    """Variables que ofrece el evento para graficar (las usa la pantalla del personal y el enlace de solo lectura)."""
    variables = [v for v in _FIXED_VARIABLES if staff_view or v[0] != "origin"]      # «Origen de carga» (Excel / nuevos a mano / formulario) es solo del personal: ni el cliente ni los enlaces públicos lo ven
    optional_labels = event.get_optional_labels()
    for key, label in sorted(optional_labels.items(), key=lambda kv: int(kv[0].split("_")[1])):
        variables.append((key, label))

    # Parámetros del Evento (2026-09-16): "status" no es un campo configurable (no vive en
    # field_configs_for_event, ver parametros.py) — nunca tiene estadística por defecto.
    defaults_by_key = {cfg["key"]: cfg for cfg in field_configs_for_event(db, event, include_virtual=True)}
    if "dependents" in defaults_by_key:          # 0161: campo «Dependientes» (solo con base de dependientes)
        variables.append(("dependents", "Dependientes"))
    result = []
    for k, label in variables:
        cfg = defaults_by_key.get(k)
        cfg = defaults_by_key.get(k)
        result.append({
            "key": k, "label": cfg["label"] if cfg else label,  # etiqueta propia del evento (ítem 3a)
            "default_stat_enabled": bool(cfg and cfg["default_stat_enabled"]),
            "default_chart_type": cfg["default_chart_type"] if cfg else None,
            "default_stat_scope": (cfg.get("default_stat_scope") if cfg else None) or "all",
        })
    result.extend(subcat.area_variables(db, event))          # 0140: zonas / inventario con «genera estadísticas» (cada subcategoría y su grupo)
    result.extend(subcat.inventory_variables(db, event))
    return result


@router.get("/events/{event_id}/stats/variables")
def list_stats_variables(
    event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(require_role_or_client("coordinador")),
):
    event = get_event_for_staff(event_id, db, staff)
    return variables_for(db, event, staff_view=is_staff_view(staff))


def data_for(db: Session, event, variable: str, staff_view: bool = False, scope: str = "all") -> dict:
    """Conteos agregados de UNA variable del evento (sin nombres ni cédulas); los usa la pantalla del personal y el enlace de solo lectura.
    `scope` (hotfix 23-nov-2026): `all` = toda la base, `registered` = solo registrados, `unregistered` = solo no registrados. Zonas e inventario no lo usan."""
    if variable.startswith("zona:") or variable.startswith("inv:"):          # 0140: variables de zonas / inventario
        kind, _, raw_id = variable.partition(":")
        data = None
        if raw_id.isdigit():
            data = subcat.area_data(db, event, int(raw_id)) if kind == "zona" else subcat.inventory_data(db, event, int(raw_id))
        if data is None:
            raise HTTPException(status_code=400, detail="Variable no válida para este evento")
        return data
    if variable == "dependents":          # 0161: titulares registrados por número de dependientes + total de personas contando a los dependientes
        from app import dependents
        if not dependents.has_dependents(db, event.id):
            raise HTTPException(status_code=400, detail="Variable no válida para este evento")
        return dependents.stats_data(db, event)
    valid_keys = {k for k, _ in _FIXED_VARIABLES if staff_view or k != "origin"} | set(event.get_optional_labels().keys())
    if variable not in valid_keys:
        raise HTTPException(status_code=400, detail="Variable no válida para este evento")

    if scope not in STAT_SCOPES:
        raise HTTPException(status_code=400, detail="Alcance no válido: usa all, registered o unregistered")
    users = _event_directory_users(db, event.id, event.tenant_id)
    registered = registered_ids(db, event.id)
    users = scope_users(users, registered, scope)
    raw_values = [_value_of(db, event.id, u, variable, registered) for u in users]
    non_empty = [str(v).strip() for v in raw_values if v is not None and str(v).strip() != ""]

    if not non_empty:
        return {"type": "categorical", "buckets": []}

    numeric_values = []
    for v in non_empty:
        try:
            numeric_values.append(float(v.replace(",", ".")))
        except ValueError:
            pass

    # Numérica si al menos el 90% de los valores no vacíos parsean como número — el resto
    # (nombres, categorías de texto, etc.) se trata como categórica.
    is_numeric = len(numeric_values) >= 0.9 * len(non_empty) and len(numeric_values) > 0

    if is_numeric:
        lo, hi = min(numeric_values), max(numeric_values)
        if lo == hi:
            return {"type": "numeric", "buckets": [{"label": f"{lo:g}", "count": len(numeric_values)}]}
        width = (hi - lo) / _NUMERIC_BINS
        bins = [0] * _NUMERIC_BINS
        for v in numeric_values:
            idx = min(int((v - lo) / width), _NUMERIC_BINS - 1)
            bins[idx] += 1
        buckets = []
        for i, count in enumerate(bins):
            start = lo + i * width
            end = lo + (i + 1) * width
            buckets.append({"label": f"{start:.1f}–{end:.1f}", "count": count})
        return {"type": "numeric", "buckets": buckets}

    counts = Counter({"true": "Sí", "false": "No"}.get(v, v) for v in non_empty)  # campos booleanos guardan "true"/"false"
    ordered = counts.most_common()
    buckets = [{"label": label, "count": count} for label, count in ordered]
    return {"type": "categorical", "buckets": buckets}


@router.get("/events/{event_id}/stats/data")
def get_stats_data(
    event_id: int, variable: str, scope: str = "all", db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_role_or_client("coordinador")),
):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    return data_for(db, event, variable, staff_view=is_staff_view(staff), scope=scope)
