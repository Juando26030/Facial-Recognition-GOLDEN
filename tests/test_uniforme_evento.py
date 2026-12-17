"""«Uniforme» del evento (0190, 17-dic-2026, pedido de Juan David): Traje negro / Informal / Otra, cada uno con sus observaciones.
Pruebas puras (plantilla, migración, pantallas, JS con Node) y, al final, las de la API con base (crear y editar)."""
import copy
import json
import re
import subprocess
from pathlib import Path

from app import event_template as et

ROOT = Path(__file__).resolve().parent.parent


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except et.TemplateError as exc:
        return str(exc)
    raise AssertionError("no lanzó TemplateError")


def _field(required=False):
    f = copy.deepcopy(next(f for f in et.default_template()["fields"] if f["key"] == "uniform"))
    f["required"] = required
    return f


# ---------- plantilla (pura) ----------
def test_base_field_in_revisa_before_notes_and_not_creatable():
    t = et.default_template()
    f = next(f for f in t["fields"] if f["key"] == "uniform")
    assert f["type"] == "uniform" and f["title"] == "Uniforme" and not f["required"]
    revisa = next(s for s in t["creation_layout"]["sections"] if s["id"] == "revisa")
    assert revisa["keys"].index("uniform") == revisa["keys"].index("notes") - 1
    assert "uniform" not in et.CREATABLE_TYPES and "uniform" in et.BOUND_KEYS
    assert et.BASE_COLUMNS["uniform"] == ("uniform_kind", "uniform_note")
    assert {"type": "uniform", "label": "Uniforme", "creatable": False} in et.catalog()["types"]


def test_saved_templates_get_the_field_once_in_revisa_before_notes():
    old = et.default_template()
    old["fields"] = [f for f in old["fields"] if f["key"] != "uniform"]
    for s in old["creation_layout"]["sections"]:
        s["keys"] = [k for k in s["keys"] if k != "uniform"]
    merged = et.merge_missing_base(old)
    placed = [(s["id"], k) for s in merged["creation_layout"]["sections"] for k in s["keys"] if k == "uniform"]
    assert placed == [("revisa", "uniform")]
    revisa = next(s for s in merged["creation_layout"]["sections"] if s["id"] == "revisa")
    assert revisa["keys"].index("uniform") < revisa["keys"].index("notes")
    assert sum(1 for f in merged["fields"] if f["key"] == "uniform") == 1
    et.validate_template(merged)                                    # la plantilla resultante es válida
    again = et.merge_missing_base(merged)                           # y no se duplica
    assert sum(k == "uniform" for s in again["creation_layout"]["sections"] for k in s["keys"]) == 1


def test_saved_template_without_notes_appends_at_the_end_and_admin_can_remove_it():
    old = et.default_template()
    old["fields"] = [f for f in old["fields"] if f["key"] != "uniform"]
    for s in old["creation_layout"]["sections"]:
        s["keys"] = [k for k in s["keys"] if k not in ("uniform", "notes")]
    merged = et.merge_missing_base(old)
    assert next(s for s in merged["creation_layout"]["sections"] if s["id"] == "revisa")["keys"][-1] == "uniform"
    # si el administrador ya la tiene (aunque la haya sacado de la vista) no vuelve a aparecer sola
    t = et.default_template()
    for s in t["creation_layout"]["sections"]:
        s["keys"] = [k for k in s["keys"] if k != "uniform"]
    assert all("uniform" not in s["keys"] for s in et.merge_missing_base(t)["creation_layout"]["sections"])


def test_clean_value_rules():
    f = _field()
    assert et.clean_value(f, None) is None and et.clean_value(f, {"kind": "", "note": ""}) is None
    assert et.clean_value(f, {"kind": "traje_negro", "note": "  corbata azul "}) == {"kind": "traje_negro", "note": "corbata azul"}
    assert et.clean_value(f, {"kind": "informal", "note": ""}) == {"kind": "informal", "note": ""}
    assert "Otra" in _raises(et.clean_value, f, {"kind": "otra", "note": " "})
    assert et.clean_value(f, {"kind": "otra", "note": "Camiseta del cliente"}) == {"kind": "otra", "note": "Camiseta del cliente"}
    assert "elige" in _raises(et.clean_value, f, {"kind": "smoking", "note": ""})
    assert "elige" in _raises(et.clean_value, f, {"kind": None, "note": "sin opción"})
    assert "500" in _raises(et.clean_value, f, {"kind": "informal", "note": "x" * 501})
    assert "«<»" in _raises(et.clean_value, f, {"kind": "informal", "note": "<b>"})
    assert et.clean_value(f, {"kind": "informal", "note": "línea 1\nlínea 2"})["note"] == "línea 1\nlínea 2"
    assert "obligatorio" in _raises(et.clean_uniform, {"kind": None, "note": ""}, "Uniforme", True)


def test_creation_writes_both_columns_and_required_is_enforced():
    t = et.default_template()
    raw = et.raw_values_from_payload({"uniform_kind": "traje_negro", "uniform_note": "Corbata dorada"}, {})
    assert raw["uniform"] == {"kind": "traje_negro", "note": "Corbata dorada"}
    res = et.evaluate_creation(t, raw)
    cols, extra = et.split_clean(res["clean"])
    assert cols["uniform_kind"] == "traje_negro" and cols["uniform_note"] == "Corbata dorada" and "uniform" not in cols and not extra
    cols, _ = et.split_clean(et.evaluate_creation(t, et.raw_values_from_payload({"uniform_kind": "informal"}, {}))["clean"])
    assert cols["uniform_kind"] == "informal" and cols["uniform_note"] is None
    assert "uniform" not in et.raw_values_from_payload({}, {})
    errs = et.evaluate_creation(t, et.raw_values_from_payload({"uniform_kind": "otra", "uniform_note": ""}, {}))["errors"]
    assert any("Otra" in e for e in errs)
    req = copy.deepcopy(t)
    next(f for f in req["fields"] if f["key"] == "uniform")["required"] = True
    req = et.validate_template(req)
    assert next(f for f in req["fields"] if f["key"] == "uniform")["required"]
    assert any("Uniforme" in e for e in et.evaluate_creation(req, {})["errors"])


def test_uniform_text():
    assert et.uniform_text("traje_negro", "Corbata") == "Traje negro: Corbata"
    assert et.uniform_text("informal", "") == "Informal"
    assert et.uniform_text("otra", "Camiseta azul") == "Camiseta azul"
    assert et.uniform_text(None, "algo") == "" and et.uniform_text("xx", None) == ""


# ---------- migración, modelo, rutas y pantallas (texto) ----------
def test_migration_chain_and_model_columns():
    mig = _read("alembic/versions/0190_event_uniform.py")
    assert 'revision = "0190_event_uniform"' in mig and 'down_revision = "0189_ix_event_moves"' in mig and len("0190_event_uniform") <= 32
    assert "op.execute(\"SET" not in mig and "def downgrade" in mig
    models = _read("app/models.py")
    assert "uniform_kind = Column(String(16), nullable=True)" in models and "uniform_note = Column(Text, nullable=True)" in models
    ev = _read("app/routers/events.py")
    assert '"uniform_kind": e.uniform_kind, "uniform_note": e.uniform_note' in ev
    assert ev.count("uniform_kind: Optional[str] = None") == 2           # EventIn y EventUpdate
    assert "clean_uniform_edit" in ev and "uniform_kind" in _read("app/event_template_svc.py")


def test_screens_send_the_two_columns():
    assert "payload.uniform_kind = v.kind" in _read("static/js/nuevo-evento.js")
    modal = _read("templates/_event_edit_modal.html")
    assert 'id="eeUniformHost"' in modal and "paintUniform(ev, tpl)" in modal and "collectUniform()" in modal
    assert ".gw-evf__uniform" in _read("static/css/gw-event-fields.css")


# ---------- espejo en el navegador (Node) ----------
def test_js_renderer_paints_reads_validates_and_formats():
    js = r"""
    const EF = require('./static/js/event-field-render.js');
    const f = { key: 'uniform', type: 'uniform', title: 'Uniforme', required: false, help: '' };
    const html = EF.renderField(f, { value: { kind: 'informal', note: 'Jean y camisa' }, ctx: { idPrefix: 'x' } });
    const fake = (parts) => ({ querySelectorAll: () => parts.map((p) => Object.assign({ dataset: { evfPart: p.part } }, p)) });
    const read1 = EF.readField(f, fake([{ part: 'kind', value: 'traje_negro', checked: false }, { part: 'kind', value: 'otra', checked: true }, { part: 'note', value: '  Camiseta del cliente ' }]));
    const read0 = EF.readField(f, fake([{ part: 'kind', value: 'traje_negro', checked: false }, { part: 'note', value: '' }]));
    const out = {
      html, read1, read0,
      vOtra: EF.validateValue(f, { kind: 'otra', note: '' }),
      vReq: EF.validateValue(Object.assign({}, f, { required: true }), null),
      vOk: EF.validateValue(f, { kind: 'traje_negro', note: '' }),
      vNoKind: EF.validateValue(f, { kind: null, note: 'x' }),
      fmt: EF.formatValue(f, { kind: 'traje_negro', note: 'Corbata' }),
      disp: EF.displayValue(f, { uniform_kind: 'otra', uniform_note: 'Camiseta azul' }),
      none: EF.displayValue(f, { uniform_kind: null }),
      card: EF.cardModel({ uniform_kind: 'traje_negro', uniform_note: 'Corbata dorada', switches: {}, extra: {} },
                         { zones: { top: [], left: [], right: [], bottom: [{ key: 'uniform', label: true }] }, fields: { uniform: f }, ctx: {} }).bottom,
    };
    console.log(JSON.stringify(out));
    """
    o = json.loads(subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    h = o["html"]
    assert len(re.findall(r'type="radio"', h)) == 3 and 'name="x_uniform_kind"' in h and 'role="radiogroup"' in h
    assert "Traje negro" in h and "Informal" in h and "Otra" in h
    assert 'value="informal" data-evf-key="uniform" data-evf-part="kind" checked' in h
    assert "Observaciones del uniforme informal" in h and "Jean y camisa</textarea>" in h and 'maxlength="500"' in h
    assert o["read1"] == {"kind": "otra", "note": "Camiseta del cliente"} and o["read0"] is None
    assert "Otra" in o["vOtra"] and "obligatorio" in o["vReq"] and o["vOk"] is None and "elige" in o["vNoKind"]
    assert o["fmt"] == "Traje negro: Corbata" and o["disp"] == "Camiseta azul" and o["none"] == ""
    assert o["card"] == [{"key": "uniform", "type": "uniform", "title": "Uniforme", "label": True, "text": "Traje negro: Corbata dorada"}]


def test_js_note_label_changes_with_the_option():
    src = _read("static/js/event-field-render.js")
    for label in ("Observaciones del traje negro", "Observaciones del uniforme informal", "Describe el uniforme"):
        assert label in src
    assert "function syncUniform(radio)" in src and "syncUniform(sel)" in src


# ---------- API (con base) ----------
def _payload(coord_id, code="UNI-1", **extra):
    base = {"tenant_id": "acme", "event_code": code, "name": "Nuevo", "location": "L", "address": "D", "country": "CO", "city": "Bogotá",
            "start_date": "2026-11-01", "end_date": "2026-11-02", "setup_date": "2026-10-31", "event_time_start": "08:00", "event_time_end": "18:00",
            "setup_time_start": "06:00", "setup_time_end": "07:00", "coordinator_staff_id": coord_id}
    base.update(extra)
    return base


def test_api_create_and_edit_uniform(client, factory):
    from tests.conftest import login
    factory.tenant("acme")
    factory.staff("super_admin", "root")
    com = factory.staff("comercial", "com1")
    coord = factory.staff("coordinador", "coord1")
    login(client, "root")
    r = client.post("/api/events", json=_payload(coord.id, commercial_staff_id=com.id, uniform_kind="otra", uniform_note=""))
    assert r.status_code == 400 and "Otra" in r.json()["detail"]
    r = client.post("/api/events", json=_payload(coord.id, commercial_staff_id=com.id, uniform_kind="smoking"))
    assert r.status_code == 400
    ev = client.post("/api/events", json=_payload(coord.id, commercial_staff_id=com.id, uniform_kind="traje_negro", uniform_note=" Corbata dorada ")).json()
    assert ev["uniform_kind"] == "traje_negro" and ev["uniform_note"] == "Corbata dorada"
    r = client.patch(f"/api/events/{ev['id']}", json={"uniform_kind": "otra"})          # la nota guardada se conserva y vale como descripción
    assert r.status_code == 200 and r.json()["uniform_kind"] == "otra" and r.json()["uniform_note"] == "Corbata dorada"
    r = client.patch(f"/api/events/{ev['id']}", json={"uniform_note": ""})
    assert r.status_code == 400 and "Otra" in r.json()["detail"]
    r = client.patch(f"/api/events/{ev['id']}", json={"uniform_kind": "informal", "uniform_note": ""})
    assert r.status_code == 200 and r.json()["uniform_kind"] == "informal" and r.json()["uniform_note"] is None
    r = client.patch(f"/api/events/{ev['id']}", json={"name": "Otro nombre"})          # editar otra cosa no toca el uniforme
    assert r.json()["uniform_kind"] == "informal"
    r = client.patch(f"/api/events/{ev['id']}", json={"uniform_kind": None, "uniform_note": None})
    assert r.status_code == 200 and r.json()["uniform_kind"] is None
    ev2 = client.post("/api/events", json=_payload(coord.id, commercial_staff_id=com.id, code="UNI-2")).json()
    assert ev2["uniform_kind"] is None and ev2["uniform_note"] is None
