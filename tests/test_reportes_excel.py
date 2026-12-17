"""Excel consolidados (16-dic-2026): cuentas (con contactos), contactos, oportunidades, tareas y eventos. Solo administradores, hojas planas y legibles, texto a salvo de fórmulas,
rango de fechas en eventos, persona de prueba fuera de las cuentas, auditoría sin datos y tope por hora. Con base de datos (corren en GitHub)."""
import io
import json
from datetime import date, datetime, timedelta

import pytest
from openpyxl import load_workbook

from app import events_xlsx, report_limits, xlsx_table
from app.models import AuditAction, CrmActivity, RateLimitEvent
from tests.conftest import login
from tests.crm_helpers import crm_on, new_account, new_contact  # noqa: F401

SCOPES = ("cuentas", "contactos", "oportunidades", "tareas")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _wb(res):
    assert res.status_code == 200, res.text
    return load_workbook(io.BytesIO(res.content))


def _table(ws):
    """Filas de la hoja como diccionarios {título: valor}."""
    rows = list(ws.iter_rows(values_only=True))
    head = rows[0]
    return [dict(zip(head, r)) for r in rows[1:]]


def _as(client, factory, role, **kw):
    s = factory.staff(role, **kw)
    assert login(client, s.username).status_code in (200, 302, 303)
    return s


def _opp(client, account_id, name="Feria de movilidad", **extra):
    r = client.post("/api/crm/opportunities", json={"account_id": account_id, "name": name, **extra})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ permisos
@pytest.mark.parametrize("role,code", [("digitador", 403), ("coordinador", 403), ("comercial", 403), ("admin", 200), ("super_admin", 200)])
def test_solo_administradores_bajan_los_excel_del_crm(client, factory, crm_on, role, code):
    _as(client, factory, role)
    for scope in SCOPES:
        assert client.get(f"/api/crm/export-xlsx/{scope}").status_code == code


def test_sin_sesion_no_baja_nada(client, crm_on):
    for scope in SCOPES:
        assert client.get(f"/api/crm/export-xlsx/{scope}").status_code in (401, 403)
    assert client.get("/api/events/export.xlsx").status_code in (401, 403)


@pytest.mark.parametrize("role,code", [("digitador", 403), ("coordinador", 403), ("comercial", 403), ("admin", 200)])
def test_solo_administradores_bajan_el_excel_de_eventos(client, factory, role, code):
    _as(client, factory, role)
    assert client.get("/api/events/export.xlsx").status_code == code


def test_pedidos_invalidos_dan_400_claro(client, factory, crm_on):
    _as(client, factory, "admin")
    assert client.get("/api/crm/export-xlsx/cualquiera").status_code == 400
    assert client.get("/api/crm/export-xlsx/cuentas?estado=zzz").status_code == 400
    assert client.get("/api/crm/export-xlsx/oportunidades?estado=zzz").status_code == 400
    assert client.get("/api/crm/export-xlsx/tareas?estado=zzz").status_code == 400
    assert client.get("/api/crm/export-xlsx/tareas?tipo=zzz").status_code == 400
    assert client.get("/api/events/export.xlsx?desde=ayer").status_code == 400
    assert client.get("/api/events/export.xlsx?desde=2026-12-10&hasta=2026-12-01").status_code == 400
    assert client.get("/api/events/export.xlsx?estado=zzz").status_code == 400


def test_con_el_crm_apagado_responde_404(client, factory, monkeypatch):
    monkeypatch.setenv("CRM_ENABLED", "0")
    _as(client, factory, "admin")
    assert client.get("/api/crm/export-xlsx/cuentas").status_code == 404


# ------------------------------------------------------------------ cuentas y contactos
def test_excel_de_cuentas_trae_contacto_principal_totales_y_la_hoja_de_contactos(client, factory, crm_on, db):
    _as(client, factory, "admin")
    acc = new_account(client, "Cámara de Comercio de Bogotá", billing_city="Bogotá", nit="900123")
    new_contact(client, acc["id"], "Ana", "Pérez", email="ana@acme.co", job_title="Directora")
    new_contact(client, acc["id"], "Luis", "Gómez", email="luis@acme.co")
    _opp(client, acc["id"], amount="1500000")
    res = client.get("/api/crm/export-xlsx/cuentas")
    assert res.headers["content-type"].startswith(XLSX)
    assert res.headers["cache-control"] == "no-store"
    assert res.headers["content-disposition"].startswith("attachment; filename=\"crm_cuentas_") and ".xlsx" in res.headers["content-disposition"]
    wb = _wb(res)
    assert wb.sheetnames == ["Cuentas", "Contactos", "Resumen"]
    rows = _table(wb["Cuentas"])
    assert len(rows) == 1
    r = rows[0]
    assert r["Cuenta"] == "Cámara de Comercio de Bogotá" and r["NIT"] == "900123" and r["Ciudad"] == "Bogotá"
    assert r["Contactos"] == 2 and r["Oportunidades"] == 1 and r["Abiertas"] == 1 and r["Valor abierto (COP)"] == 1500000
    assert r["Contacto principal"] and r["Correo del principal"]
    contacts = _table(wb["Contactos"])
    assert sorted(c["Nombre"] for c in contacts) == ["Ana", "Luis"]
    assert all(c["Cuenta"] == "Cámara de Comercio de Bogotá" for c in contacts)
    ws = wb["Cuentas"]
    assert ws.freeze_panes == "C2" and ws.auto_filter.ref.startswith("A1:")          # títulos y las dos primeras columnas siempre a la vista, con filtros
    assert not ws.merged_cells.ranges                                                  # nada de celdas combinadas
    resumen = {row[0]: row[1] for row in wb["Resumen"].iter_rows(min_row=3, max_col=2, values_only=True) if row[0]}
    assert resumen["Cuentas"] == 1 and resumen["Contactos"] == 2 and resumen["Generado por"]


def test_excel_de_contactos_tiene_los_datos_de_la_cuenta_al_lado(client, factory, crm_on):
    _as(client, factory, "admin")
    acc = new_account(client, "Acme SAS", billing_city="Cali")
    new_contact(client, acc["id"], "Ana", "Pérez", email="ana@acme.co", mobile="3001112233")
    wb = _wb(client.get("/api/crm/export-xlsx/contactos"))
    assert wb.sheetnames == ["Contactos", "Resumen"]
    r = _table(wb["Contactos"])[0]
    assert r["Cuenta"] == "Acme SAS" and r["Ciudad de la cuenta"] == "Cali" and r["Estado de la cuenta"] == "Activo"
    assert r["Nombre"] == "Ana" and r["Correo"] == "ana@acme.co" and r["Móvil"] == "3001112233" and r["Es el principal"] == "Sí"


def test_las_archivadas_solo_salen_si_se_piden(client, factory, crm_on, db):
    from app.models import CrmAccount
    _as(client, factory, "admin")
    a = new_account(client, "Vieja SAS")
    new_account(client, "Nueva SAS")
    row = db.get(CrmAccount, a["id"])
    row.archived_at = datetime(2026, 1, 1)
    db.commit()
    names = [r["Cuenta"] for r in _table(_wb(client.get("/api/crm/export-xlsx/cuentas"))["Cuentas"])]
    assert names == ["Nueva SAS"]
    todas = _table(_wb(client.get("/api/crm/export-xlsx/cuentas?archivados=true"))["Cuentas"])
    assert sorted(r["Cuenta"] for r in todas) == ["Nueva SAS", "Vieja SAS"] and [r["Archivada"] for r in todas if r["Cuenta"] == "Vieja SAS"] == ["Sí"]


def test_un_texto_que_empieza_por_igual_no_se_ejecuta_como_formula(client, factory, crm_on):
    _as(client, factory, "admin")
    acc = new_account(client, "=HYPERLINK(\"http://malo\",\"x\")")
    new_contact(client, acc["id"], "=1+1", "@SUMA(A1)")
    wb = _wb(client.get("/api/crm/export-xlsx/cuentas"))
    assert _table(wb["Cuentas"])[0]["Cuenta"].startswith("'=")
    c = _table(wb["Contactos"])[0]
    assert c["Nombre"].startswith("'=") and c["Apellidos"].startswith("'@")


# ------------------------------------------------------------------ oportunidades y tareas
def test_excel_de_oportunidades(client, factory, crm_on):
    _as(client, factory, "admin")
    acc = new_account(client, "Acme SAS")
    ct = new_contact(client, acc["id"], "Ana", "Pérez", email="ana@acme.co")
    _opp(client, acc["id"], "Feria de movilidad", amount="2500000", city="Bogotá", primary_contact_id=ct["id"])
    wb = _wb(client.get("/api/crm/export-xlsx/oportunidades"))
    assert wb.sheetnames == ["Oportunidades", "Resumen"]
    r = _table(wb["Oportunidades"])[0]
    assert r["Oportunidad"] == "Feria de movilidad" and r["Cuenta"] == "Acme SAS" and r["Embudo"] == "Eventos" and r["Etapa"] == "Prospecto"
    assert r["Resultado"] == "Abierta" and r["Monto"] == 2500000 and r["Moneda"] == "COP" and r["Ciudad"] == "Bogotá"
    assert r["Contacto principal"] == "Ana Pérez" and r["Correo del contacto"] == "ana@acme.co"
    assert _table(_wb(client.get("/api/crm/export-xlsx/oportunidades?estado=won"))["Oportunidades"]) == []


def test_excel_de_tareas_con_a_que_pertenece_y_si_esta_vencida(client, factory, crm_on, db):
    admin = _as(client, factory, "admin")
    acc = new_account(client, "Acme SAS")
    ct = new_contact(client, acc["id"], "Ana", "Pérez")
    now = datetime.utcnow()
    db.add_all([
        CrmActivity(kind="call", subject="Llamar a Ana", status="planned", priority="urgent", due_at=now - timedelta(days=2), account_id=acc["id"], contact_id=ct["id"], owner_staff_id=admin.id),
        CrmActivity(kind="task", subject="Enviar portafolio", status="done", priority="normal", done_at=now, done_note="Quedó listo", result="portfolio_sent", account_id=acc["id"], owner_staff_id=admin.id),
        CrmActivity(kind="meeting", subject="Reunión futura", status="planned", priority="high", due_at=now + timedelta(days=3), account_id=acc["id"]),
    ])
    db.commit()
    wb = _wb(client.get("/api/crm/export-xlsx/tareas"))
    assert wb.sheetnames == ["Tareas", "Resumen"]
    by = {r["Asunto"]: r for r in _table(wb["Tareas"])}
    assert set(by) == {"Llamar a Ana", "Enviar portafolio", "Reunión futura"}
    a = by["Llamar a Ana"]
    assert a["Tipo"] == "Llamada" and a["Estado"] == "Pendiente" and a["Prioridad"] == "Urgente" and a["Vencida"] == "Sí"
    assert a["Cuenta"] == "Acme SAS" and a["Contacto"] == "Ana Pérez" and a["Responsable"] == admin.full_name
    b = by["Enviar portafolio"]
    assert b["Estado"] == "Hecha" and b["Resultado"] == "Portafolio enviado" and b["Observación al cerrarla"] == "Quedó listo" and b["Vencida"] == "No"
    assert by["Reunión futura"]["Vencida"] == "No" and by["Reunión futura"]["Prioridad"] == "Prioridad"
    solo = _table(_wb(client.get("/api/crm/export-xlsx/tareas?estado=done"))["Tareas"])
    assert [r["Asunto"] for r in solo] == ["Enviar portafolio"]
    solo = _table(_wb(client.get("/api/crm/export-xlsx/tareas?tipo=meeting"))["Tareas"])
    assert [r["Asunto"] for r in solo] == ["Reunión futura"]


def test_la_descarga_queda_auditada_sin_datos_personales(client, factory, crm_on, db):
    _as(client, factory, "admin")
    acc = new_account(client, "Acme Secreta SAS")
    new_contact(client, acc["id"], "Ana", "Pérez", email="ana@acme.co")
    assert client.get("/api/crm/export-xlsx/cuentas").status_code == 200
    row = db.query(AuditAction).filter_by(action="export", entity="crm_export_xlsx").one()
    assert row.entity_name == "cuentas" and row.detail == "1 filas"
    assert "Acme" not in (row.detail or "") and "ana@" not in (row.detail or "")


# ------------------------------------------------------------------ eventos
def _ev(factory, db, code, name, start, end, **kw):
    e = factory.event(status=kw.pop("status", "creado"), **kw)
    e.event_code, e.name, e.start_date, e.end_date = code, name, start, end
    db.commit()
    return e


def test_excel_de_eventos_trae_todo_lo_configurado(client, factory, db):
    com, coor = factory.staff("comercial", full_name="Marcela Comercial"), factory.staff("coordinador", full_name="Camilo Coordina")
    e = _ev(factory, db, "FERIA-1", "Feria del Libro", date(2026, 12, 5), date(2026, 12, 7), status="en_proceso", commercial=com, coordinator=coor,
            city="Bogotá", country="Colombia", location="Corferias", address="Cra 37 #24-67", event_time_start="09:00", event_time_end="18:00",
            bandana_color="#ff0000", bandana_color_name="Rojo Golden", notes="Traer extensiones", inventory_enabled=True, areas_enabled=True)
    factory.person(e, "1001", "Ana", "Uno", registered=True)
    factory.person(e, "1002", "Beto", "Dos", registered=False)
    factory.person(e, "PRUEBA", "Persona", "Prueba", registered=True)          # nunca cuenta
    _as(client, factory, "admin")
    res = client.get("/api/events/export.xlsx")
    assert res.headers["content-type"].startswith(XLSX) and res.headers["cache-control"] == "no-store"
    assert res.headers["content-disposition"].startswith("attachment; filename=\"eventos_")
    wb = _wb(res)
    assert wb.sheetnames == ["Eventos", "Recursos", "Resumen"]
    r = _table(wb["Eventos"])[0]
    assert r["Código"] == "FERIA-1" and r["Evento"] == "Feria del Libro" and r["Cliente"] == "ACME" and r["Estado"] == "En proceso"
    assert r["Comercial"] == "Marcela Comercial" and r["Coordinador"] == "Camilo Coordina"
    assert r["Ciudad"] == "Bogotá" and r["Lugar"] == "Corferias" and r["Dirección"] == "Cra 37 #24-67" and r["País"] == "Colombia"
    assert r["Fecha de inicio"].date() == date(2026, 12, 5) and r["Fecha de fin"].date() == date(2026, 12, 7) and r["Días de duración"] == 3
    assert r["Hora inicio evento"] == "09:00" and r["Hora fin evento"] == "18:00" and r["Jornada"]
    assert r["Color de pañoleta"] == "Rojo Golden" and r["Código del color"] == "#ff0000"
    assert r["Personas en la base"] == 2 and r["Personas registradas"] == 1 and r["% registradas"] == 50
    assert r["Control de inventario"] == "Sí" and r["Control de áreas"] == "Sí" and r["Certificados"] == "No"
    assert r["Observaciones"] == "Traer extensiones" and r["Archivado"] == "No"
    resumen = {row[0]: row[1] for row in wb["Resumen"].iter_rows(min_row=3, max_col=2, values_only=True) if row[0]}
    assert resumen["Eventos"] == 1 and resumen["Estado"] == "todos"


def test_el_rango_de_fechas_trae_los_eventos_que_lo_tocan(client, factory, db):
    _ev(factory, db, "A", "Antes", date(2026, 11, 1), date(2026, 11, 3))
    _ev(factory, db, "B", "Cruza el inicio", date(2026, 11, 29), date(2026, 12, 2))
    _ev(factory, db, "C", "Dentro", date(2026, 12, 10), date(2026, 12, 10))
    _ev(factory, db, "D", "Cruza el fin", date(2026, 12, 19), date(2026, 12, 22))
    _ev(factory, db, "E", "Despues", date(2027, 1, 5), date(2027, 1, 6))
    _ev(factory, db, "F", "Sin fechas", None, None)
    _as(client, factory, "admin")

    def names(query=""):
        return [r["Evento"] for r in _table(_wb(client.get("/api/events/export.xlsx" + query))["Eventos"])]

    assert names("?desde=2026-12-01&hasta=2026-12-20") == ["Cruza el inicio", "Dentro", "Cruza el fin"]
    assert names("?desde=2026-12-03") == ["Dentro", "Cruza el fin", "Despues"]
    assert names("?hasta=2026-11-02") == ["Antes"]
    assert set(names()) == {"Antes", "Cruza el inicio", "Dentro", "Cruza el fin", "Despues", "Sin fechas"}          # sin rango, todos (también los que no tienen fecha)
    assert names("?estado=finalizado") == []


def test_archivados_solo_si_se_piden_y_el_filtro_de_estado(client, factory, db):
    a = _ev(factory, db, "A", "Archivado", date(2026, 12, 1), date(2026, 12, 1), status="finalizado")
    a.archived_at = datetime(2026, 12, 8)
    _ev(factory, db, "B", "Activo", date(2026, 12, 2), date(2026, 12, 2), status="finalizado")
    _ev(factory, db, "C", "Creado", date(2026, 12, 3), date(2026, 12, 3))
    db.commit()
    _as(client, factory, "admin")

    def names(query=""):
        return [r["Evento"] for r in _table(_wb(client.get("/api/events/export.xlsx" + query))["Eventos"])]

    assert names() == ["Activo", "Creado"]
    assert names("?archivados=true") == ["Archivado", "Activo", "Creado"]
    assert names("?estado=finalizado") == ["Activo"]


def test_el_excel_de_eventos_incluye_contactos_del_cliente_y_la_oportunidad(client, factory, db, crm_on):
    from app.models import CrmOpportunity, EventContact
    e = _ev(factory, db, "FERIA-2", "Con contactos", date(2026, 12, 5), date(2026, 12, 5))
    db.add_all([EventContact(event_id=e.id, name="Paula Principal", phone="3001112233", email="paula@acme.co", is_primary=True, position=0),
                EventContact(event_id=e.id, name="Otto Logística", phone="3009998877", note="Logística en sitio", position=1)])
    db.commit()
    admin = _as(client, factory, "admin")
    acc = new_account(client, "Acme SAS")
    opp = _opp(client, acc["id"], "Feria de movilidad", amount="3000000")
    db.get(CrmOpportunity, opp["id"]).event_id = e.id
    db.commit()
    r = _table(_wb(client.get("/api/events/export.xlsx"))["Eventos"])[0]
    assert r["Contacto principal del cliente"] == "Paula Principal" and r["Teléfono del contacto"] == "3001112233" and r["Correo del contacto"] == "paula@acme.co"
    assert "Otto Logística" in r["Otros contactos del cliente"] and "Logística en sitio" in r["Otros contactos del cliente"]
    assert r["Oportunidad del CRM"] == str(opp["code"]) or r["Oportunidad del CRM"] == opp["code"]
    assert r["Monto de la oportunidad"] == 3000000 and r["Moneda"] == "COP"
    assert admin is not None


def test_el_excel_de_eventos_queda_auditado_y_tiene_tope_por_hora(client, factory, db, monkeypatch):
    _ev(factory, db, "A", "Uno", date(2026, 12, 1), date(2026, 12, 1))
    _as(client, factory, "admin")
    assert client.get("/api/events/export.xlsx?desde=2026-12-01&hasta=2026-12-31").status_code == 200
    row = db.query(AuditAction).filter_by(action="export", entity="events_export_xlsx").one()
    assert row.detail == "1 eventos, 2026-12-01 a 2026-12-31" and "Uno" not in row.detail
    assert db.query(RateLimitEvent).filter_by(kind=report_limits.KIND).count() == 1
    monkeypatch.setattr(report_limits, "MAX_PER_HOUR", 2)
    assert client.get("/api/events/export.xlsx").status_code == 200
    assert client.get("/api/events/export.xlsx").status_code == 429
    assert client.get("/api/crm/export-xlsx/cuentas").status_code in (404, 429)          # el tope es por usuario, no por reporte


def test_eventos_elegidos_ignoran_fechas_estado_y_archivados_y_solo_los_que_ve(client, factory, db):
    a = _ev(factory, db, "A", "Archivado elegido", date(2026, 1, 1), date(2026, 1, 1), status="finalizado")
    a.archived_at = datetime(2026, 2, 1)
    b = _ev(factory, db, "B", "Otro elegido", date(2026, 12, 2), date(2026, 12, 2))
    _ev(factory, db, "C", "No elegido", date(2026, 12, 3), date(2026, 12, 3))
    db.commit()
    _as(client, factory, "admin")
    res = client.get(f"/api/events/export.xlsx?ids={a.id},{b.id},{b.id}&desde=2026-12-01&hasta=2026-12-31&estado=creado")
    wb = _wb(res)
    assert sorted(r["Evento"] for r in _table(wb["Eventos"])) == ["Archivado elegido", "Otro elegido"]
    resumen = {row[0]: row[1] for row in wb["Resumen"].iter_rows(min_row=3, max_col=2, values_only=True) if row[0]}
    assert resumen["Eventos elegidos"] == 2 and resumen["Eventos"] == 2 and resumen["Fechas"] == "no aplica (eventos elegidos)"
    row = db.query(AuditAction).filter_by(action="export", entity="events_export_xlsx").one()
    assert row.detail == "2 eventos elegidos"
    assert client.get("/api/events/export.xlsx?ids=1,abc").status_code == 400
    assert client.get("/api/events/export.xlsx?ids=" + ",".join(str(i) for i in range(1, events_xlsx.MAX_IDS + 2))).status_code == 400


def test_un_evento_elegido_que_el_usuario_no_ve_no_sale(client, factory, db, monkeypatch):
    from app.models import Event
    e = _ev(factory, db, "A", "Ajeno", date(2026, 12, 1), date(2026, 12, 1))
    _as(client, factory, "admin")
    monkeypatch.setattr("app.routers.events.scope_events_query", lambda q, staff: q.filter(Event.id != e.id))
    assert _table(_wb(client.get(f"/api/events/export.xlsx?ids={e.id}"))["Eventos"]) == []


def test_resumen_de_reportes_por_evento_sin_la_persona_de_prueba(client, factory, db):
    from app.models import AreaMovement, EventArea, FormSubmission, InventoryDelivery, InventoryItem, PrintLog, WebForm
    e = _ev(factory, db, "R-1", "Con reportes", date(2026, 12, 5), date(2026, 12, 5), status="en_proceso")
    otro = _ev(factory, db, "R-2", "Sin nada", date(2026, 12, 6), date(2026, 12, 6))
    e.uniform_kind, e.uniform_note = "traje_negro", "Corbata dorada"          # columnas del modelo (otra pieza del 17-dic); sin ellas el Excel deja la celda vacía
    area, item = EventArea(event_id=e.id, name="Salón"), InventoryItem(event_id=e.id, name="Morral", initial_qty=10)
    form, pledge = (WebForm(event_id=e.id, name="F", slug="f", design_json="{}", test_key="k"),
                    WebForm(event_id=e.id, name="Compromiso", slug="c", design_json="{}", test_key="k2", kind="pledge"))
    db.add_all([area, item, form, pledge])
    db.commit()
    for uid in ("1001", "1002", "1003", "1009", "PRUEBA", "prueba"):          # 0188: los registros apuntan a una persona que existe en el espacio del evento
        factory.person(e, uid, attend=False)
    t = e.tenant_id
    db.add_all([PrintLog(tenant_id=t, user_id="1001", event_id=e.id), PrintLog(tenant_id=t, user_id="1002", event_id=e.id),
                PrintLog(tenant_id=t, user_id="1003", event_id=e.id, kind="pre"), PrintLog(tenant_id=t, user_id="PRUEBA", event_id=e.id),
                AreaMovement(event_id=e.id, area_id=area.id, user_id="1001", tenant_id=t, direction="in"),
                AreaMovement(event_id=e.id, area_id=area.id, user_id="1001", tenant_id=t, direction="out"),
                AreaMovement(event_id=e.id, area_id=area.id, user_id="prueba", tenant_id=t, direction="in"),
                InventoryDelivery(event_id=e.id, item_id=item.id, batch_id="b1", user_id="1001", tenant_id=t, qty=3),
                InventoryDelivery(event_id=e.id, item_id=item.id, batch_id="b2", user_id="PRUEBA", tenant_id=t, qty=5),
                FormSubmission(form_id=form.id, event_id=e.id, data_json="{}"),
                FormSubmission(form_id=form.id, event_id=e.id, data_json="{}", person_id="1009"),
                FormSubmission(form_id=form.id, event_id=e.id, data_json="{}", is_test=True),
                FormSubmission(form_id=form.id, event_id=e.id, data_json="{}", status="awaiting_payment"),
                FormSubmission(form_id=form.id, event_id=e.id, data_json="{}", person_id="PRUEBA"),
                FormSubmission(form_id=pledge.id, event_id=e.id, data_json="{}")])
    db.commit()
    _as(client, factory, "admin")
    rows = {r["Código"]: r for r in _table(_wb(client.get("/api/events/export.xlsx"))["Eventos"])}
    r = rows["R-1"]
    assert r["Escarapelas impresas"] == 2 and r["Preimpresas"] == 1 and r["Movimientos en zonas"] == 2
    assert r["Unidades de inventario entregadas"] == 3 and r["Inscripciones por formulario"] == 2
    vacio = rows["R-2"]
    assert vacio["Escarapelas impresas"] == 0 and vacio["Movimientos en zonas"] == 0 and vacio["Inscripciones por formulario"] == 0
    if hasattr(type(e), "uniform_kind"):
        assert r["Uniforme"] == "Traje negro" and r["Observaciones del uniforme"] == "Corbata dorada"
    assert otro is not None


def test_hoja_de_recursos_con_almacen_y_crm(client, factory, db):
    from app.models import EventCrmProduct, EventInventoryItem, InventoryProduct
    e = _ev(factory, db, "REC-1", "Con recursos", date(2026, 12, 5), date(2026, 12, 5))
    _ev(factory, db, "REC-2", "Sin recursos", date(2026, 12, 6), date(2026, 12, 6))
    carpa, silla = InventoryProduct(name="Carpa 3x3", unit="unidad"), InventoryProduct(name="Silla", unit="und")
    db.add_all([carpa, silla])
    db.commit()
    db.add_all([EventInventoryItem(event_id=e.id, product_id=silla.id, qty_assigned=40, qty_out=40, qty_returned=38, qty_consumed=0, notes="2 rotas"),
                EventInventoryItem(event_id=e.id, product_id=carpa.id, qty_assigned=2),
                EventCrmProduct(event_id=e.id, name="Registro con escarapela", qty=500, origin="crm"),
                EventCrmProduct(event_id=e.id, name="Impresora térmica", qty=2, origin="manual")])
    db.commit()
    _as(client, factory, "admin")
    wb = _wb(client.get("/api/events/export.xlsx"))
    rec = _table(wb["Recursos"])
    assert [(r["Código"], r["Origen"], r["Producto"]) for r in rec] == [("REC-1", "Almacén", "Carpa 3x3"), ("REC-1", "Almacén", "Silla"),
                                                                       ("REC-1", "CRM", "Impresora térmica"), ("REC-1", "CRM", "Registro con escarapela")]
    silla_row = rec[1]
    assert silla_row["Evento"] == "Con recursos" and silla_row["Cantidad"] == 40 and silla_row["Salió"] == 40 and silla_row["Volvió"] == 38 and silla_row["Notas"] == "2 rotas"
    assert rec[2]["Cantidad"] == 2 and rec[2]["Detalle"] == "Agregado a mano" and rec[3]["Detalle"] == "De la cotización"


# ------------------------------------------------------------------ piezas puras
def test_parse_ids_limpia_repetidos_y_rechaza_lo_demas():
    assert events_xlsx.parse_ids("") == [] and events_xlsx.parse_ids(None) == []
    assert events_xlsx.parse_ids(" 12, 15,,12 ,20") == [12, 15, 20]
    with pytest.raises(events_xlsx.ReportError):
        events_xlsx.parse_ids("12,-3")
    with pytest.raises(events_xlsx.ReportError):
        events_xlsx.parse_ids(",".join(str(i) for i in range(events_xlsx.MAX_IDS + 1)))


def test_panel_de_eventos_elige_eventos_sin_script_en_linea():
    html = open("templates/eventos.html", encoding="utf-8").read()
    assert 'id="exPickList"' in html and 'name="ids"' in html and "js/eventos-export.js" in html
    assert "/api/events/export.xlsx?ids=" in html and "Excel del evento" in html
    js = open("static/js/eventos-export.js", encoding="utf-8").read()
    assert "/api/events?include_archived=true" in js and "hidden.value = Array.from(chosen).join(',')" in js and "alert(" not in js


def test_parse_date_acepta_iso_y_rechaza_lo_demas():
    assert events_xlsx.parse_date("2026-12-31", "hasta") == date(2026, 12, 31)
    assert events_xlsx.parse_date("", "desde") is None and events_xlsx.parse_date(None, "desde") is None
    with pytest.raises(events_xlsx.ReportError):
        events_xlsx.parse_date("31/12/2026", "hasta")


def test_valores_de_campos_personalizados_quedan_como_celdas_legibles():
    assert events_xlsx._custom_value({"type": "money"}, "1500000") == 1500000.0
    assert events_xlsx._custom_value({"type": "number"}, 7) == 7.0
    assert events_xlsx._custom_value({"type": "select"}, ["Sí", "No"]) == "Sí; No"
    assert events_xlsx._custom_value({"type": "address_map"}, {"address": "Cra 7 #1", "lat": 4.6}) == "Cra 7 #1"
    assert events_xlsx._custom_value({"type": "text_short"}, "") is None
    assert events_xlsx._custom_value({"type": "text_short"}, True) == "Sí"
    assert json.dumps(events_xlsx._custom_value({"type": "text_short"}, "ñandú")) == '"\\u00f1and\\u00fa"'


def test_la_hoja_pone_formato_filtros_y_corta_los_textos_gigantes():
    from openpyxl import Workbook
    wb = Workbook()
    cols = [("Código", 10, "int"), ("Monto", 16, "money"), ("Fecha", 14, "date"), ("Notas", 40, "long")]
    n = xlsx_table.add_table(wb, "Datos", cols, [[1, 1234567.5, date(2026, 12, 1), "x" * 40000], [2, None, None, None]], first=True)
    ws = wb["Datos"]
    assert n == 2 and ws.freeze_panes == "B2" and ws.auto_filter.ref == "A1:D3"
    assert ws["B2"].number_format == "#,##0" and ws["C2"].number_format == "dd/mm/yyyy" and len(ws["D2"].value) <= xlsx_table.MAX_CELL
    assert ws["A1"].font.bold and ws.column_dimensions["D"].width == 40
