"""18-dic-2026, pedidos de Juan David sobre el QR de contacto de la escarapela: «eliminar que el id salga en vCard», «arreglar visualmente» la tarjeta, «al poner vCard por URL
sigue saliendo al imprimir saturado el QR» y «la URL no sirve para el contacto».

  · El QR de contacto (vCard, MECARD o enlace) ya no lleva la cédula: lleva `gwt.<id>.<firma>` (app/dynamic_qr.make_tag), que la puerta resuelve con /api/qr/resolve.
  · El modo enlace lleva SOLO la ruta corta /t/<id>.<firma> (nivel L, pocos cuadritos), la misma en los tres caminos de impresión (todos leen badge-print-data).
  · /t/<id>.<firma> es pública (servicio `publico`, Firebase la envía allá), sin sesión ni sondeos: tarjeta pintada en el servidor y «Guardar contacto» (.vcf 3.0).
Las pruebas JS de los caminos de impresión: tests/js/qr_contact_tag_check.js."""
import pathlib
import shutil
import subprocess

import pytest

from app import dynamic_qr, qr_vcard

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ puras
def test_tag_is_opaque_short_signed_and_survives_a_spanish_keyboard_scanner():
    tag = dynamic_qr.make_tag(7, 123456)
    assert tag.startswith("gwt.123456.") and len(tag) <= 30 and tag == tag.lower() and all(c.isalnum() or c == "." for c in tag)
    assert dynamic_qr.verify_tag(dynamic_qr.parse_tag(tag), 7)
    assert not dynamic_qr.verify_tag(dynamic_qr.parse_tag(tag), 8), "la firma depende del evento"
    other = dynamic_qr.make_tag(7, 123457)
    assert not dynamic_qr.verify_tag({"att_id": 123457, "sig": tag.rsplit(".", 1)[1]}, 7) and other != tag
    path = dynamic_qr.tag_path(7, 123456)
    assert dynamic_qr.parse_tag("https://app.golden-eventos.com/t/" + path) == dynamic_qr.parse_tag(tag)
    assert dynamic_qr.parse_tag("https\u00d1--app.golden-eventos.com-t-" + path) == dynamic_qr.parse_tag(tag), "lector que «teclea» con el teclado en español"
    assert dynamic_qr.parse_tag(qr_vcard.build("Ana", "Mora", "300", note=tag)) == dynamic_qr.parse_tag(tag)
    assert dynamic_qr.parse_tag("1016100329") is None and dynamic_qr.parse_tag("https://x.co/tarjeta/" + "a" * 24) is None
    assert dynamic_qr.parse(tag) is None, "no se confunde con el código dinámico de la credencial digital"


def test_unsigned_tag_from_offline_printing_only_locates_the_person_at_the_door():
    """Impresión SIN RED (kiosk-sw.js): «gwt.<id>.» con la firma vacía. La puerta lo usa para ubicar a la persona; la tarjeta pública /t/ exige firma."""
    assert dynamic_qr.make_unsigned_tag(55) == "gwt.55."
    assert dynamic_qr.parse_tag("gwt.55.") == {"att_id": 55, "sig": ""} and dynamic_qr.parse_tag(qr_vcard.build("Ana", note="gwt.55.")) == {"att_id": 55, "sig": ""}
    assert not dynamic_qr.verify_tag(dynamic_qr.parse_tag("gwt.55."), 1)
    assert dynamic_qr.parse_tag_path("55.") is None and dynamic_qr.parse_tag("https://x.co/t/55.") is None
    src = (ROOT / "app/routers/qr_resolve.py").read_text(encoding="utf-8")
    assert 'or not tag["sig"]' in src
    sw = (ROOT / "static/js/kiosk-sw.js").read_text(encoding="utf-8")
    assert "qr_tag: u.att_id ? 'gwt.' + u.att_id + '.' : ''" in sw
    api = (ROOT / "app/routers/api.py").read_text(encoding="utf-8")
    assert '"att_id": att.id if att else None' in api


def test_js_offline_door_lookup_and_offline_print_check_passes():
    r = _node("tests/js/kiosk_sw_print_check.js")
    assert r.returncode == 0 and "kiosk_sw_print_check: OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]


def test_vcard_mecard_and_link_without_code_carry_no_note_nor_fragment():
    card = qr_vcard.build("Ana", "Mora", "300", note="")
    assert "NOTE" not in card and card.endswith("END:VCARD")
    assert "NOTE" not in qr_vcard.build_mecard("Ana", "Mora", "300", note="") and qr_vcard.build_mecard("Ana", note="").endswith(";;")
    assert qr_vcard.build_link("https://x.co/t/1.abc", "") == "https://x.co/t/1.abc"


def test_exhibitor_reads_the_printed_badge_tag():
    from app import contacts
    tag = dynamic_qr.make_tag(3, 99)
    assert contacts.parse_scanned(qr_vcard.build("Ana", note=tag)) == {"kind": "tag", "att_id": 99, "sig": tag.rsplit(".", 1)[1]}
    assert contacts.parse_scanned("https://app.golden-eventos.com/t/" + dynamic_qr.tag_path(3, 99))["kind"] == "tag"


def test_card_fields_follow_the_link_qr_of_the_design():
    from app import contacts
    assert contacts.badge_qr_fields([{"type": "qr", "qr_mode": "link", "vcard_fields": ["org", "email", "categories"]}]) == {"org", "email"}
    assert contacts.badge_qr_fields([{"type": "qr", "qr_mode": "link"}]) == {"phone"}, "sin marcar: nombre y teléfono, como la vCard"
    assert contacts.badge_qr_fields([{"type": "qr", "qr_mode": "vcard", "vcard_fields": ["email"]}]) == {"phone"}
    assert contacts.whatsapp_number("300 123 4567") == "573001234567" and contacts.whatsapp_number("+1 (555) 010-2030") == "15550102030"
    assert contacts.whatsapp_number("601 555 1234") == "" and contacts.whatsapp_number("") == ""


def test_short_path_is_public_and_firebase_sends_it_to_the_public_service():
    from app import appmode
    assert appmode.route_allowed("/t/{code}", mode="publico") and appmode.route_allowed("/t/{code}/vcard", mode="publico")
    assert not appmode.route_allowed("/t/{code}", mode="web")
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_config", ROOT / "deploy/firebase/make_config.py")
    mc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mc)
    rw = mc.rewrites("-staging", "us-east4")
    assert {"source": "/t/**", "run": {"serviceId": "golden-publico-staging", "region": "us-east4"}} in rw
    assert rw.index(next(r for r in rw if r["source"] == "/t/**")) < rw.index(next(r for r in rw if r["source"] == "**"))


def test_contact_page_is_rendered_by_the_server_with_the_design_system_and_no_polling():
    html = (ROOT / "templates/contact_card.html").read_text(encoding="utf-8")
    assert "_contact_public_head.html" in html and "gw-btn--primary" in html and "Guardar contacto" in html and "vcard_url" in html
    assert "tel:" in html and "mailto:" in html and "wa.me/" in html
    assert "contact-card.js" not in html and "setInterval" not in html and "fetch(" not in html
    assert not any(c in html for c in ("#fff", "#FFF", "px;")), "solo tokens --gw-*"
    assert "{{ card.id" not in html and "cedula" not in html.lower()


def test_badge_print_data_brings_the_tag_and_the_short_link_and_no_card_rows():
    src = (ROOT / "app/routers/badges.py").read_text(encoding="utf-8")
    assert '"qr_tag": qr_tag' in src and 'f"{base}/t/{dynamic_qr.tag_path(event.id, attendee.id)}"' in src
    assert "contacts.person_card" not in src, "imprimir ya no escribe filas de tarjetas"


def _node(*args):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node no está instalado")
    return subprocess.run([node, *args], capture_output=True, text=True, cwd=ROOT, timeout=60)


def test_js_print_paths_check_passes():
    r = _node("tests/js/qr_contact_tag_check.js")
    assert r.returncode == 0 and "qr_contact_tag_check OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]


@pytest.mark.parametrize("note", ["", "gwt.123456.k3j9a8x0p2qz"])
def test_js_and_python_build_the_same_card_with_or_without_code(note):
    import json
    expr = f"const V=require('./static/js/vcard.js');console.log(JSON.stringify([V.build({{first_name:'Ana',last_name:'Mora',phone:'300',note:{json.dumps(note)}}}),V.buildMecard({{first_name:'Ana',note:{json.dumps(note)}}}),V.buildLink('https://x.co/t/1.a',{json.dumps(note)})]))"
    r = _node("-e", expr)
    assert json.loads(r.stdout) == [qr_vcard.build("Ana", "Mora", "300", note=note), qr_vcard.build_mecard("Ana", note=note), qr_vcard.build_link("https://x.co/t/1.a", note)]


# ------------------------------------------------------------------ con base de datos
def _link_template(db, ev, fields):
    from app.models import BadgeTemplate
    tpl = BadgeTemplate(tenant_id=ev.tenant_id, event_id=ev.id, category=None, kind="badge", name="E", width_mm=62.0, height_mm=100.0, orientation="vertical",
                        background_type="color", background_value="#FFFFFF")
    tpl.set_elements([{"id": "q", "type": "qr", "x": 1, "y": 1, "width": 20, "height": 20, "variables": ["id"], "qr_mode": "link", "vcard_fields": fields}])
    db.add(tpl)
    db.commit()


def _person(db, factory, **extra):
    from app.models import EventAttendee
    ev = factory.event("en_proceso", **extra)
    u = factory.person(ev, "1016100329", "María", "Pérez", registered=True)
    u.phone, u.email, u.entity, u.role = "3001234567", "maria@correo.com", "Orum", "Gerente"
    db.commit()
    att = db.query(EventAttendee).filter_by(event_id=ev.id, user_id="1016100329").one()
    return ev, att


def test_print_data_has_no_cedula_in_the_qr_fields(client, factory, db):
    from tests.conftest import login
    ev, att = _person(db, factory)
    factory.staff("admin", "adminqr")
    assert login(client, "adminqr").status_code == 302
    d = client.get(f"/api/users/1016100329/badge-print-data?event_id={ev.id}").json()
    assert d["qr_tag"] == dynamic_qr.make_tag(ev.id, att.id)
    assert d["card_url"].endswith("/t/" + dynamic_qr.tag_path(ev.id, att.id)) and "1016100329" not in d["card_url"] + d["qr_tag"]
    assert len(d["card_url"].rsplit("/t/", 1)[1]) <= 25
    r = client.post("/api/qr/resolve", json={"text": qr_vcard.build("María", note=d["qr_tag"]), "event_id": ev.id, "purpose": "area"})
    assert r.status_code == 200 and r.json()["cedula"] == "1016100329"
    assert client.post("/api/qr/resolve", json={"text": d["card_url"], "event_id": ev.id, "purpose": "inventory"}).json()["cedula"] == "1016100329"
    unsigned = client.post("/api/qr/resolve", json={"text": qr_vcard.build("María", note=dynamic_qr.make_unsigned_tag(att.id)), "event_id": ev.id, "purpose": "area"})
    assert unsigned.status_code == 200 and unsigned.json()["cedula"] == "1016100329", "impresa sin red: la puerta la ubica igual"
    rows = client.get(f"/api/users?event_id={ev.id}").json()
    assert next(r for r in rows if r["id"] == "1016100329")["att_id"] == att.id, "la copia del dispositivo trae el id de la inscripción"
    other = factory.event("en_proceso")
    assert client.post("/api/qr/resolve", json={"text": d["qr_tag"], "event_id": other.id}).status_code in (400, 403, 404), "el código de un evento no sirve en otro"


def test_short_card_page_and_vcf(client, factory, db):
    ev, att = _person(db, factory)
    _link_template(db, ev, ["phone", "email", "org"])
    code = dynamic_qr.tag_path(ev.id, att.id)
    page = client.get(f"/t/{code}")
    assert page.status_code == 200 and "María Pérez" in page.text and "3001234567" in page.text and "maria@correo.com" in page.text and "Orum" in page.text
    assert "Gerente" not in page.text, "solo los datos marcados en el diseño"
    assert "1016100329" not in page.text and "no-store" in page.headers.get("cache-control", "")
    v = client.get(f"/t/{code}/vcard")
    assert v.status_code == 200 and v.headers["content-type"].startswith("text/vcard") and "charset=utf-8" in v.headers["content-type"]
    assert 'attachment; filename="' in v.headers["content-disposition"] and v.headers["content-disposition"].endswith('.vcf"')
    body = v.text
    assert body.startswith("BEGIN:VCARD\r\nVERSION:3.0\r\n") and "N:Pérez;María;;;" in body and "FN:María Pérez" in body and "ORG:Orum" in body
    assert "TEL;TYPE=CELL:3001234567" in body and "EMAIL;TYPE=INTERNET:maria@correo.com" in body and "TITLE" not in body and "1016100329" not in body


@pytest.mark.parametrize("bad", ["nope", "123.abcdefghijkl", "999999.abcdefghijkl"])
def test_invalid_or_forged_code_is_a_clean_404(client, factory, db, bad):
    ev, att = _person(db, factory)
    forged = bad if bad != "123.abcdefghijkl" else f"{att.id}.abcdefghijkl"
    r = client.get(f"/t/{forged}")
    assert r.status_code == 404 and "Contacto no disponible" in r.text
    assert client.get(f"/t/{forged}/vcard").status_code == 404
    assert client.get(f"/t/{att.id}.").status_code == 404, "sin firma no abre la tarjeta pública"


def test_archived_event_closes_the_card(client, factory, db):
    from app.timeutil import utcnow
    ev, att = _person(db, factory)
    ev.archived_at = utcnow()
    db.commit()
    assert client.get(f"/t/{dynamic_qr.tag_path(ev.id, att.id)}").status_code == 404


# ------------------------------------------------------------------ 18-dic-2026 (2.ª parte, fotos de Juan David): el código fuera de NOTE y el lector 2D con teclado en español
def test_code_goes_in_x_gw_not_in_note_so_the_phone_does_not_show_it():
    """El contacto guardado en el celular mostraba la cédula en «Notas»: el código va en la propiedad propia X-GW (Android e iPhone no muestran «X-» desconocidas)."""
    tag = dynamic_qr.make_tag(7, 123456)
    card, mecard = qr_vcard.build("Ana", "Mora", "300", note=tag), qr_vcard.build_mecard("Ana", "Mora", "300", note=tag)
    assert "NOTE" not in card and "\nX-GW:" + tag + "\n" in card and "NOTE" not in mecard and "X-GW:" + tag + ";" in mecard
    assert qr_vcard.unwrap(card) == tag and qr_vcard.unwrap(mecard) == tag and qr_vcard.unwrap(card.replace("\n", "")) == tag
    assert dynamic_qr.parse_tag(card) == dynamic_qr.parse_tag(tag) and dynamic_qr.parse_tag(mecard) == dynamic_qr.parse_tag(tag)
    # escarapelas YA impresas con NOTE:GW: se siguen leyendo
    assert qr_vcard.unwrap(card.replace("X-GW:", "NOTE:GW:")) == tag and qr_vcard.unwrap(mecard.replace("X-GW:", "NOTE:GW:")) == tag


def test_js_spanish_keyboard_scanner_takes_only_the_code():
    r = _node("tests/js/qr_lector_teclado_es_check.js")
    assert r.returncode == 0 and "qr_lector_teclado_es_check OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]
