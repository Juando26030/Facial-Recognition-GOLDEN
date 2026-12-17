"""Excel consolidado de EVENTOS (16-dic-2026, pedido de Juan David). Una fila por evento y una columna por dato configurado: nombre, código, cliente, comercial, tipo, estado, fechas y horarios,
lugar, responsables, contactos del cliente, módulos encendidos (sí/no), campos personalizados de la plantilla de evento, cuántas personas hay y cuántas se registraron, y la oportunidad del CRM de la que salió.
Se puede pedir un rango de fechas: entra todo evento cuyo tiempo (de inicio a fin) toque ese rango. Sin rango salen todos.

Solo construye el libro; quién lo pide (administrador), qué eventos ve y la auditoría los decide el router. La persona de prueba (cédula PRUEBA) nunca cuenta. Sin commit propio."""
from collections import defaultdict
from datetime import date
from typing import Optional

from openpyxl import Workbook
from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app import event_template as et, event_template_svc, testperson, workday
from app.models import AccessLog, CrmOpportunity, Event, EventAttendee, EventContact, EventState, EventType, StaffUser, SuperEvent, Tenant
from app.timeutil import utcnow
from app.xlsx_table import add_summary, add_table, local_dt, yes_no

STATUS = {"creado": "Creado", "en_proceso": "En proceso", "finalizado": "Finalizado"}
CHUNK = 900          # ids por consulta «IN (…)»

# Módulos y opciones que no están en la lista de interruptores de la plantilla pero también se configuran en Parámetros del evento: (título de la columna, columna de `events`).
EXTRA_SWITCHES = [("Turnos y filas", "queue_enabled"), ("Autorregistro sin base de datos", "selfreg_enabled"), ("Compromiso digital del digitador", "pledge_enabled"),
                  ("Código de la persona", "code_enabled"), ("Varias categorías por persona", "multi_category"), ("Control de tiempo en zonas", "areas_dwell_enabled"),
                  ("Reconocimiento facial voluntario", "facial_enabled")]

BASE_COLS = [("Código", 12, "text"), ("Evento", 38, "text"), ("Cliente", 28, "text"), ("Comercial", 22, "text"), ("Tipo de evento", 18, "text"), ("Estado", 13, "text"),
             ("Estado configurado", 18, "text"), ("Superevento", 26, "text"), ("Coordinador", 22, "text"), ("Contable", 22, "text"), ("Almacén", 22, "text"),
             ("País", 13, "text"), ("Ciudad", 16, "text"), ("Lugar", 28, "text"), ("Dirección", 32, "text"),
             ("Fecha de montaje", 15, "date"), ("Hora inicio montaje", 12, "text"), ("Hora fin montaje", 12, "text"),
             ("Fecha de inicio", 15, "date"), ("Fecha de fin", 15, "date"), ("Días de duración", 10, "int"), ("Hora inicio evento", 12, "text"), ("Hora fin evento", 12, "text"),
             ("Jornada", 16, "text"), ("Horas de la jornada", 11, "text"),
             ("Color de pañoleta", 16, "text"), ("Código del color", 11, "text"),
             ("Contacto principal del cliente", 26, "text"), ("Teléfono del contacto", 18, "text"), ("Correo del contacto", 30, "text"), ("Otros contactos del cliente", 44, "long"),
             ("Categorías de personas", 30, "text"), ("Personas en la base", 12, "int"), ("Personas registradas", 12, "int"), ("% registradas", 11, "pct"),
             ("Oportunidad del CRM", 14, "text"), ("Monto de la oportunidad", 18, "money"), ("Moneda", 9, "text"),
             ("Facturado", 10, "text"), ("Facturado el", 15, "date"), ("Base final cargada", 12, "text"),
             ("Servidor local", 18, "text"), ("Controlador de datos", 16, "text"), ("Organizador", 26, "text")]
TAIL_COLS = [("Finalizado el", 17, "datetime"), ("Archivado", 11, "text"), ("Creado el", 17, "datetime"), ("Creado por", 22, "text"), ("Observaciones", 50, "long")]


class ReportError(ValueError):
    """Pedido inválido; el mensaje va al usuario (en español)."""


def parse_date(raw: Optional[str], what: str) -> Optional[date]:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise ReportError(f"La fecha «{what}» no es válida. Usa el formato año-mes-día (2026-12-31).") from exc


def _names(db: Session) -> dict:
    return {i: (full or user) for i, full, user in db.query(StaffUser.id, StaffUser.full_name, StaffUser.username).all()}


def _chunks(ids: list):
    for i in range(0, len(ids), CHUNK):
        yield ids[i:i + CHUNK]


def _people_counts(db: Session, ids: list) -> tuple:
    """({evento: personas en la base}, {evento: personas registradas}). La persona de prueba no cuenta; «registrada» = tiene un registro que no es «Actualizado» (la regla de las estadísticas)."""
    total: dict = {}
    registered: dict = {}
    for part in _chunks(ids):
        total.update(dict(db.query(EventAttendee.event_id, func.count(EventAttendee.id)).filter(EventAttendee.event_id.in_(part), func.upper(EventAttendee.user_id) != testperson.TEST_ID)
                          .group_by(EventAttendee.event_id).all()))
        registered.update(dict(db.query(AccessLog.event_id, func.count(func.distinct(AccessLog.user_id))).filter(AccessLog.event_id.in_(part), AccessLog.record_type != "Actualizado",
                                                                                                              func.upper(AccessLog.user_id) != testperson.TEST_ID)
                               .group_by(AccessLog.event_id).all()))
    return total, registered


def _contacts(db: Session, ids: list) -> dict:
    out = defaultdict(list)
    for part in _chunks(ids):
        for c in db.query(EventContact).filter(EventContact.event_id.in_(part)).order_by(EventContact.event_id, EventContact.position, EventContact.id).all():
            out[c.event_id].append(c)
    return out


def _custom_value(field: dict, raw):
    """El valor de un campo personalizado, listo para una celda: números como número, listas y diccionarios como texto legible."""
    if raw is None or raw == "":
        return None
    kind = field.get("type")
    if kind in ("money", "number"):
        try:
            return float(raw)
        except (TypeError, ValueError):
            return str(raw)
    if isinstance(raw, bool):
        return yes_no(raw)
    if isinstance(raw, (list, tuple)):
        return "; ".join(str(x.get("name") or x.get("title") or x) if isinstance(x, dict) else str(x) for x in raw)
    if isinstance(raw, dict):
        for key in ("address", "name", "label", "title", "value"):
            if raw.get(key):
                return str(raw[key])
        return "; ".join(f"{k}: {v}" for k, v in raw.items() if v not in (None, ""))
    return str(raw)


def _categories(e: Event) -> str:
    try:
        raw = e.get_categories()
    except ValueError:
        return ""
    return ", ".join(str(c.get("name") or c.get("title") or "") if isinstance(c, dict) else str(c) for c in raw if c)


def build(db: Session, query, who: str, *, desde: Optional[date] = None, hasta: Optional[date] = None, estado: str = "", include_archived: bool = False) -> tuple:
    """(libro, número de eventos). `query` es la consulta de eventos que el usuario puede ver (`auth.scope_events_query`); aquí solo se filtra por fechas, estado y archivados."""
    if desde and hasta and desde > hasta:
        raise ReportError("La fecha «desde» no puede ser después de la fecha «hasta».")
    if estado and estado not in STATUS:
        raise ReportError("Estado no válido (creado, en_proceso o finalizado).")
    if not include_archived:
        query = query.filter(Event.archived_at.is_(None))
    if estado:
        query = query.filter(Event.status == estado)
    if desde or hasta:
        last = func.coalesce(Event.end_date, Event.start_date)
        first = func.coalesce(Event.start_date, Event.end_date)
        conds = [Event.start_date.isnot(None) | Event.end_date.isnot(None)]
        if desde:
            conds.append(last >= desde)
        if hasta:
            conds.append(first <= hasta)
        query = query.filter(and_(*conds))
    events = query.order_by(Event.start_date.is_(None), Event.start_date, Event.event_code).all()
    ids = [e.id for e in events]

    staff = _names(db)
    tenants = dict(db.query(Tenant.id, Tenant.name).all())
    types = dict(db.query(EventType.id, EventType.name).all())
    states = dict(db.query(EventState.id, EventState.name).all())
    supers = dict(db.query(SuperEvent.id, SuperEvent.name).all())
    total, registered = _people_counts(db, ids)
    contacts = _contacts(db, ids)
    opps = {}
    for part in _chunks(ids):
        for o in db.query(CrmOpportunity).filter(CrmOpportunity.event_id.in_(part)).all():
            opps[o.event_id] = o

    template = event_template_svc.load(db)
    switches = [(s["title"], s["key"]) for s in et.SWITCHES] + [x for x in EXTRA_SWITCHES if x[1] not in {s["key"] for s in et.SWITCHES}]
    extras = {e.id: e.get_extra() for e in events}
    custom = []          # campos personalizados: los de la plantilla (en su orden) y, si algún evento trae un valor de uno retirado, ese también
    for f in template.get("fields", []):
        key = f.get("key", "")
        if not key.startswith("c_") or f.get("type") in ("switch",):
            continue
        used = any(extras[e.id].get(key) not in (None, "") for e in events)
        if f.get("retired") and not used:
            continue
        custom.append((f, f.get("title") or key, f"{f.get('title') or key} (retirado)" if f.get("retired") else (f.get("title") or key)))
    seen_titles = {c[0] for c in BASE_COLS} | {c[0] for c in TAIL_COLS} | {t for t, _ in switches}
    columns = list(BASE_COLS)
    columns += [(title, 14, "text") for title, _ in switches]
    custom_cols = []
    for f, _title, label in custom:
        name = label if label not in seen_titles else f"{label} (campo propio)"
        seen_titles.add(name)
        custom_cols.append(name)
        columns.append((name, 24, "money" if f.get("type") == "money" else ("int" if f.get("type") == "number" else ("long" if f.get("type") == "text_long" else "text"))))
    columns += TAIL_COLS

    def rows():
        for e in events:
            cs = contacts.get(e.id, [])
            principal = next((c for c in cs if c.is_primary), cs[0] if cs else None)
            others = " | ".join(f"{c.name}" + (f" ({'; '.join(x for x in (c.note, c.phone, c.email) if x)})" if any((c.note, c.phone, c.email)) else "") for c in cs if c is not principal)
            w = workday.event_workday(e)
            days = ((e.end_date - e.start_date).days + 1) if e.start_date and e.end_date and e.end_date >= e.start_date else None
            base_n, reg_n = total.get(e.id, 0), registered.get(e.id, 0)
            o = opps.get(e.id)
            row = [e.event_code, e.name, tenants.get(e.tenant_id), staff.get(e.commercial_staff_id), types.get(e.event_type_id), STATUS.get(e.status, e.status),
                   states.get(e.state_id), supers.get(e.super_event_id), staff.get(e.coordinator_staff_id), staff.get(e.accounting_staff_id), staff.get(e.inventory_staff_id),
                   e.country, e.city, e.location, e.address, e.setup_date, e.setup_time_start, e.setup_time_end, e.start_date, e.end_date, days, e.event_time_start, e.event_time_end,
                   w["label"] if w else None, w["hours"] if w else None, e.bandana_color_name, e.bandana_color,
                   principal.name if principal else None, principal.phone if principal else None, principal.email if principal else None, others or None,
                   _categories(e) or None, base_n, reg_n, round(reg_n * 100 / base_n) if base_n else None,
                   o.code if o else None, float(o.amount or 0) if o else None, o.currency if o else None,
                   yes_no(e.billed_at), e.billed_at.date() if e.billed_at else None, yes_no(e.final_db_key), e.local_node_name, "Golden" if e.controller_mode == "golden" else "Tercero", e.organizer_name]
            row += [yes_no(getattr(e, col, False)) for _title, col in switches]
            ex = extras[e.id]
            row += [_custom_value(f, ex.get(f.get("key"))) for f, _t, _l in custom]
            row += [local_dt(e.finalized_at), yes_no(e.archived_at), local_dt(e.created_at), staff.get(e.created_by_id), e.notes]
            yield row

    wb = Workbook()
    n = add_table(wb, "Eventos", columns, rows(), first=True, freeze_cols=2)
    by_status = defaultdict(int)
    for e in events:
        by_status[STATUS.get(e.status, e.status)] += 1
    if desde and hasta:
        rango = f"del {desde.strftime('%d/%m/%Y')} al {hasta.strftime('%d/%m/%Y')}"
    elif desde:
        rango = f"desde el {desde.strftime('%d/%m/%Y')}"
    elif hasta:
        rango = f"hasta el {hasta.strftime('%d/%m/%Y')}"
    else:
        rango = "todas las fechas"
    facts = [("Reporte", "Eventos"), ("Generado el", local_dt(utcnow())), ("Generado por", who), ("Fechas", rango), ("Estado", STATUS.get(estado, "todos")),
             ("Archivados", "incluidos" if include_archived else "no incluidos"), ("Eventos", n)]
    facts += [(f"  {name}", count) for name, count in sorted(by_status.items())]
    notes = ["Una fila por evento. Entran los eventos cuyo tiempo, de la fecha de inicio a la de fin, toca el rango pedido; sin rango salen todos.",
             "«Personas registradas» cuenta a quien ya pasó por el registro; la persona de prueba nunca se cuenta.",
             "Las columnas Sí/No dicen qué módulos tiene encendidos cada evento. Los campos propios de la plantilla de eventos van al final, antes de las observaciones."]
    if n >= 100_000:
        notes.append("El archivo llegó al tope de 100.000 filas: pide un rango de fechas más corto.")
    add_summary(wb, "Resumen", "Reporte de eventos · Orum", facts, notes)
    return wb, n
