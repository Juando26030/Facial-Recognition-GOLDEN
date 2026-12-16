from app.storage import get_storage, key_of
from app.xlsafe import safe_cell, safe_frame
from app.timeutil import to_local
import io
import logging
import os

import pandas as pd
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app import person_space
from app import category_rules, person_history, report_book, testperson
from app.models import User, AccessLog, EventAttendee, Event, EventFieldConfig, StaffUser

log = logging.getLogger("golden.reports")
ORIGIN_LABELS = {"base": "Base (Excel)", "manual": "Creado nuevo", "autoregistro": "Autoregistro"}      # B1 (0073); sin dato = «Desconocido»

# Sprint 2.4 Fase 16 (2026-09-17, pedido explícito): reemplaza el reporte de formato fijo/legacy
# (columnas "Tipo_Pago"/"usuario"/etc, pensadas para un integrador externo que ya no aplica) por
# uno dinámico: solo las columnas que de verdad se usaron en ESTE evento, con el nombre real de
# cada opcional, más el "Tipo de Registro" (de dónde salió cada acreditación) y la hora exacta con
# segundos — pensado para mandarse directo al cliente, con formato de Excel real (encabezados con
# estilo, autofiltro, un título arriba con cliente/evento/código).
REGISTRATION_METHOD_LABELS = {
    "tradicional": "Tradicional",
    "autoregistro": "Autoregistro",
    "biometrico": "Biométrico",
    "qr": "QR",
    "rostro_autoservicio": "Rostro (autoservicio)",
}

# (clave del campo, encabezado). id/first_name/last_name son la identidad — siempre van, tengan
# dato o no (una fila sin nombre igual necesita esas 3 columnas para ubicarla). El resto solo
# aparece si AL MENOS una persona de este evento trae un valor real ahí.
BASE_FIELDS = [
    ("id", "Cédula"),
    ("first_name", "Nombres"),
    ("last_name", "Apellidos"),
    ("code", "Código de la persona"),  # 28-nov-2026: solo si el evento usa código (Parámetros › Campos) y alguien lo tiene; viene de EventAttendee.code
    ("role", "Cargo"),
    ("entity", "Entidad"),
    ("phone", "Teléfono"),
    ("email", "Correo Electrónico"),
    ("opt_1", "Tipo de Asistente"),
    ("categories", "Categoría"),  # ítem 14: solo sale si alguien tiene categoría en este evento
    ("certificate", "Certificado"),  # ítem 5: solo sale si el evento tiene el módulo de certificados activo
]
ALWAYS_INCLUDED_BASE_KEYS = {"id", "first_name", "last_name"}
UPPERCASE_KEYS = {"first_name", "last_name", "entity", "role"}

HEADER_FILL = PatternFill(start_color="0A0E2E", end_color="0A0E2E", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FONT = Font(bold=True, size=13, color="0A0E2E")
ACCENT_FILL = PatternFill(start_color="D4AF37", end_color="D4AF37", fill_type="solid")


def _event_directory_users(db: Session, event_id: int, tenant_id: str):
    """Mismo universo que el Directorio/Estadísticas de ESE evento (EventAttendee ∪ AccessLog
    filtrados por event_id) — no todo el tenant. Réplica local de la misma lógica que
    app/routers/stats.py: _event_directory_users, para no cruzar imports entre app/reports.py y
    app/routers/* (capas separadas a propósito en este proyecto)."""
    attendee_ids = {a.user_id for a in db.query(EventAttendee).filter(EventAttendee.event_id == event_id)}
    log_ids = {l.user_id for l in db.query(AccessLog).filter(AccessLog.event_id == event_id)}
    all_ids = testperson.drop_test(attendee_ids | log_ids)          # la persona de prueba nunca sale en el reporte
    if not all_ids:
        return []
    space = person_space.space_of_event_id(db, event_id)          # opción B: la base de personas de ESTE evento (o de su super evento)
    return db.query(User).filter(User.tenant_id == tenant_id, User.space_key == space, User.id.in_(all_ids)).all()


# Columnas que nunca se quitan aunque estén vacías: identifican a la persona y su estado.
PRUNE_PROTECTED = {"Cédula", "Nombres", "Apellidos", "Origen de carga", "Estado"}
NOT_REGISTERED_LABEL = "No registrado"
SHEET_REGISTERED = "Personas registradas"
SHEET_NOT_REGISTERED = "Personas no registradas"


def prune_unused_columns(df: "pd.DataFrame", protected=PRUNE_PROTECTED) -> "pd.DataFrame":
    """Quita las columnas en las que NINGUNA persona tiene dato (vacío, espacios, o «No registrado» en «Tipo de Registro» cuando nadie se registró). Pura: no toca la base."""
    keep = []
    for col in df.columns:
        if col in protected:
            keep.append(col)
            continue
        values = [v for v in df[col] if _has_value(v)]
        if col == "Tipo de Registro":
            values = [v for v in values if v != NOT_REGISTERED_LABEL]
        if values:
            keep.append(col)
    return df[keep]


def _has_value(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    return True


def _read_optional(key) -> "bytes | None":
    """Bytes de un archivo del almacenamiento o None si no existe / no se puede leer (un logo que falta nunca rompe el reporte). Usa `get` directo: sin `exists` ni `list`."""
    if not key:
        return None
    try:
        return get_storage().get(key)
    except Exception:
        return None


class ReportManager:
    @staticmethod
    def generate_excel_report(db: Session, event_id: int, tenant_id: str, output_path: str, progress=None):
        progress = progress or (lambda *a, **k: None)
        progress("Leyendo las personas del evento", 5, 100, force=True)
        event = db.query(Event).filter(Event.id == event_id).first()
        optional_labels = sorted(event.get_optional_labels().items(), key=lambda kv: int(kv[0].split("_")[1])) if event else []
        # Etiquetas propias de este evento (Parámetros, ítem 3a) — solo cambian el encabezado.
        config_rows = db.query(EventFieldConfig).filter(EventFieldConfig.event_id == event_id).all()
        custom = {r.field_key: r.label for r in config_rows if r.label}
        field_types = {r.field_key: r.field_type for r in config_rows}
        optional_labels = [(k, custom.get(k, label)) for k, label in optional_labels]
        users = _event_directory_users(db, event_id, tenant_id)

        # Primer log de REGISTRO real por persona (excluye "Actualizado" — esas son ediciones de
        # perfil, no una acreditación; si el primer log de alguien fuera un "Actualizado" viejo, el
        # reporte terminaría mostrando una hora de edición como si fuera la hora de llegada).
        logs = (
            db.query(AccessLog)
            .filter(AccessLog.event_id == event_id, AccessLog.record_type != "Actualizado")
            .order_by(AccessLog.user_id, AccessLog.timestamp)
            .all()
        )
        first_log_by_user = {}
        for log in logs:
            first_log_by_user.setdefault(log.user_id, log)

        categories_by_user = {a.user_id: ", ".join(category_rules.keep(a.get_categories(), True)) for a in db.query(EventAttendee).filter(EventAttendee.event_id == event_id)}
        certificate_by_user = {a.user_id: bool(a.certificate) for a in db.query(EventAttendee).filter(EventAttendee.event_id == event_id)}
        code_by_user = {a.user_id: (a.code or "") for a in db.query(EventAttendee.user_id, EventAttendee.code).filter(EventAttendee.event_id == event_id)} if event and event.code_enabled else {}
        origin_by_user = {a.user_id: a.origin for a in db.query(EventAttendee.user_id, EventAttendee.origin).filter(EventAttendee.event_id == event_id)}      # B1
        new_by_user = {lg.user_id for lg in logs if lg.record_type == "Nuevo"}
        staff_names = {s.id: (s.full_name or s.username) for s in db.query(StaffUser.id, StaffUser.full_name, StaffUser.username)
                       .filter(StaffUser.id.in_({lg.registered_by_staff_id for lg in first_log_by_user.values() if lg.registered_by_staff_id} or {0}))}
        certificates_on = bool(event and event.certificates_enabled)
        raw_rows = []
        for user in users:
            raw_rows.append({
                "id": user.id, "first_name": user.first_name, "last_name": user.last_name,
                "role": user.role, "entity": user.entity, "phone": user.phone,
                "email": user.email, "opt_1": user.opt_1, "categories": categories_by_user.get(user.id, ""), "code": code_by_user.get(user.id, ""),
                "certificate": ("Sí" if certificate_by_user.get(user.id) else "No") if certificates_on else "",
                "extras": user.get_extras(),
                "log": first_log_by_user.get(user.id),
            })

        # Bug real corregido (2026-09-17): un evento sin nadie en el directorio todavía (recién
        # creado, o con un roster que aún no llegó) da raw_rows=[] — ninguna columna "opcional"
        # calificaría como usada, así que solo quedan las de identidad. El bug de fondo era más
        # abajo: pd.DataFrame([]) (lista vacía de filas) no tiene columnas SIN IMPORTAR qué diga
        # esta lista, rompiendo get_column_letter(0) — hay que pasarle `columns=` explícito.
        base_columns = [
            (key, custom.get(key, label)) for key, label in BASE_FIELDS
            if field_types.get(key) != "deleted" and (key in ALWAYS_INCLUDED_BASE_KEYS or any(_has_value(row[key]) for row in raw_rows))      # B2: un campo borrado no sale
        ]
        # Firmas (ítem 10): un archivo PNG por evento/persona/campo, ver routers/signatures.py. Se listan UNA vez (una sola petición al almacenamiento) en vez de
        # preguntar por cada persona: con miles de personas, un `exists()` por fila en Cloud Storage eran decenas de segundos (medido 23-oct-2026).
        signature_present = set(get_storage().list(key_of(tenant_id, "signatures", event_id))) if any(field_types.get(k) == "signature" for k, _ in optional_labels) else set()

        def _signature_file(user_id, key):
            sig_key = key_of(tenant_id, "signatures", event_id, f"{user_id}__{key}.png")
            return sig_key if sig_key in signature_present else None

        def _column_used(key):
            if field_types.get(key) == "signature":
                return any(_signature_file(row["id"], key) for row in raw_rows)
            return any(_has_value(row["extras"].get(key)) for row in raw_rows)

        optional_columns = [(key, label) for key, label in optional_labels if _column_used(key)]
        signature_keys = {key for key, _ in optional_columns if field_types.get(key) == "signature"}
        from app import dependents as deps_mod          # 0161: campo «Dependientes» (cuántos) y hoja con el detalle, si el evento tiene esa base
        dep_counts = deps_mod.counts_by_holder(db, event) if event and deps_mod.has_dependents(db, event.id) else None
        dep_header = [custom.get("dependents", "Dependientes")] if dep_counts is not None else []
        all_headers = [label for _, label in base_columns] + [label for _, label in optional_columns] + dep_header + \
            ["Origen de carga", "Estado", "Tipo de Registro", "Fecha de Registro", "Hora de Registro", "Registrado por"]

        progress("Armando las filas", 35, 100, force=True)
        data = []
        for row in raw_rows:
            out = {}
            for key, label in base_columns:
                value = row[key] or ""
                out[label] = value.upper() if key in UPPERCASE_KEYS and isinstance(value, str) else value
            for key, label in optional_columns:
                if key in signature_keys:
                    out[label] = "Firmado" if _signature_file(row["id"], key) else ""
                elif field_types.get(key) == "boolean":
                    raw = str(row["extras"].get(key, "")).strip().lower()
                    out[label] = "Sí" if raw == "true" else "No" if raw == "false" else ""  # sin elegir = vacío
                elif field_types.get(key) == "consent":
                    out[label] = "Sí" if str(row["extras"].get(key, "")).strip().lower() == "true" else "No"
                else:
                    out[label] = row["extras"].get(key, "")

            if dep_header:
                out[dep_header[0]] = dep_counts.get(row["id"], 0)
            log = row["log"]
            origin = origin_by_user.get(row["id"]) or ("manual" if row["id"] in new_by_user else None)
            out["Origen de carga"] = ORIGIN_LABELS.get(origin, "Desconocido")                    # B1: el origen no cambia con el estado
            out["Estado"] = "Registrado" if log else "No registrado"
            out["Registrado por"] = staff_names.get(log.registered_by_staff_id, "") if log and log.registered_by_staff_id else ""
            if log:
                out["Tipo de Registro"] = REGISTRATION_METHOD_LABELS.get(log.registration_method, log.registration_method or "Sin especificar")
                local = to_local(log.timestamp)  # la base guarda UTC; el reporte se lee en hora local (Sprint 4)
                out["Fecha de Registro"] = local.strftime("%Y-%m-%d")
                out["Hora de Registro"] = local.strftime("%H:%M:%S")
            else:
                out["Tipo de Registro"] = "No registrado"
                out["Fecha de Registro"] = ""
                out["Hora de Registro"] = ""
            data.append(out)

        # Orden de las filas (17-nov-2026): primero las registradas, de la última a la primera registrada; al final las no registradas (por apellido y nombre).
        paired = sorted(zip(data, raw_rows), key=lambda p: ((0, -p[1]["log"].timestamp.timestamp(), "") if p[1]["log"] else (1, 0, f"{p[1]['last_name'] or ''} {p[1]['first_name'] or ''}".lower())))
        data, raw_rows = [d for d, _ in paired], [r for _, r in paired]

        progress("Armando el Excel", 60, 100, force=True)
        df = pd.DataFrame(data, columns=all_headers)          # tabla completa: la usan la portada y los gráficos aunque se quiten columnas vacías en las hojas
        TITLE_ROWS = 4  # cliente/cuenta, evento, código, fila en blanco
        header_row = TITLE_ROWS + 1
        tenant_name = event.tenant.name if event and event.tenant else tenant_id

        keep_columns = list(prune_unused_columns(df).columns)          # se quitan SOLO las columnas que nadie usó en todo el evento; el resto va igual en las tres hojas

        def write_report_sheet(writer, frame, rows, sheet_name):
            """Escribe una hoja con el formato del «Reporte» (título, encabezados, autofiltro, firmas). `rows` = filas crudas en el mismo orden que `frame`."""
            frame = frame[keep_columns]          # las tres hojas llevan las MISMAS columnas
            headers = list(frame.columns)
            last_col_letter = get_column_letter(len(headers))
            safe_frame(frame).to_excel(writer, index=False, sheet_name=sheet_name, startrow=header_row - 1)
            ws = writer.sheets[sheet_name]

            # Título arriba de la tabla (2026-09-17, pedido explícito): nombre del cliente/cuenta,
            # nombre del evento y código — para que quien reciba el Excel sepa de qué es sin
            # tener que preguntar, ya que se manda directo al cliente.
            title_lines = [
                f"Cliente/Cuenta: {tenant_name}",
                f"Evento: {event.name if event else ''}",
                f"Código: {event.event_code if event else ''}",
            ]
            for i, text in enumerate(title_lines, start=1):
                ws.merge_cells(f"A{i}:{last_col_letter}{i}")
                cell = ws.cell(row=i, column=1, value=safe_cell(text))
                cell.font = TITLE_FONT
                cell.alignment = Alignment(horizontal="left", vertical="center")
                if i == 1:
                    cell.fill = ACCENT_FILL

            # Encabezados con estilo + autofiltro + ancho de columna según el contenido real.
            for col_idx, header in enumerate(headers, start=1):
                cell = ws.cell(row=header_row, column=col_idx)
                cell.fill = HEADER_FILL
                cell.font = HEADER_FONT
                cell.alignment = Alignment(horizontal="center", vertical="center")

                max_len = len(str(header))
                for value in frame[header]:
                    max_len = max(max_len, len(str(value)) if value is not None else 0)
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 3, 45)

            # Firmas: la imagen queda pegada en la celda de esa persona (fila más alta para verla).
            for key, label in optional_columns:
                if key not in signature_keys or label not in headers:
                    continue
                col_idx = headers.index(label) + 1
                ws.column_dimensions[get_column_letter(col_idx)].width = 24
                for offset, row in enumerate(rows, start=1):
                    sig = _signature_file(row["id"], key)
                    if not sig:
                        continue
                    img = XLImage(io.BytesIO(get_storage().get(sig)))
                    img.width, img.height = 150, 56
                    ws.add_image(img, f"{get_column_letter(col_idx)}{header_row + offset}")
                    ws.row_dimensions[header_row + offset].height = 46

            last_data_row = header_row + len(frame)
            ws.auto_filter.ref = f"A{header_row}:{last_col_letter}{last_data_row}"
            ws.freeze_panes = f"A{header_row + 1}"

        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            write_report_sheet(writer, df, raw_rows, "Reporte")

            # Fase 10 E: el libro queda «Portada» → «Reporte» → «Gráficos» → «Historial de cambios» (esta última solo si hubo cambios de datos después del registro).
            changes = person_history.event_rows(db, event) if event else []
            try:
                report_book.decorate(writer.book, event, tenant_name, tenant_id, df, {label: field_types.get(key) for key, label in optional_columns}, changes, _read_optional, sheet_cols=keep_columns, header_row=header_row)
            except Exception:          # la portada y los gráficos son un adorno: si fallan, el reporte (lo importante) sale igual
                log.exception("no se pudo armar la portada o los gráficos del reporte")
            if changes:
                hist_cols = ["Cédula", "Nombre", "Campo", "Valor anterior", "Valor nuevo", "Modificado por", "Fecha y hora", "Origen"]
                hist = pd.DataFrame([[c["cedula"], c["name"], c["label"], c["old"], c["new"], c["by"], c["at_local"], c["source_label"]] for c in changes], columns=hist_cols)
                safe_frame(hist).to_excel(writer, index=False, sheet_name="Historial de cambios")
                hws = writer.sheets["Historial de cambios"]
                for col_idx, header in enumerate(hist_cols, start=1):
                    cell = hws.cell(row=1, column=col_idx)
                    cell.fill = HEADER_FILL
                    cell.font = HEADER_FONT
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                    hws.column_dimensions[get_column_letter(col_idx)].width = min(max([len(header)] + [len(str(v)) for v in hist[header]]) + 3, 45)
                hws.auto_filter.ref = f"A1:{get_column_letter(len(hist_cols))}{len(hist) + 1}"
                hws.freeze_panes = "A2"

            if dep_header:          # 0161: hoja «Dependientes»: cada dependiente con su titular y sus datos (una fila por fila del archivo)
                names = {r["id"]: f"{r['first_name'] or ''} {r['last_name'] or ''}".strip() for r in raw_rows}
                by_holder = deps_mod.rows_of_holders(db, event, list(names))
                drows = []
                for holder in names:
                    for p in deps_mod.core.group_people(by_holder.get(holder, [])):
                        for r in p["rows"]:
                            drows.append([holder, names[holder], p["label"], p["doc"], "; ".join(f"{k}: {v}" for k, v in (r.get("data") or {}).items())])
                dcols = ["Cédula del titular", "Titular", "Dependiente", "Documento del dependiente", "Datos"]
                dframe = pd.DataFrame(drows, columns=dcols)
                safe_frame(dframe).to_excel(writer, index=False, sheet_name="Dependientes")
                dws = writer.sheets["Dependientes"]
                for col_idx, header in enumerate(dcols, start=1):
                    cell = dws.cell(row=1, column=col_idx)
                    cell.fill = HEADER_FILL
                    cell.font = HEADER_FONT
                    dws.column_dimensions[get_column_letter(col_idx)].width = min(max([len(header)] + [len(str(v)) for v in dframe[header]]) + 3, 60)
                dws.freeze_panes = "A2"

            # Hojas derivadas del reporte (17-nov-2026): lo mismo que «Reporte», separado por estado (al final del libro, después del historial).
            registered_idx = [i for i, out in enumerate(data) if out["Estado"] == "Registrado"]
            pending_idx = [i for i, out in enumerate(data) if out["Estado"] != "Registrado"]
            for sheet_name, idx in ((SHEET_REGISTERED, registered_idx), (SHEET_NOT_REGISTERED, pending_idx)):
                write_report_sheet(writer, df.iloc[idx].reset_index(drop=True), [raw_rows[i] for i in idx], sheet_name)
            first = "Portada" if "Portada" in writer.book.sheetnames else writer.book.sheetnames[0]
            for ws in writer.book.worksheets:          # una sola hoja seleccionada (si no, Excel las agrupa)
                ws.sheet_view.tabSelected = ws.title == first

        progress("Excel listo", 95, 100, force=True)
        return output_path
