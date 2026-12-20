"""Escarapela con texto largo y ancho máximo (18-dic-2026, pedido de Juan David con etiquetas reales de 62 mm).

- Interruptor GENERAL de la plantilla `text_overflow`: 'grow' («Dar prioridad al texto», la escarapela se alarga) | 'shrink' («Respetar el tamaño», achica y «…»).
  Plantillas NUEVAS: 'grow'. Plantillas ya guardadas (sin el campo, NULL): 'shrink', hasta que el usuario cambie el interruptor.
- La plantilla nueva usa el ancho máximo de la etiqueta (1 mm a cada lado), como el software anterior.
El cálculo de líneas y desplazamiento está en tests/js/badge_text_flow_check.js; la composición con el alto alargado en tests/js/label_grow_check.js."""
import pathlib

from app.models import BadgeTemplate, SavedBadgeTemplate
from app.routers import badges
from tests.test_carga_por_pasos import login

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _put(client, ev, **extra):
    body = {"name": "Prueba", "width_mm": 62, "height_mm": 100, "orientation": "vertical", "background_type": "color", "background_value": "#ffffff", "elements": []}
    body.update(extra)
    return client.put(f"/api/events/{ev.id}/badge-template", json=body)


def test_a_new_template_gives_priority_to_the_text_and_uses_the_full_width(client, factory):
    factory.staff("coordinador", "coord1")
    ev = factory.event("creado")
    login(client, "coord1")
    t = client.get(f"/api/events/{ev.id}/badge-template").json()
    assert t["text_overflow"] == "grow"
    for el in t["elements"]:                                    # nombre, apellido y entidad: de borde a borde (1 mm a cada lado)
        assert el["x"] == 1 and el["width"] == 60, el["id"]


def test_a_saved_template_without_the_field_keeps_the_old_behaviour(client, factory, db):
    factory.staff("coordinador", "coord1")
    ev = factory.event("creado")
    db.add(BadgeTemplate(tenant_id=ev.tenant_id, event_id=ev.id, category=None, kind="badge", name="Vieja", width_mm=62, height_mm=100, orientation="vertical",
                         background_type="color", background_value="#FFFFFF", elements_json='[{"id": "a", "type": "text_static", "content": "Hola", "x": 5, "y": 5, "width": 52, "height": 8}]'))
    db.commit()
    login(client, "coord1")
    t = client.get(f"/api/events/{ev.id}/badge-template").json()
    assert t["text_overflow"] == "shrink"
    assert t["elements"][0]["x"] == 5 and t["elements"][0]["width"] == 52          # sus posiciones son del usuario: no se tocan
    assert _put(client, ev, elements=t["elements"]).json()["text_overflow"] == "shrink"          # un cliente que no manda el campo no lo cambia
    assert _put(client, ev, text_overflow="grow").json()["text_overflow"] == "grow"
    assert client.get(f"/api/events/{ev.id}/badge-template").json()["text_overflow"] == "grow"
    assert _put(client, ev, text_overflow="shrink").json()["text_overflow"] == "shrink"
    r = _put(client, ev, text_overflow="largo")
    assert r.status_code == 400 and "texto largo" in r.json()["detail"]


def test_the_mode_travels_with_save_as_and_import(client, factory, db):
    factory.staff("coordinador", "coord1")
    ev, other = factory.event("creado"), factory.event("creado")
    login(client, "coord1")
    assert _put(client, ev, text_overflow="shrink").status_code == 200
    saved_id = client.post(f"/api/events/{ev.id}/badge-template/save-as", json={"name": "Respeta"}).json()["id"]
    assert db.get(SavedBadgeTemplate, saved_id).text_overflow == "shrink"
    assert client.get(f"/api/events/{other.id}/badge-template").json()["text_overflow"] == "grow"
    assert client.post(f"/api/events/{other.id}/badge-template/import/{saved_id}").json()["text_overflow"] == "shrink"


def test_the_certificate_does_not_grow():
    class Cert:                                                 # el certificado (A4) no tiene el campo: «respetar el tamaño»
        text_overflow = None
    assert badges.text_overflow_of(Cert()) == "shrink"
    assert badges.TEXT_OVERFLOW_NEW == "grow" and set(badges.TEXT_OVERFLOW_MODES) == {"grow", "shrink"}
    assert all(e["x"] == 1 and e["width"] == 60 for e in badges.DEFAULT_ELEMENTS)


def test_the_designer_has_the_big_switch_and_new_texts_use_the_full_width():
    html = (ROOT / "templates" / "badge_editor.html").read_text(encoding="utf-8")
    assert 'name="textOverflow" value="grow"' in html and 'name="textOverflow" value="shrink"' in html
    assert "Dar prioridad al texto (la escarapela se alarga)" in html and "Respetar el tamaño (achicar la letra y cortar con «…»)" in html
    assert "{% if not is_cert %}" in html.split('id="overflowBox"')[0][-400:]          # solo escarapelas
    assert "const EDGE_MM = 1;" in html and "fullWidthText()" in html
    assert "EMPAQUES INDUSTRIALES DE COLOMBIA S.A.S." in html                          # la vista previa muestra el modo con un dato largo
    assert "BadgeRender.flowLayout(template, sampleData())" in html                     # aviso si se pasa de los 96 mm imprimibles


def test_the_three_print_paths_use_the_grown_height_from_the_same_render():
    render = (ROOT / "static" / "js" / "badge-render.js").read_text(encoding="utf-8")
    compose = (ROOT / "static" / "js" / "label-compose.js").read_text(encoding="utf-8")
    assert "container.dataset.heightMm" in render and "overflowMode(template) === 'grow'" in render
    assert "shot.gwHeightMm = grownH" in compose and "if (shot && shot.gwHeightMm > 0) tplH = shot.gwHeightMm;" in compose
    assert "var MAX_IMG_MM = 96;" in compose                                            # el tope físico no cambia


def test_migration_is_additive_and_chained():
    mig = (ROOT / "alembic" / "versions" / "0191_badge_text_overflow.py").read_text(encoding="utf-8")
    assert 'revision = "0191_badge_text_overflow"' in mig and 'down_revision = "0190_event_uniform"' in mig and len("0191_badge_text_overflow") <= 32
    assert "SET " not in mig
