"""Excel consolidados del CRM (16-dic-2026): cuentas, contactos, oportunidades y tareas. Solo para administradores (lo exige el router).

* `cuentas`: hoja «Cuentas» (una fila por cuenta, con su contacto principal y los totales de oportunidades) y hoja «Contactos» (todos los contactos de esas cuentas).
* `contactos`: hoja «Contactos» como lo principal (una fila por contacto, con los datos de su cuenta al lado).
* `oportunidades`: hoja «Oportunidades» (una fila por oportunidad, con cuenta, etapa, responsable, contacto y el evento si se ganó).
* `tareas`: hoja «Tareas» (llamadas, tareas, reuniones y notas, con a qué cuenta, contacto, oportunidad o lead pertenecen).

Cada libro trae al final una hoja «Resumen» (qué es, quién lo bajó y cuándo, filtros y cuántas filas). Las listas largas de datos van en columnas planas: nada anidado.
Los montos de oportunidades en otra moneda distinta a COP no se suman en los totales de la cuenta (se ven una por una en «Oportunidades»). Sin commit propio."""
from collections import defaultdict
from datetime import datetime
from typing import Optional

from openpyxl import Workbook
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crm.pipeline_rules import ACTIVITY_KINDS, PRIORITIES, RESULTS
from app.models import CrmAccount, CrmActivity, CrmContact, CrmLead, CrmOpportunity, CrmPipeline, CrmStage, Event, StaffUser, Tenant
from app.timeutil import utcnow
from app.xlsx_table import add_summary, add_table, local_dt, yes_no

SCOPES = ("cuentas", "contactos", "oportunidades", "tareas")
TITLES = {"cuentas": "Cuentas", "contactos": "Contactos", "oportunidades": "Oportunidades", "tareas": "Tareas"}
ACCOUNT_STATUS = {"activo": "Activo", "inactivo": "Inactivo", "masivo": "Masivo", "no_gestionar": "No gestionar", "liquidado": "Liquidado", "moroso": "Moroso", "restringido": "Con restricción"}
OUTCOME = {"open": "Abierta", "won": "Ganada", "lost": "Perdida"}
TASK_STATUS = {"planned": "Pendiente", "done": "Hecha", "cancelled": "Cancelada"}
TASK_STATUS_IN = tuple(TASK_STATUS)


class ReportError(ValueError):
    """Pedido inválido; el mensaje va al usuario (en español)."""


def clean_scope(scope: Optional[str]) -> str:
    if scope not in SCOPES:
        raise ReportError("Elige qué descargar: " + ", ".join(SCOPES) + ".")
    return scope


def _staff_names(db: Session) -> dict:
    return {i: (full or user) for i, full, user in db.query(StaffUser.id, StaffUser.full_name, StaffUser.username).all()}


def _full_name(first: Optional[str], last: Optional[str]) -> str:
    return " ".join(p for p in ((first or "").strip(), (last or "").strip()) if p)


def _phones(c: CrmContact) -> str:
    return " / ".join(p for p in ((c.phone or "").strip(), (c.mobile or "").strip()) if p)


# ------------------------------------------------------------------ columnas
CONTACT_COLS = [("Cuenta (código)", 14, "int"), ("Cuenta", 34, "text"), ("Nombre", 24, "text"), ("Apellidos", 24, "text"), ("Cargo", 24, "text"), ("Correo", 32, "text"),
                ("Teléfono", 18, "text"), ("Móvil", 18, "text"), ("Es el principal", 12, "text"), ("Archivado", 11, "text"), ("Notas", 40, "long"), ("Creado", 17, "datetime")]


def _contact_row(c: CrmContact, code, account_name) -> list:
    return [code, account_name, c.first_name, c.last_name, c.job_title, c.email, c.phone, c.mobile, yes_no(c.is_primary), yes_no(c.archived_at), c.notes, local_dt(c.created_at)]


# ------------------------------------------------------------------ cuentas
ACCOUNT_COLS = [("Código", 10, "int"), ("Cuenta", 36, "text"), ("Estado", 14, "text"), ("NIT", 16, "text"), ("Tipo de cuenta", 18, "text"), ("Categoría", 16, "text"),
                ("Industria", 18, "text"), ("Responsable", 22, "text"), ("Correo", 30, "text"), ("Teléfono", 18, "text"), ("Sitio web", 26, "text"),
                ("Dirección", 32, "text"), ("Ciudad", 16, "text"), ("Departamento", 16, "text"), ("País", 14, "text"),
                ("Dirección de envío", 32, "text"), ("Ciudad de envío", 16, "text"), ("País de envío", 14, "text"),
                ("Contacto de facturación", 24, "text"), ("Teléfono de facturación", 18, "text"), ("Condición de pago", 18, "text"), ("Días de pago", 10, "int"),
                ("Cierre de facturación", 18, "text"), ("% de agencia", 10, "pct"),
                ("Contacto principal", 26, "text"), ("Cargo del principal", 22, "text"), ("Correo del principal", 30, "text"), ("Teléfono del principal", 20, "text"),
                ("Contactos", 10, "int"), ("Oportunidades", 13, "int"), ("Abiertas", 10, "int"), ("Valor abierto (COP)", 18, "money"),
                ("Ganadas", 10, "int"), ("Valor ganado (COP)", 18, "money"), ("Perdidas", 10, "int"),
                ("Cliente de la plataforma", 24, "text"), ("Archivada", 11, "text"), ("Creada", 17, "datetime"), ("Actualizada", 17, "datetime"), ("Descripción", 50, "long")]


def _account_aggregates(db: Session, account_ids: Optional[list] = None) -> tuple:
    """(contactos por cuenta, contacto principal por cuenta, oportunidades por cuenta {outcome: [cuántas, suma COP]}). Tres consultas agrupadas, no una por fila."""
    contacts = dict(db.query(CrmContact.account_id, func.count(CrmContact.id)).filter(CrmContact.archived_at.is_(None)).group_by(CrmContact.account_id).all())
    primary = {c.account_id: c for c in db.query(CrmContact).filter(CrmContact.is_primary.is_(True), CrmContact.archived_at.is_(None)).all()}
    opps: dict = defaultdict(lambda: {"open": [0, 0], "won": [0, 0], "lost": [0, 0]})
    q = (db.query(CrmOpportunity.account_id, CrmOpportunity.outcome, CrmOpportunity.currency, func.count(CrmOpportunity.id), func.coalesce(func.sum(CrmOpportunity.amount), 0))
         .filter(CrmOpportunity.archived_at.is_(None)).group_by(CrmOpportunity.account_id, CrmOpportunity.outcome, CrmOpportunity.currency))
    for account_id, outcome, currency, n, total in q.all():
        slot = opps[account_id].setdefault(outcome, [0, 0])
        slot[0] += n
        if (currency or "COP") == "COP":
            slot[1] += float(total or 0)
    return contacts, primary, opps


def _accounts(db: Session, wb: Workbook, include_archived: bool, status: str, first_sheet: bool) -> int:
    staff = _staff_names(db)
    tenants = dict(db.query(Tenant.id, Tenant.name).all())
    contacts_n, primary, opps = _account_aggregates(db)
    q = db.query(CrmAccount)
    if not include_archived:
        q = q.filter(CrmAccount.archived_at.is_(None))
    if status:
        q = q.filter(CrmAccount.status == status)
    accounts = q.order_by(CrmAccount.code).all()

    def rows():
        for a in accounts:
            p = primary.get(a.id)
            o = opps.get(a.id) or {"open": [0, 0], "won": [0, 0], "lost": [0, 0]}
            yield [a.code, a.name, ACCOUNT_STATUS.get(a.status, a.status), a.nit, a.account_type, a.category, a.industry, staff.get(a.owner_staff_id), a.email, a.phone, a.website,
                   a.billing_address, a.billing_city, a.billing_state, a.billing_country, a.shipping_address, a.shipping_city, a.shipping_country,
                   a.billing_contact_name, a.billing_contact_phone, a.payment_term, a.payment_days, a.billing_close, float(a.agency_percent) if a.agency_percent is not None else None,
                   _full_name(p.first_name, p.last_name) if p else None, p.job_title if p else None, p.email if p else None, _phones(p) if p else None,
                   contacts_n.get(a.id, 0), sum(v[0] for v in o.values()), o["open"][0], o["open"][1], o["won"][0], o["won"][1], o["lost"][0],
                   tenants.get(a.tenant_id), yes_no(a.archived_at), local_dt(a.created_at), local_dt(a.updated_at), a.description]

    n = add_table(wb, "Cuentas", ACCOUNT_COLS, rows(), first=first_sheet, freeze_cols=2)
    return n


def _contacts_sheet(db: Session, wb: Workbook, include_archived: bool, account_status: str, first_sheet: bool, with_account: bool) -> int:
    """Hoja «Contactos». Con `with_account` (libro de contactos) lleva además estado, ciudad y responsable de la cuenta y cuántas oportunidades tiene el contacto."""
    staff = _staff_names(db)
    q = db.query(CrmContact, CrmAccount).join(CrmAccount, CrmAccount.id == CrmContact.account_id)
    if not include_archived:
        q = q.filter(CrmContact.archived_at.is_(None), CrmAccount.archived_at.is_(None))
    if account_status:
        q = q.filter(CrmAccount.status == account_status)
    opp_by_contact = dict(db.query(CrmOpportunity.primary_contact_id, func.count(CrmOpportunity.id)).filter(CrmOpportunity.primary_contact_id.isnot(None), CrmOpportunity.archived_at.is_(None))
                          .group_by(CrmOpportunity.primary_contact_id).all()) if with_account else {}
    pairs = q.order_by(CrmAccount.code, CrmContact.is_primary.desc(), CrmContact.id).all()
    if with_account:
        cols = CONTACT_COLS[:2] + [("Estado de la cuenta", 16, "text"), ("Ciudad de la cuenta", 16, "text"), ("Responsable de la cuenta", 22, "text")] + CONTACT_COLS[2:] + [("Oportunidades donde es el contacto", 16, "int")]

        def rows():
            for c, a in pairs:
                base = _contact_row(c, a.code, a.name)
                yield base[:2] + [ACCOUNT_STATUS.get(a.status, a.status), a.billing_city, staff.get(a.owner_staff_id)] + base[2:] + [opp_by_contact.get(c.id, 0)]
    else:
        cols = CONTACT_COLS

        def rows():
            for c, a in pairs:
                yield _contact_row(c, a.code, a.name)
    return add_table(wb, "Contactos", cols, rows(), first=first_sheet, freeze_cols=3 if with_account else 2)


# ------------------------------------------------------------------ oportunidades
OPP_COLS = [("Código", 10, "int"), ("Oportunidad", 36, "text"), ("Cuenta (código)", 14, "int"), ("Cuenta", 32, "text"), ("Embudo", 16, "text"), ("Etapa", 18, "text"),
            ("Resultado", 12, "text"), ("Monto", 16, "money"), ("Moneda", 9, "text"), ("Probabilidad", 12, "pct"), ("Cierre esperado", 15, "date"), ("Fecha del evento", 15, "date"),
            ("Ciudad", 16, "text"), ("Tipo", 16, "text"), ("Origen", 16, "text"), ("Responsable", 22, "text"), ("Contacto principal", 26, "text"), ("Correo del contacto", 30, "text"),
            ("Teléfono del contacto", 20, "text"), ("Siguiente paso", 30, "text"), ("Próxima actividad", 17, "datetime"), ("Días en la etapa", 11, "int"),
            ("Motivo de pérdida", 26, "text"), ("Cerrada el", 17, "datetime"), ("Evento (código)", 14, "text"), ("Evento", 30, "text"), ("Archivada", 11, "text"),
            ("Creada", 17, "datetime"), ("Actualizada", 17, "datetime"), ("Descripción", 50, "long")]


def _opportunities(db: Session, wb: Workbook, include_archived: bool, outcome: str, first_sheet: bool) -> int:
    staff = _staff_names(db)
    pipelines = dict(db.query(CrmPipeline.id, CrmPipeline.name).all())
    stages = dict(db.query(CrmStage.id, CrmStage.name).all())
    q = (db.query(CrmOpportunity, CrmAccount.code, CrmAccount.name, CrmContact, Event.event_code, Event.name)
         .join(CrmAccount, CrmAccount.id == CrmOpportunity.account_id)
         .outerjoin(CrmContact, CrmContact.id == CrmOpportunity.primary_contact_id)
         .outerjoin(Event, Event.id == CrmOpportunity.event_id))
    if not include_archived:
        q = q.filter(CrmOpportunity.archived_at.is_(None))
    if outcome:
        q = q.filter(CrmOpportunity.outcome == outcome)
    now = utcnow()

    def rows():
        for o, code, acc, c, ev_code, ev_name in q.order_by(CrmOpportunity.code).all():
            days = (now - o.stage_entered_at).days if o.stage_entered_at and o.outcome == "open" else None
            yield [o.code, o.name, code, acc, pipelines.get(o.pipeline_id), stages.get(o.stage_id), OUTCOME.get(o.outcome, o.outcome), float(o.amount or 0), o.currency, o.probability,
                   o.expected_close, o.event_start, o.city, o.opp_type, o.source, staff.get(o.owner_staff_id), _full_name(c.first_name, c.last_name) if c else None,
                   c.email if c else None, _phones(c) if c else None, o.next_step, local_dt(o.next_activity_at), days, o.lost_reason, local_dt(o.closed_at), ev_code, ev_name,
                   yes_no(o.archived_at), local_dt(o.created_at), local_dt(o.updated_at), o.description]

    return add_table(wb, "Oportunidades", OPP_COLS, rows(), first=first_sheet, freeze_cols=2)


# ------------------------------------------------------------------ tareas
TASK_COLS = [("Tipo", 12, "text"), ("Asunto", 40, "text"), ("Estado", 12, "text"), ("Prioridad", 11, "text"), ("Vence", 17, "datetime"), ("Vencida", 9, "text"),
             ("Recordatorio", 17, "datetime"), ("Hecha el", 17, "datetime"), ("Resultado", 24, "text"), ("Responsable", 22, "text"),
             ("Cuenta", 30, "text"), ("Contacto", 26, "text"), ("Oportunidad", 32, "text"), ("Lead", 26, "text"),
             ("Observación al cerrarla", 40, "long"), ("Descripción", 50, "long"), ("Creada por", 22, "text"), ("Creada", 17, "datetime"), ("Actualizada", 17, "datetime")]


def _tasks(db: Session, wb: Workbook, status: str, kind: str, first_sheet: bool) -> int:
    staff = _staff_names(db)
    q = (db.query(CrmActivity, CrmAccount.name, CrmContact, CrmOpportunity.code, CrmOpportunity.name, CrmLead)
         .outerjoin(CrmAccount, CrmAccount.id == CrmActivity.account_id)
         .outerjoin(CrmContact, CrmContact.id == CrmActivity.contact_id)
         .outerjoin(CrmOpportunity, CrmOpportunity.id == CrmActivity.opportunity_id)
         .outerjoin(CrmLead, CrmLead.id == CrmActivity.lead_id))
    if status:
        q = q.filter(CrmActivity.status == status)
    if kind:
        q = q.filter(CrmActivity.kind == kind)
    now = utcnow()

    def rows():
        for a, acc, c, opp_code, opp_name, lead in q.order_by(CrmActivity.due_at.is_(None), CrmActivity.due_at, CrmActivity.id).all():
            late = a.status == "planned" and a.due_at is not None and a.due_at < now
            yield [ACTIVITY_KINDS.get(a.kind, a.kind), a.subject, TASK_STATUS.get(a.status, a.status), PRIORITIES.get(a.priority or "normal", "Normal"), local_dt(a.due_at), yes_no(late),
                   local_dt(a.remind_at), local_dt(a.done_at), RESULTS.get(a.result) if a.result else None, staff.get(a.owner_staff_id), acc,
                   _full_name(c.first_name, c.last_name) if c else None, f"{opp_code} · {opp_name}" if opp_code is not None else None,
                   _full_name(lead.first_name, lead.last_name) if lead else None, a.done_note, a.description, staff.get(a.created_by_id), local_dt(a.created_at), local_dt(a.updated_at)]

    return add_table(wb, "Tareas", TASK_COLS, rows(), first=first_sheet, freeze_cols=2)


# ------------------------------------------------------------------ libro
def build(db: Session, scope: str, who: str, *, include_archived: bool = False, status: str = "", kind: str = "") -> tuple:
    """(libro de openpyxl, filas de la hoja principal). `status`: estado de la cuenta (cuentas y contactos), resultado (oportunidades: open|won|lost) o estado de la tarea (tareas)."""
    scope = clean_scope(scope)
    wb = Workbook()
    facts = [("Reporte", TITLES[scope]), ("Generado el", local_dt(utcnow())), ("Generado por", who)]
    notes = []
    if scope == "cuentas":
        if status and status not in ACCOUNT_STATUS:
            raise ReportError("Estado de cuenta no válido.")
        n = _accounts(db, wb, include_archived, status, True)
        m = _contacts_sheet(db, wb, include_archived, status, False, with_account=False)
        facts += [("Cuentas", n), ("Contactos", m)]
        notes = ["Hoja «Cuentas»: una fila por cuenta, con su contacto principal y cuántas oportunidades tiene.",
                 "Hoja «Contactos»: todos los contactos de esas cuentas, uno por fila (la cuenta va en las dos primeras columnas).",
                 "Los valores abiertos y ganados suman solo oportunidades en pesos (COP); las que están en otra moneda se ven una por una en el reporte de oportunidades."]
    elif scope == "contactos":
        if status and status not in ACCOUNT_STATUS:
            raise ReportError("Estado de cuenta no válido.")
        n = _contacts_sheet(db, wb, include_archived, status, True, with_account=True)
        facts += [("Contactos", n)]
        notes = ["Una fila por contacto, con el estado, la ciudad y el responsable de su cuenta."]
    elif scope == "oportunidades":
        if status and status not in OUTCOME:
            raise ReportError("Resultado no válido (open, won o lost).")
        n = _opportunities(db, wb, include_archived, status, True)
        facts += [("Oportunidades", n)]
        notes = ["Una fila por oportunidad. «Días en la etapa» solo se llena en las abiertas.", "Si la oportunidad ya se ganó, se ven el código y el nombre del evento que salió de ella."]
    else:
        if status and status not in TASK_STATUS_IN:
            raise ReportError("Estado de tarea no válido (planned, done o cancelled).")
        if kind and kind not in ACTIVITY_KINDS:
            raise ReportError("Tipo de tarea no válido.")
        n = _tasks(db, wb, status, kind, True)
        facts += [("Tareas", n)]
        notes = ["Una fila por llamada, tarea, reunión o nota. «Vencida» es Sí solo si sigue pendiente y su fecha ya pasó.", "Las columnas de cuenta, contacto, oportunidad y lead dicen a qué pertenece cada una."]
    filters = []
    if status:
        filters.append(f"estado = {status}")
    if kind:
        filters.append(f"tipo = {kind}")
    filters.append("incluye archivados" if include_archived and scope != "tareas" else ("sin archivados" if scope != "tareas" else "todas"))
    facts.append(("Filtros", ", ".join(filters)))
    if n >= 100_000:
        notes.append("El archivo llegó al tope de 100.000 filas por hoja: pide un filtro más estricto para ver el resto.")
    add_summary(wb, "Resumen", f"Reporte de {TITLES[scope].lower()} · Orum", facts, notes)
    return wb, n
