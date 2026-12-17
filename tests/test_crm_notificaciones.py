"""17-dic-2026: todo lo que se llena en el CRM avisa (campana + celular + correo; grupo «crm» con correo encendido por defecto) a los administradores, al responsable y a la gente del evento,
nunca a quien hizo la acción. Los avisos de edición dicen QUÉ campos cambiaron, nunca sus valores. Un aviso que falla no tumba la acción."""
import pytest


from app import jobs, notifications, notify_hooks
from app.models import CrmAccount, Notification, NotificationPref
from tests.crm_helpers import crm_on, new_account, new_contact, staff_client  # noqa: F401


# ------------------------------------------------------------------ parte pura
def test_crm_group_mails_by_default_and_every_new_kind_falls_in_it():
    assert notifications.GROUPS["crm"]["mail_default"] is True
    for kind in ("crm_account", "crm_contact", "crm_note", "crm_opportunity", "crm_stage", "crm_event", "crm_quote", "crm_proforma", "crm_task"):
        assert notifications.group_of(kind) == "crm", kind
    assert notifications.group_of("crm_assigned_opp") == "asignacion"          # «te asignaron» sigue en su grupo


def test_fields_line_names_fields_and_never_values():
    line = notify_hooks.crm_fields_line("opportunity", ["amount", "expected_close", "description"])
    assert line == "Campos: Monto, Fecha de cierre esperada, Descripción."
    many = notify_hooks.crm_fields_line("account", list(notify_hooks.CRM_LABELS["account"]))
    assert many.endswith("más.") and many.count(",") == notify_hooks.MAX_FIELDS - 1
    assert notify_hooks.crm_fields_line("quote", [], ["Productos"]) == "Campos: Productos."
    assert notify_hooks.crm_fields_line("quote", []) == ""


def test_snapshot_and_changed_compare_only_the_fields_that_notify():
    class Obj:
        name, amount, description, archived_at = "Feria", 1000, None, None
    o = Obj()
    before = notify_hooks.crm_snapshot(o, "opportunity")
    o.amount, o.description = 2000, "algo"
    assert notify_hooks.crm_changed(before, o, "opportunity") == ["amount", "description"]
    assert "archived_at" not in notify_hooks.CRM_LABELS["opportunity"]


# ------------------------------------------------------------------ con base de datos (el CRM encendido con el fixture `crm_on` de tests/crm_helpers.py)
@pytest.fixture(autouse=True)
def _crm_for_db_tests(request):
    if "db" in request.fixturenames:
        request.getfixturevalue("crm_on")


@pytest.fixture
def mails(monkeypatch):
    sent = []

    def fake(to, subject, body, attachments=None, html=None, reply_to=None):
        sent.append({"to": to, "subject": subject, "body": body})
        return {"sent": True, "detail": "prueba"}

    monkeypatch.setattr("app.notifications.send_mail", fake)
    return sent


def _people(factory):
    return {"adm": factory.staff("admin", "adm_n", email="adm@ejemplo.com"), "otro": factory.staff("comercial", "otro_n", email="otro@ejemplo.com")}


def _notes(db, staff, kind=None):
    db.expire_all()
    q = db.query(Notification).filter(Notification.staff_user_id == staff.id)
    if kind:
        q = q.filter(Notification.kind == kind)
    return q.order_by(Notification.id).all()


def _opp(client, account_id, name="Feria 2027", **extra):
    r = client.post("/api/crm/opportunities", json={"account_id": account_id, "name": name, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_account_contact_and_note_notify_admins_and_owner_by_bell_and_mail_but_not_the_author(client, factory, db, mails):
    p = _people(factory)
    liz = staff_client(client, factory, "comercial", "liz_n", email="liz@ejemplo.com")
    acc = new_account(client, "Cámara de Comercio", owner_staff_id=p["otro"].id)
    for who in (p["adm"], p["otro"]):
        rows = _notes(db, who, "crm_account")
        assert len(rows) == 1 and "Cámara de Comercio" in rows[0].title and rows[0].url == f"/crm/cuentas/{acc['id']}"
    assert _notes(db, liz) == []
    jobs.drain()          # el correo va por la cola: en la prueba se vacía aquí (la cola se despierta al confirmar; no depender del orden del oyente)
    assert "adm@ejemplo.com" in [m["to"] for m in mails] and "liz@ejemplo.com" not in [m["to"] for m in mails]          # correo por defecto en el grupo «crm»

    r = client.put(f"/api/crm/accounts/{acc['id']}", json={"nit": "900123456", "phone": "3001234567", "updated_at": acc["updated_at"]})
    assert r.status_code == 200, r.text
    edits = [n for n in _notes(db, p["adm"], "crm_account") if n.title.startswith("Cambiaron")]
    assert len(edits) == 1 and "NIT" in edits[0].body and "Teléfono" in edits[0].body          # dos campos en una petición = un aviso
    assert "900123456" not in edits[0].body and "3001234567" not in edits[0].body             # nunca los valores

    new_contact(client, acc["id"], first="Ana", last="Pérez", email="ana@ejemplo.com")
    c = _notes(db, p["adm"], "crm_contact")
    assert len(c) == 1 and "Ana" not in c[0].title and "Pérez" not in (c[0].body or "")          # el contacto es una persona: sin su nombre

    assert client.post(f"/api/crm/accounts/{acc['id']}/notes", json={"body": "Llamó la señora Gómez"}).status_code == 200
    n = _notes(db, p["otro"], "crm_note")
    assert len(n) == 1 and "Gómez" not in (n[0].body or "") and _notes(db, liz) == []


def test_opportunity_created_edited_and_won_reach_admin_owner_and_event_people_once(client, factory, db, mails):
    p = _people(factory)
    liz = staff_client(client, factory, "comercial", "liz_o")
    acc = new_account(client)
    o = _opp(client, acc["id"], owner_staff_id=p["otro"].id)
    assert [n.kind for n in _notes(db, p["otro"])] == ["crm_assigned_opp"]          # al responsable no se le repite «oportunidad nueva»
    assert len(_notes(db, p["adm"], "crm_opportunity")) == 1

    r = client.put(f"/api/crm/opportunities/{o['id']}", json={"amount": "15000000", "description": "Cliente VIP", "updated_at": o["updated_at"]})
    assert r.status_code == 200, r.text
    for who in (p["adm"], p["otro"]):
        edits = [n for n in _notes(db, who, "crm_opportunity") if n.title.startswith("Cambiaron")]
        assert len(edits) == 1 and "Monto" in edits[0].body and "Descripción" in edits[0].body and "15000000" not in edits[0].body and "VIP" not in edits[0].body

    stages = {s["name"]: s for s in client.get("/api/crm/pipeline/meta").json()["pipelines"][0]["stages"]}
    r = client.post(f"/api/crm/opportunities/{o['id']}/move", json={"stage_id": stages["Ganada"]["id"]})
    assert r.status_code == 200, r.text
    won = _notes(db, p["adm"], "crm_stage")
    assert len(won) == 1 and won[0].title.startswith("Oportunidad ganada") and "Se creó el evento" in won[0].body and won[0].event_id == r.json()["event_id"]
    assert len(_notes(db, p["otro"], "crm_stage")) == 1 and _notes(db, liz) == []


def test_lost_opportunity_says_so_and_editing_nothing_sends_nothing(client, factory, db):
    p = _people(factory)
    staff_client(client, factory, "comercial", "liz_l")
    o = _opp(client, new_account(client)["id"])
    before = len(_notes(db, p["adm"]))
    assert client.put(f"/api/crm/opportunities/{o['id']}", json={"name": o["name"], "updated_at": o["updated_at"]}).status_code == 200
    assert len(_notes(db, p["adm"])) == before
    stages = {s["name"]: s for s in client.get("/api/crm/pipeline/meta").json()["pipelines"][0]["stages"]}
    assert client.post(f"/api/crm/opportunities/{o['id']}/move", json={"stage_id": stages["Perdida"]["id"], "lost_reason": "Precio"}).status_code == 200
    lost = _notes(db, p["adm"], "crm_stage")
    assert len(lost) == 1 and lost[0].title.startswith("Oportunidad perdida") and "Precio" in lost[0].body


def test_tasks_created_edited_done_and_cancelled_notify_with_the_observation_trimmed(client, factory, db):
    p = _people(factory)
    liz = staff_client(client, factory, "comercial", "liz_t")
    o = _opp(client, new_account(client)["id"])
    a = client.post("/api/crm/activities", json={"kind": "task", "subject": "Enviar portafolio", "due_at": "2026-12-20T15:00:00Z", "opportunity_id": o["id"],
                                                 "owner_staff_id": p["otro"].id}).json()
    assert [n.kind for n in _notes(db, p["otro"])] == ["crm_assigned_task"]          # al responsable ya le llegó «asignada»
    assert [n.title for n in _notes(db, p["adm"], "crm_task")] == ["Tarea nueva: Enviar portafolio"]
    r = client.put(f"/api/crm/activities/{a['id']}", json={"due_at": "2026-12-21T15:00:00Z", "updated_at": a["updated_at"]})
    assert r.status_code == 200
    assert "Fecha" in _notes(db, p["adm"], "crm_task")[-1].body
    long_note = "x" * 300
    assert client.post(f"/api/crm/activities/{a['id']}/complete", json={"result": "meeting_held", "note": long_note}).status_code == 200
    done = _notes(db, p["otro"], "crm_task")[-1]
    assert done.title.startswith("Tarea hecha") and "Reunión realizada" in done.body and ("x" * 200) in done.body and ("x" * 201) not in done.body
    b = client.post("/api/crm/activities", json={"kind": "call", "subject": "Llamar", "opportunity_id": o["id"]}).json()
    assert client.post(f"/api/crm/activities/{b['id']}/cancel").status_code == 200
    assert _notes(db, p["adm"], "crm_task")[-1].title == "Llamada anulada: Llamar"
    assert _notes(db, liz) == []


def test_quotes_notify_on_create_edit_and_every_stage(client, factory, db):
    p = _people(factory)
    staff_client(client, factory, "comercial", "liz_q")
    acc = new_account(client)
    q = client.post("/api/crm/quotes", json={"account_id": acc["id"], "title": "Congreso", "lines": [{"name": "Sonido", "qty": "1", "unit_price": "1000"}]}).json()
    assert [n.title for n in _notes(db, p["adm"], "crm_quote")] == [f"Cotización nueva {q['number']}"]
    r = client.put(f"/api/crm/quotes/{q['id']}", json={"lines": [{"name": "Sonido", "qty": "2", "unit_price": "1000"}], "updated_at": q["updated_at"]})
    assert r.status_code == 200, r.text
    assert "Productos" in _notes(db, p["adm"], "crm_quote")[-1].body
    assert client.post(f"/api/crm/quotes/{q['id']}/stage", json={"stage": "enviada"}).status_code == 200
    assert _notes(db, p["adm"], "crm_quote")[-1].title == f"Cotización {q['number']} enviada al cliente"


def test_a_person_who_turned_crm_mail_off_keeps_the_bell_only(client, factory, db, mails):
    p = _people(factory)
    db.add(NotificationPref(staff_user_id=p["adm"].id, grp="crm", push=True, mail=False))
    db.commit()
    staff_client(client, factory, "comercial", "liz_p")
    new_account(client, "Sin correo")
    jobs.drain()
    assert len(_notes(db, p["adm"], "crm_account")) == 1 and "adm@ejemplo.com" not in [m["to"] for m in mails]


def test_a_failing_notice_never_breaks_the_crm_action(client, factory, db, monkeypatch):
    _people(factory)
    staff_client(client, factory, "comercial", "liz_f")

    def boom(*a, **k):
        raise RuntimeError("falla de prueba")
    monkeypatch.setattr(notify_hooks.notifications, "notify", boom)
    acc = new_account(client, "Sigue guardando")
    db.expire_all()
    assert db.get(CrmAccount, acc["id"]) is not None
    o = _opp(client, acc["id"])
    assert client.put(f"/api/crm/opportunities/{o['id']}", json={"amount": "10", "updated_at": o["updated_at"]}).status_code == 200
    assert db.query(Notification).count() == 0


def test_hooks_live_in_routers_so_imports_never_flood():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    runner = (root / "app/crm/importer/runner.py").read_text(encoding="utf-8")
    assert "notify_hooks" not in runner
    accounts = (root / "app/crm/accounts.py").read_text(encoding="utf-8")
    assert "notify_hooks" not in accounts          # la importación crea contactos con el servicio: el aviso lo pone el router
    router = (root / "app/routers/crm.py").read_text(encoding="utf-8")
    assert "crm_account_saved" in router and "crm_contact_saved" in router and "crm_note_added" in router
