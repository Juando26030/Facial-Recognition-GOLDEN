"""1-dic-2026: la CONFIGURACIÓN del evento compartido viaja entre servidores locales con la nube como puente (app/config_sync.py).
Se simula «nube» y «servidor local» con dos eventos en la misma base: lo que se cambia en uno llega al otro, sin ids, sin pisar con datos viejos y sin ir y volver."""
import pathlib

from app import config_sync
from app.models import BadgeTemplate, Event, EventArea, EventFieldConfig, InventoryItem

SRC = pathlib.Path(__file__).resolve().parent.parent


def _wire(db, cloud):
    """`call` de node_sync, pero contra la «nube» que es otro evento de la misma base."""
    def call(method, path, body=None):
        ev = db.get(Event, cloud.id)
        if method == "POST":
            out = config_sync.cloud_push(db, ev, body["sections"], body.get("files"))
        else:
            q = dict(p.split("=") for p in path.split("?", 1)[1].split("&"))
            out = config_sync.cloud_pull(db, ev, {k: v for k, v in q.items() if v.isdigit()})
        db.commit()
        return out
    return call


def test_pure_state_and_digest_ignore_noise():
    assert config_sync.digest({"a": 1, "b": [1, 2]}) == config_sync.digest({"b": [1, 2], "a": 1})
    class E:
        config_sync_json = '{"v": {"evento": 3, "raro": 9}, "h": {"campos": "x"}}'
    st = config_sync.load_state(E())
    assert st == {"v": {"evento": 3}, "h": {"campos": "x"}}
    assert "status" in config_sync.EVENT_EXCLUDE and "tenant_id" in config_sync.EVENT_EXCLUDE and "cloud_event_id" in config_sync.EVENT_EXCLUDE


def test_snapshot_applied_elsewhere_gives_the_same_digest(db, factory):
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    a.code_enabled, a.categories, a.directory_page_size = True, '["VIP", "General"]', 20
    db.add_all([EventFieldConfig(event_id=a.id, field_key="opcional_1", label="Talla", required=True, highlight_color="#ffe066"),
                EventArea(event_id=a.id, name="Salón")])
    db.flush()
    salon = db.query(EventArea).filter_by(event_id=a.id, name="Salón").one()
    db.add_all([EventArea(event_id=a.id, name="Entrada A", parent_id=salon.id), InventoryItem(event_id=a.id, name="Agua", initial_qty=50, max_per_person=1),
                BadgeTemplate(event_id=a.id, tenant_id=a.tenant_id, name="Escarapela", elements_json="[]")])
    db.commit()
    snap = config_sync.snapshot(db, a)
    for s in config_sync.SECTIONS:
        config_sync.apply_section(db, b, s, snap[s])
    db.commit()
    other = config_sync.snapshot(db, b)
    assert all(config_sync.digest(snap[s]) == config_sync.digest(other[s]) for s in config_sync.SECTIONS)
    sub = db.query(EventArea).filter_by(event_id=b.id, name="Entrada A").one()
    assert db.get(EventArea, sub.parent_id).name == "Salón" and b.code_enabled is True and b.event_code != a.event_code


def test_local_first_cycle_only_downloads_then_changes_travel_both_ways(db, factory):
    cloud, local, other = factory.event("en_proceso"), factory.event("en_proceso"), factory.event("en_proceso")
    cloud.directory_page_size = 30
    db.add(EventFieldConfig(event_id=cloud.id, field_key="opcional_1", label="Talla"))
    local.directory_page_size = 99                       # configuración VIEJA en el servidor: no debe pisar la de la nube
    db.commit()
    call = _wire(db, cloud)
    first = config_sync.local_cycle(db, local, call)
    assert first["sent"] == [] and "evento" in first["got"] and local.directory_page_size == 30
    assert db.query(EventFieldConfig).filter_by(event_id=local.id, field_key="opcional_1").one().label == "Talla"
    assert config_sync.local_cycle(db, local, call) == {"sent": [], "got": []}          # nada nuevo: nada va ni vuelve
    # otro servidor se une y cambia un campo y agrega una zona: le llega al primero
    config_sync.local_cycle(db, other, call)
    db.query(EventFieldConfig).filter_by(event_id=other.id, field_key="opcional_1").one().required = True
    db.add(EventArea(event_id=other.id, name="VIP"))
    db.commit()
    assert set(config_sync.local_cycle(db, other, call)["sent"]) == {"campos", "zonas"}
    got = config_sync.local_cycle(db, local, call)
    assert set(got["got"]) == {"campos", "zonas"} and got["sent"] == []
    assert db.query(EventFieldConfig).filter_by(event_id=local.id, field_key="opcional_1").one().required is True
    assert db.query(EventArea).filter_by(event_id=local.id, name="VIP").count() == 1
    assert config_sync.local_cycle(db, other, call) == {"sent": [], "got": []}          # al que lo mandó no le vuelve
    # un cambio hecho directamente en la nube también llega
    cloud = db.get(Event, cloud.id)
    cloud.code_enabled = True
    db.commit()
    assert "evento" in config_sync.local_cycle(db, local, call)["got"] and db.get(Event, local.id).code_enabled is True


def test_removed_zone_is_archived_not_deleted(db, factory):
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    db.add(EventArea(event_id=b.id, name="Vieja"))
    db.commit()
    config_sync.apply_section(db, b, "zonas", config_sync.snapshot(db, a)["zonas"])
    db.commit()
    z = db.query(EventArea).filter_by(event_id=b.id, name="Vieja").one()
    assert z.archived_at is not None


def test_wiring_routes_cycle_and_migration():
    api = (SRC / "app/routers/node_api.py").read_text(encoding="utf-8")
    assert '"/node/events/{event_id}/config"' in api and "config_sync.cloud_pull" in api and "config_sync.cloud_push" in api and "is_shared(event)" in api
    ns = (SRC / "app/node_sync.py").read_text(encoding="utf-8")
    assert ns.index("_sync_config(db, event)") < ns.index("_push_persons(db, event)\n        _push_logs(db, event)\n        _push_records(db, event)\n        _push_extra(db, event)\n        pulled")
    mig = (SRC / "alembic/versions/0173_config_sync.py").read_text(encoding="utf-8")
    assert 'down_revision = "0172_field_highlight"' in mig and len("0173_config_sync") <= 32
