"""Reportes Excel de INVENTARIO y de ZONAS (30-nov-2026, pedido de Juan David): dos libros aparte, con la MISMA estructura del reporte de registro:
«Portada» → hoja principal (cada entrega / cada movimiento) → «Personas» (quién sí y quién no) → resumen → «Gráficos» → «Historial de cambios».

* Inventario: «Entregas» (con una columna «Alerta» si alguien pasó el límite por persona o repitió algo que no se repite), «Personas», «Inventario» (inicial / entregado / disponible).
* Zonas: «Movimientos», «Personas» (por dónde pasó cada una y si sigue dentro), «Zonas» (entradas, salidas, personas distintas, quién sigue dentro).
* «Historial de cambios» (los dos): los datos de las personas que se corrigieron después de registrarlas (los mismos del reporte de registro) y, en inventario, las entregas devueltas.

Lo que NO depende de la base (aritmética, gráficos, alertas) está en funciones puras que reciben listas de diccionarios, por eso se prueba sin base de datos. Sin datos personales en logs.
El reporte que ya existía en cada pantalla (`/inventory-report`, `/areas-report`) sigue igual: esto es el libro completo para la sección Estadísticas."""
import logging
import re
from collections import Counter, defaultdict

import pandas as pd
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app import person_history, report_book, report_charts, report_cover, subcat, testperson
from app.models import (
    AccessLog, AreaMovement, AuditAction, Event, EventArea, EventAttendee, InventoryDelivery, InventoryItem, StaffUser,
)
from app.reports import ACCENT_FILL, HEADER_FILL, HEADER_FONT, TITLE_FONT, _event_directory_users, _read_optional
from app.timeutil import to_local
from app.xlsafe import safe_cell, safe_frame

log = logging.getLogger("golden.report_extra")
TITLE_ROWS = 4          # cliente/cuenta, evento, código, fila en blanco (igual que «Reporte»)
HEADER_ROW = TITLE_ROWS + 1
METHOD_LABELS = {"cedula": "Cédula", "qr": "QR", "facial": "Rostro", "manual": "Manual"}
HISTORY_COLS = ["Fecha y hora", "Tipo de cambio", "Cédula", "Nombre", "Campo o ítem", "Valor anterior", "Valor nuevo", "Hecho por", "Origen"]
SEC_PEOPLE, SEC_TIME, SEC_STAFF = "Quién sí y quién no", "En el tiempo", "Quién lo hizo"


# ---------------------------------------------------------------------------------------------------- piezas puras
def yes_no(flag: bool) -> str:
    return "Sí" if flag else "No"


def _name(first, last) -> str:
    return f"{first or ''} {last or ''}".strip()


def _stamp(dt) -> str:
    return to_local(dt).strftime("%d/%m/%Y %H:%M") if dt else "—"


def _n(v: int) -> str:
    return f"{v:,}".replace(",", ".")


def effective_limit(item: dict, parent: dict | None):
    """Unidades por persona que mandan para este ítem: el del grupo si tiene uno (manda sobre sus subcategorías), si no el propio; None = sin límite."""
    if parent is not None and parent.get("max_per_person"):
        return parent["max_per_person"]
    return item.get("max_per_person") or None


def delivery_alerts(deliveries: list, items: dict) -> dict:
    """{id de la entrega: texto} de las entregas que no deberían existir: pasan el límite por persona del ítem (o de su grupo) o repiten un ítem que no se repite.
    `deliveries`: dicts con id, user_id, item_id, qty, batch_id, assignment_key; `items`: {id: {max_per_person, allow_repeat_delivery, parent_id}}. Las entregas de «la base lo define» (assignment_key)
    se saltan el límite: cada dependiente trae el suyo."""
    alerts = {}
    per_scope = defaultdict(int)          # (persona, ítem o grupo que manda) -> unidades
    scope_rows = defaultdict(list)
    batches = defaultdict(set)            # (persona, ítem) -> lotes distintos
    batch_rows = defaultdict(list)
    for d in deliveries:
        item = items.get(d["item_id"])
        if item is None or d.get("assignment_key"):
            continue
        parent = items.get(item.get("parent_id"))
        limit = effective_limit(item, parent)
        if limit:
            scope = item["parent_id"] if parent is not None and parent.get("max_per_person") else d["item_id"]
            per_scope[(d["user_id"], scope, limit)] += d["qty"]
            scope_rows[(d["user_id"], scope, limit)].append(d["id"])
        if item.get("allow_repeat_delivery") is False:
            batches[(d["user_id"], d["item_id"])].add(d["batch_id"])
            batch_rows[(d["user_id"], d["item_id"])].append(d["id"])
    for key, total in per_scope.items():
        if total > key[2]:
            for i in scope_rows[key]:
                alerts[i] = f"Supera el límite por persona ({key[2]}): recibió {total}"
    for key, ids in batches.items():
        if len(ids) > 1:
            for i in batch_rows[key]:
                alerts.setdefault(i, "Repetida: este ítem no se entrega dos veces a la misma persona")
    return alerts


def counter_spec(section, kind, title, counter: Counter, unit):
    """Gráfico de categorías (todas, de más a menos). None si no hay nada que contar."""
    if not counter:
        return None
    cats, vals = report_charts.top_with_others(counter)
    if kind == "doughnut" and len(cats) > report_charts.DONUT_MAX:
        kind = "barh"
    return {"section": section, "kind": kind, "title": title, "cats": cats, "vals": vals, "unit": unit}


def yes_no_spec(section, title, yes: int, no: int, unit="Personas"):
    if yes + no == 0:
        return None
    return {"section": section, "kind": "doughnut", "title": title, "cats": ["Sí", "No"], "vals": [yes, no], "unit": unit}


def time_specs(stamps: list, what: str, unit: str) -> list:
    """Por hora del día (columnas) y por día (línea; columnas si hay un solo día). `stamps`: [(datetime local, cantidad)]."""
    if not stamps:
        return []
    hours, days = Counter(), Counter()
    for dt, qty in stamps:
        hours[dt.hour] += qty
        days[dt.strftime("%Y-%m-%d")] += qty
    lo, hi = min(hours), max(hours)
    out = [{"section": SEC_TIME, "kind": "col", "title": f"{what} por hora del día", "cats": [f"{h:02d}:00" for h in range(lo, hi + 1)], "vals": [hours.get(h, 0) for h in range(lo, hi + 1)], "unit": unit}]
    keys = sorted(days)
    out.append({"section": SEC_TIME, "kind": "line" if len(keys) > 1 else "col", "title": f"{what} por día", "cats": [f"{k[8:10]}/{k[5:7]}" for k in keys], "vals": [days[k] for k in keys], "unit": unit})
    return out


def _clean(specs: list) -> list:
    return [s for s in specs if s]


def inventory_specs(*, registered: int, received_registered: int, units_by_item: Counter, people_by_item: Counter, stamps: list, units_by_staff: Counter, returned_by_item: Counter, changes: list) -> list:
    specs = _clean([
        yes_no_spec(SEC_PEOPLE, "Personas registradas que recibieron inventario: sí y no", received_registered, max(0, registered - received_registered)),
        counter_spec("Qué se entregó", "barh", "Unidades entregadas por ítem", units_by_item, "Unidades"),
        counter_spec("Qué se entregó", "barh", "Personas que recibieron cada ítem", people_by_item, "Personas"),
    ])
    specs += time_specs(stamps, "Unidades entregadas", "Unidades")
    specs += _clean([counter_spec(SEC_STAFF, "barh", "Unidades entregadas por quien entregó", units_by_staff, "Unidades"),
                     counter_spec("Historial de cambios de datos", "barh", "Entregas devueltas por ítem (unidades)", returned_by_item, "Unidades")])
    specs += [s for s in report_charts.change_specs([c for c in changes if c.get("kind") == "Dato de la persona"]) if s]
    return _order(specs)


def areas_specs(*, registered: int, passed_registered: int, entries_by_area: Counter, people_by_area: Counter, direction: Counter, method: Counter, stamps: list, by_staff: Counter, changes: list) -> list:
    specs = _clean([
        yes_no_spec(SEC_PEOPLE, "Personas registradas que pasaron por alguna zona: sí y no", passed_registered, max(0, registered - passed_registered)),
        counter_spec("Por zona", "barh", "Entradas por zona", entries_by_area, "Entradas"),
        counter_spec("Por zona", "barh", "Personas distintas por zona", people_by_area, "Personas"),
        counter_spec("Entradas y salidas", "doughnut", "Entradas y salidas", direction, "Movimientos"),
        counter_spec("Entradas y salidas", "doughnut", "Cómo se registró el movimiento", method, "Movimientos"),
    ])
    specs += time_specs(stamps, "Entradas", "Entradas")
    specs += _clean([counter_spec(SEC_STAFF, "barh", "Movimientos por quien los registró", by_staff, "Movimientos")])
    specs += [s for s in report_charts.change_specs(changes) if s]
    return _order(specs)


def _order(specs: list) -> list:
    seen = []
    for s in specs:
        if s["section"] not in seen:
            seen.append(s["section"])
    return sorted(specs, key=lambda s: seen.index(s["section"]))          # estable: cada sección junta, en el orden en que aparece


# ---------------------------------------------------------------------------------------------------- Excel
def _write_sheet(writer, frame: pd.DataFrame, sheet: str, event, tenant_name: str) -> None:
    """Hoja con el formato de «Reporte»: título (cliente, evento, código), encabezados con estilo, autofiltro, columnas a su contenido y primera fila fija."""
    headers = list(frame.columns)
    last = get_column_letter(max(1, len(headers)))
    safe_frame(frame).to_excel(writer, index=False, sheet_name=sheet, startrow=HEADER_ROW - 1)
    ws = writer.sheets[sheet]
    for i, text in enumerate([f"Cliente/Cuenta: {tenant_name}", f"Evento: {getattr(event, 'name', '')}", f"Código: {getattr(event, 'event_code', '')}"], start=1):
        ws.merge_cells(f"A{i}:{last}{i}")
        cell = ws.cell(row=i, column=1, value=safe_cell(text))
        cell.font = TITLE_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center")
        if i == 1:
            cell.fill = ACCENT_FILL
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=HEADER_ROW, column=col)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        longest = max([len(str(header))] + [len(str(v)) for v in frame[header] if v is not None])
        ws.column_dimensions[get_column_letter(col)].width = min(longest + 3, 45)
    ws.auto_filter.ref = f"A{HEADER_ROW}:{last}{HEADER_ROW + len(frame)}"
    ws.freeze_panes = f"A{HEADER_ROW + 1}"


def _write_history(writer, rows: list) -> None:
    frame = pd.DataFrame([[r.get(c, "") for c in HISTORY_COLS] for r in rows], columns=HISTORY_COLS)
    safe_frame(frame).to_excel(writer, index=False, sheet_name="Historial de cambios")
    ws = writer.sheets["Historial de cambios"]
    for col, header in enumerate(HISTORY_COLS, start=1):
        cell = ws.cell(row=1, column=col)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col)].width = min(max([len(header)] + [len(str(v)) for v in frame[header]]) + 3, 45)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HISTORY_COLS))}{len(frame) + 1}"
    ws.freeze_panes = "A2"


def _finish(writer, event, tenant_name: str, tenant_id: str, info: dict, specs: list, history_rows: list) -> None:
    """Gráficos, portada (la primera) e historial al libro. Cada adorno falla por separado sin tumbar el reporte."""
    book = writer.book
    try:
        report_charts.build_sheet(book, specs, title=info["charts_title"])
    except Exception:
        log.exception("no se pudieron armar los gráficos del reporte")
        if report_charts.SHEET in book.sheetnames:
            del book[report_charts.SHEET]
    cover = book.create_sheet("Portada", 0)
    try:
        logo, footer = report_book.cover_logos(event, _read_optional)
        report_cover.build_cover(cover, info["cover"], logo, footer)
    except Exception:
        log.exception("no se pudo armar la portada del reporte")
    if history_rows:
        _write_history(writer, history_rows)
    for ws in book.worksheets:
        ws.sheet_view.tabSelected = ws is cover
    book.active = 0


def _change_rows(db: Session, event) -> list:
    """Los datos de personas corregidos después de registrarlas (el mismo historial del reporte de registro), con las columnas del historial de estos reportes."""
    rows = []
    for c in person_history.event_rows(db, event):
        rows.append({"Fecha y hora": c["at_local"], "Tipo de cambio": "Dato de la persona", "Cédula": c["cedula"], "Nombre": c["name"], "Campo o ítem": c["label"],
                     "Valor anterior": c["old"], "Valor nuevo": c["new"], "Hecho por": c["by"], "Origen": c["source_label"], "kind": "Dato de la persona",
                     "label": c["label"], "at_local": c["at_local"], "_at": c["at"] or ""})
    return rows


def _people_base(db: Session, event, tenant_id: str):
    users = _event_directory_users(db, event.id, tenant_id)
    registered = {r[0] for r in db.query(AccessLog.user_id).filter(AccessLog.event_id == event.id, AccessLog.record_type != "Actualizado").distinct()}
    code_on = bool(event.code_enabled)
    codes = {a.user_id: (a.code or "") for a in db.query(EventAttendee.user_id, EventAttendee.code).filter(EventAttendee.event_id == event.id)} if code_on else {}
    code_on = code_on and any(codes.values())
    return users, registered, codes, code_on


def _staff_names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return {s.id: (s.full_name or s.username) for s in db.query(StaffUser.id, StaffUser.full_name, StaffUser.username).filter(StaffUser.id.in_(ids))} if ids else {}


def _sort_key(person_rows: list):
    """Primero quienes sí (la más reciente arriba), luego quienes no por apellido y nombre."""
    return sorted(person_rows, key=lambda r: ((0, -r["_last"].timestamp(), "") if r["_last"] else (1, 0, r["_sort"])))


def generate_inventory_report(db: Session, event_id: int, tenant_id: str, output_path: str, progress=None) -> None:
    progress = progress or (lambda *a, **k: None)
    progress("Leyendo las entregas", 5, 100, force=True)
    event = db.query(Event).filter(Event.id == event_id).first()
    tenant_name = event.tenant.name if event and event.tenant else tenant_id
    items = {i.id: i for i in db.query(InventoryItem).filter(InventoryItem.event_id == event_id).order_by(InventoryItem.id)}
    labels = {k: subcat.label_of(items, v) for k, v in items.items()}
    group_ids = {i.parent_id for i in items.values() if i.parent_id}
    meta = {i.id: {"max_per_person": i.max_per_person, "allow_repeat_delivery": i.allow_repeat_delivery, "parent_id": i.parent_id} for i in items.values()}
    rows = [d for d in db.query(InventoryDelivery).filter(InventoryDelivery.event_id == event_id).order_by(InventoryDelivery.delivered_at, InventoryDelivery.id) if not testperson.is_test(d.user_id)]
    users, registered, codes, code_on = _people_base(db, event, tenant_id)
    by_id = {u.id: u for u in users}
    staff = _staff_names(db, {d.delivered_by_staff_id for d in rows})
    alerts = delivery_alerts([{"id": d.id, "user_id": d.user_id, "item_id": d.item_id, "qty": d.qty, "batch_id": d.batch_id, "assignment_key": d.assignment_key} for d in rows], meta)

    progress("Armando las hojas", 35, 100, force=True)
    deliveries = []
    per_user = defaultdict(lambda: {"units": 0, "batches": set(), "first": None, "last": None, "items": Counter()})
    units_by_item, people_by_item, units_by_staff, stamps = Counter(), defaultdict(set), Counter(), []
    for d in rows:
        u = by_id.get(d.user_id)
        local = to_local(d.delivered_at)
        label = labels.get(d.item_id, "")
        line = [local.strftime("%Y-%m-%d"), local.strftime("%H:%M:%S"), d.user_id, _name(u.first_name, u.last_name) if u else ""]
        if code_on:
            line.append(codes.get(d.user_id, ""))
        line += [label, d.qty, staff.get(d.delivered_by_staff_id, ""), alerts.get(d.id, "")]
        deliveries.append((d.delivered_at, d.id, line))
        agg = per_user[d.user_id]
        agg["units"] += d.qty
        agg["batches"].add(d.batch_id)
        agg["first"] = d.delivered_at if agg["first"] is None else min(agg["first"], d.delivered_at)
        agg["last"] = d.delivered_at if agg["last"] is None else max(agg["last"], d.delivered_at)
        agg["items"][d.item_id] += d.qty
        units_by_item[label] += d.qty
        people_by_item[label].add(d.user_id)
        units_by_staff[staff.get(d.delivered_by_staff_id) or "Sin dato"] += d.qty
        stamps.append((local, d.qty))
    deliveries.sort(key=lambda t: (t[0], t[1]), reverse=True)          # la más reciente arriba, como en el reporte de registro
    delivery_cols = ["Fecha", "Hora", "Cédula", "Persona"] + (["Código de la persona"] if code_on else []) + ["Ítem", "Cantidad", "Entregado por", "Alerta"]
    delivery_frame = pd.DataFrame([t[2] for t in deliveries], columns=delivery_cols)
    if not delivery_frame["Alerta"].astype(bool).any():
        delivery_frame = delivery_frame.drop(columns=["Alerta"])          # sin alertas la columna sobra

    leaf_with_delivery = [i for i in items if i not in group_ids and any(i in a["items"] for a in per_user.values())]
    people = []
    for u in users:
        agg = per_user.get(u.id)
        row = {"Cédula": u.id, "Nombres": (u.first_name or "").upper(), "Apellidos": (u.last_name or "").upper()}
        if code_on:
            row["Código de la persona"] = codes.get(u.id, "")
        row["Registrado"] = yes_no(u.id in registered)
        row["¿Recibió inventario?"] = yes_no(agg is not None)
        row["Entregas"] = len(agg["batches"]) if agg else 0
        row["Unidades"] = agg["units"] if agg else 0
        row["Primera entrega"] = _stamp(agg["first"]) if agg else ""
        row["Última entrega"] = _stamp(agg["last"]) if agg else ""
        for i in leaf_with_delivery:
            row[labels[i]] = agg["items"].get(i, 0) if agg else 0
        people.append({"row": row, "_last": agg["last"] if agg else None, "_sort": f"{u.last_name or ''} {u.first_name or ''}".lower()})
    people_frame = pd.DataFrame([p["row"] for p in _sort_key(people)])
    if people_frame.empty:
        people_frame = pd.DataFrame(columns=["Cédula", "Nombres", "Apellidos", "Registrado", "¿Recibió inventario?", "Entregas", "Unidades", "Primera entrega", "Última entrega"])

    delivered = Counter()
    for d in rows:
        delivered[d.item_id] += d.qty
    kids = defaultdict(list)
    for i in items.values():
        if i.parent_id:
            kids[i.parent_id].append(i)
    stock = []
    for i in items.values():
        group = i.id in kids
        ini = sum(c.initial_qty for c in kids[i.id]) if group else i.initial_qty
        ent = sum(delivered.get(c.id, 0) for c in kids[i.id]) if group else delivered.get(i.id, 0)
        stock.append([labels[i.id] + (" (total del grupo)" if group else ""), ini, ent, ini - ent, f"{round(100 * ent / ini)} %" if ini else "—",
                      i.max_per_person if i.max_per_person else "Sin límite", "Archivado" if i.archived_at else "Activo"])
    stock_frame = pd.DataFrame(stock, columns=["Ítem", "Cantidad inicial", "Entregado", "Disponible", "% entregado", "Límite por persona", "Estado"])

    progress("Armando el historial y los gráficos", 60, 100, force=True)
    changes = _change_rows(db, event)
    returned_by_item = Counter()
    audits = db.query(AuditAction).filter(AuditAction.entity == "inventory_delivery", AuditAction.action == "revert", AuditAction.detail.like(f"evento {event_id} ·%")).order_by(AuditAction.at).all()
    actors = _staff_names(db, {a.actor_id for a in audits})
    for a in audits:
        qty = re.search(r"cantidad (\d+)", a.detail or "")
        qty = int(qty.group(1)) if qty else 1
        returned_by_item[a.entity_name or "Sin dato"] += qty
        changes.append({"Fecha y hora": to_local(a.at).strftime("%d/%m/%Y %H:%M"), "Tipo de cambio": "Entrega devuelta", "Cédula": "", "Nombre": "", "Campo o ítem": a.entity_name or "",
                        "Valor anterior": f"{qty} entregada(s)", "Valor nuevo": "Devuelta al inventario", "Hecho por": actors.get(a.actor_id, ""), "Origen": "Devolución", "kind": "Entrega devuelta", "_at": a.at.isoformat()})
    changes.sort(key=lambda c: c["_at"])
    reg_people = [u for u in users if u.id in registered]
    received_reg = sum(1 for u in reg_people if u.id in per_user)
    specs = inventory_specs(registered=len(reg_people), received_registered=received_reg, units_by_item=units_by_item, people_by_item=Counter({k: len(v) for k, v in people_by_item.items()}),
                            stamps=stamps, units_by_staff=units_by_staff, returned_by_item=returned_by_item, changes=changes)
    firsts = [a["first"] for a in per_user.values()]
    lasts = [a["last"] for a in per_user.values()]
    cover = {**report_book.event_info(event, tenant_name), "title": "REPORTE DE INVENTARIO",
             "kpis": [("Personas en la base", _n(len(users))), ("Registradas", _n(len(reg_people))), ("Recibieron inventario", _n(len(per_user))), ("Registradas sin recibir", _n(len(reg_people) - received_reg))],
             "kpis2": [("Unidades entregadas", _n(sum(a["units"] for a in per_user.values()))), ("Entregas", _n(sum(len(a["batches"]) for a in per_user.values()))),
                       ("Primera entrega", _stamp(min(firsts)) if firsts else "—"), ("Última entrega", _stamp(max(lasts)) if lasts else "—")]}
    progress("Armando el Excel", 80, 100, force=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        _write_sheet(writer, delivery_frame, "Entregas", event, tenant_name)
        _write_sheet(writer, people_frame, "Personas", event, tenant_name)
        _write_sheet(writer, stock_frame, "Inventario", event, tenant_name)
        _finish(writer, event, tenant_name, tenant_id, {"cover": cover, "charts_title": "Gráficos del reporte de inventario"}, specs, changes)


def generate_areas_report(db: Session, event_id: int, tenant_id: str, output_path: str, progress=None) -> None:
    progress = progress or (lambda *a, **k: None)
    progress("Leyendo los movimientos", 5, 100, force=True)
    event = db.query(Event).filter(Event.id == event_id).first()
    tenant_name = event.tenant.name if event and event.tenant else tenant_id
    areas = {a.id: a for a in db.query(EventArea).filter(EventArea.event_id == event_id).order_by(EventArea.id)}
    labels = {k: subcat.label_of(areas, v) for k, v in areas.items()}
    group_ids = {a.parent_id for a in areas.values() if a.parent_id}
    moves = [m for m in db.query(AreaMovement).filter(AreaMovement.event_id == event_id).order_by(AreaMovement.timestamp, AreaMovement.id) if not testperson.is_test(m.user_id)]
    users, registered, codes, code_on = _people_base(db, event, tenant_id)
    by_id = {u.id: u for u in users}
    staff = _staff_names(db, {m.registered_by_staff_id for m in moves})

    progress("Armando las hojas", 35, 100, force=True)
    lines = []
    per_user = defaultdict(lambda: {"in": 0, "out": 0, "areas": Counter(), "first": None, "last": None})
    per_area = defaultdict(lambda: {"in": 0, "out": 0, "people": set(), "first": None, "last": None, "state": {}, "per_person": Counter()})
    direction, method, by_staff, stamps = Counter(), Counter(), Counter(), []
    for m in moves:
        u = by_id.get(m.user_id)
        local = to_local(m.timestamp)
        inbound = m.direction == "in"
        move_label = "Entrada" if inbound else "Salida"
        line = [local.strftime("%Y-%m-%d"), local.strftime("%H:%M:%S"), labels.get(m.area_id, ""), m.user_id, _name(u.first_name, u.last_name) if u else ""]
        if code_on:
            line.append(codes.get(m.user_id, ""))
        line += [move_label, METHOD_LABELS.get(m.method or "", m.method or ""), staff.get(m.registered_by_staff_id, "")]
        lines.append((m.timestamp, m.id, line))
        agg, ar = per_user[m.user_id], per_area[m.area_id]
        agg["in" if inbound else "out"] += 1
        agg["first"] = m.timestamp if agg["first"] is None else min(agg["first"], m.timestamp)
        agg["last"] = m.timestamp if agg["last"] is None else max(agg["last"], m.timestamp)
        ar["in" if inbound else "out"] += 1
        ar["people"].add(m.user_id)
        ar["first"] = m.timestamp if ar["first"] is None else min(ar["first"], m.timestamp)
        ar["last"] = m.timestamp if ar["last"] is None else max(ar["last"], m.timestamp)
        ar["state"][m.user_id] = inbound          # los movimientos vienen en orden: queda el último
        direction[move_label] += 1
        method[METHOD_LABELS.get(m.method or "", m.method or "Sin dato") or "Sin dato"] += 1
        by_staff[staff.get(m.registered_by_staff_id) or "Sin dato"] += 1
        if inbound:
            agg["areas"][m.area_id] += 1
            ar["per_person"][m.user_id] += 1
            stamps.append((local, 1))
    lines.sort(key=lambda t: (t[0], t[1]), reverse=True)
    move_cols = ["Fecha", "Hora", "Zona", "Cédula", "Persona"] + (["Código de la persona"] if code_on else []) + ["Movimiento", "Método", "Registrado por"]
    move_frame = pd.DataFrame([t[2] for t in lines], columns=move_cols)

    leaf_with_moves = [i for i in areas if i not in group_ids and per_area[i]["in"] + per_area[i]["out"] > 0]
    people = []
    for u in users:
        agg = per_user.get(u.id)
        inside = [labels[i] for i in leaf_with_moves if per_area[i]["state"].get(u.id)]
        row = {"Cédula": u.id, "Nombres": (u.first_name or "").upper(), "Apellidos": (u.last_name or "").upper()}
        if code_on:
            row["Código de la persona"] = codes.get(u.id, "")
        row["Registrado"] = yes_no(u.id in registered)
        row["¿Pasó por alguna zona?"] = yes_no(agg is not None)
        row["Entradas"] = agg["in"] if agg else 0
        row["Salidas"] = agg["out"] if agg else 0
        row["Zonas distintas"] = len(agg["areas"]) if agg else 0
        row["Primer movimiento"] = _stamp(agg["first"]) if agg else ""
        row["Último movimiento"] = _stamp(agg["last"]) if agg else ""
        row["Sigue dentro de"] = ", ".join(inside)
        for i in leaf_with_moves:
            row[f"Entradas · {labels[i]}"] = agg["areas"].get(i, 0) if agg else 0
        people.append({"row": row, "_last": agg["last"] if agg else None, "_sort": f"{u.last_name or ''} {u.first_name or ''}".lower()})
    people_frame = pd.DataFrame([p["row"] for p in _sort_key(people)])
    if people_frame.empty:
        people_frame = pd.DataFrame(columns=["Cédula", "Nombres", "Apellidos", "Registrado", "¿Pasó por alguna zona?", "Entradas", "Salidas", "Zonas distintas", "Primer movimiento", "Último movimiento", "Sigue dentro de"])
    if not people_frame["Sigue dentro de"].astype(bool).any():
        people_frame = people_frame.drop(columns=["Sigue dentro de"])

    kids = defaultdict(list)
    for a in areas.values():
        if a.parent_id:
            kids[a.parent_id].append(a.id)
    zone_rows = []
    for a in areas.values():
        group = a.id in kids
        ids = [a.id] + kids.get(a.id, [])
        people_set = set().union(*(per_area[i]["people"] for i in ids))
        ent, sal = sum(per_area[i]["in"] for i in ids), sum(per_area[i]["out"] for i in ids)
        inside = sum(1 for p in people_set if any(per_area[i]["state"].get(p) for i in ids))
        over = sum(1 for p in people_set if a.max_per_person and sum(per_area[i]["per_person"].get(p, 0) for i in ids) > a.max_per_person)
        firsts = [per_area[i]["first"] for i in ids if per_area[i]["first"]]
        lasts = [per_area[i]["last"] for i in ids if per_area[i]["last"]]
        zone_rows.append([labels[a.id] + (" (total del grupo)" if group else ""), ent, sal, len(people_set), inside, _stamp(min(firsts)) if firsts else "", _stamp(max(lasts)) if lasts else "",
                          a.max_per_person or "Sin límite", over if a.max_per_person else "", "Archivada" if a.archived_at else "Activa"])
    zone_frame = pd.DataFrame(zone_rows, columns=["Zona", "Entradas", "Salidas", "Personas distintas", "Dentro ahora", "Primer movimiento", "Último movimiento", "Entradas permitidas por persona", "Personas que pasaron el límite", "Estado"])
    if not (zone_frame["Personas que pasaron el límite"] != "").any():
        zone_frame = zone_frame.drop(columns=["Personas que pasaron el límite"])

    progress("Armando el historial y los gráficos", 60, 100, force=True)
    changes = _change_rows(db, event)
    reg_people = [u for u in users if u.id in registered]
    passed_reg = sum(1 for u in reg_people if u.id in per_user)
    specs = areas_specs(registered=len(reg_people), passed_registered=passed_reg, entries_by_area=Counter({labels[i]: per_area[i]["in"] for i in leaf_with_moves if per_area[i]["in"]}),
                        people_by_area=Counter({labels[i]: len(per_area[i]["people"]) for i in leaf_with_moves}), direction=direction, method=method, stamps=stamps, by_staff=by_staff, changes=changes)
    firsts = [a["first"] for a in per_user.values()]
    lasts = [a["last"] for a in per_user.values()]
    cover = {**report_book.event_info(event, tenant_name), "title": "REPORTE DE ZONAS",
             "kpis": [("Personas en la base", _n(len(users))), ("Registradas", _n(len(reg_people))), ("Pasaron por zonas", _n(len(per_user))), ("Registradas sin pasar", _n(len(reg_people) - passed_reg))],
             "kpis2": [("Movimientos", _n(len(moves))), ("Zonas con movimiento", _n(len(leaf_with_moves))),
                       ("Primer movimiento", _stamp(min(firsts)) if firsts else "—"), ("Último movimiento", _stamp(max(lasts)) if lasts else "—")]}
    progress("Armando el Excel", 80, 100, force=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        _write_sheet(writer, move_frame, "Movimientos", event, tenant_name)
        _write_sheet(writer, people_frame, "Personas", event, tenant_name)
        _write_sheet(writer, zone_frame, "Zonas", event, tenant_name)
        _finish(writer, event, tenant_name, tenant_id, {"cover": cover, "charts_title": "Gráficos del reporte de zonas"}, specs, changes)


def available(db: Session, event_id: int) -> dict:
    """¿Qué reportes extra tiene sentido ofrecer? Solo si el evento ya tiene entregas de inventario o movimientos de zonas (sin contar la persona de prueba)."""
    def has(model) -> bool:
        return db.query(model.id).filter(model.event_id == event_id, model.user_id != testperson.TEST_ID).first() is not None
    return {"inventario": has(InventoryDelivery), "zonas": has(AreaMovement)}
