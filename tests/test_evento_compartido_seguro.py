"""Evento compartido «a prueba de fallas» (0182, 4-dic-2026, docs/23_EVENTO_COMPARTIDO_NUBE.md § «4-dic-2026: a prueba de fallas»).

Pieza 2: un solo estado para todos los servidores (solo avanza por sincronización; reabrir es a mano).
Pieza 3: «Pasar todo el evento a internet» desde un servidor, con el estado de cada uno y la palabra PASAR si alguno no está al día; la nube ya no suelta a ciegas.
Pieza 4: el servidor que quedó fuera sigue subiendo (subida tardía, 7 días), no registra más y nunca purga con pendientes.
"""
import json
import pathlib
from datetime import timedelta

import pytest

from app import event_lease, node_sync
from app.models import AccessLog, AuditAction, Event
from app.timeutil import utcnow
from tests.conftest import login
from tests.test_evento_compartido import _hdr, _nodes

SRC = pathlib.Path(__file__).resolve().parent.parent


def _shared(client, db, factory, names, status="en_proceso"):
    tokens = _nodes(db, factory, *names)
    ev = factory.event(status, local_shared=True, local_mode="cloud")
    factory.person(ev, "1001")
    for t in tokens:
        assert client.post(f"/api/node/events/{ev.id}/lease", headers=_hdr(t)).status_code == 200
    return ev.id, tokens


def _changes(client, ev_id, token, **params):
    return client.get(f"/api/node/events/{ev_id}/changes", params=params, headers=_hdr(token))


# ------------------------------------------------------------------ texto / puro
def test_migration_0182_shape():
    src = (SRC / "alembic" / "versions" / "0182_compartido_a_prueba.py").read_text(encoding="utf-8")
    assert 'revision = "0182_compartido_a_prueba"' in src and 'down_revision = "0181_consumo_y_bingo_sync"' in src and len("0182_compartido_a_prueba") <= 32
    for col in ("last_seen_at", "pending_count", "pending_reported_at", "local_left_out_json", "local_left_out_at", "sync_status_seen", "sync_released_at"):
        assert col in src
    assert "SET " not in src.split('"""', 2)[2]


def test_status_only_moves_forward():
    assert event_lease.status_forward("creado", "en_proceso") and event_lease.status_forward("en_proceso", "finalizado")
    assert not event_lease.status_forward("finalizado", "en_proceso") and not event_lease.status_forward("en_proceso", "en_proceso")
    assert not event_lease.status_forward("creado", "otro")


def test_cloud_button_no_longer_releases_blind_and_screens_use_the_shared_window():
    modal = (SRC / "templates" / "_event_edit_modal.html").read_text(encoding="utf-8")
    assert "GWReleaseAll.run" in modal and "/lease/nodes" in modal and "js/gw-release-all.js" in modal and "js/gw-confirm-typed.js" in modal
    assert "debe haber subido todo lo pendiente (sincronizar con la nube). ¿Pasarlo a internet ahora?" not in modal          # el «suelta a ciegas» de antes
    page = (SRC / "static" / "js" / "sincronizacion-page.js").read_text(encoding="utf-8")
    assert "/release-all" in page and "/nodes" in page and "Este evento ya está en internet. Lo que quedó aquí se está subiendo" in page
    js = (SRC / "static" / "js" / "gw-release-all.js").read_text(encoding="utf-8")
    assert "alert(" not in js and "confirm(" not in js.replace("showConfirm(", "") and "Salir solo este servidor" in js and "Pasar todo el evento a internet" in js


# ------------------------------------------------------------------ Pieza 2: estado repartido entre dos servidores
def test_status_set_on_one_server_reaches_the_other(client, factory, db):
    ev_id, (a, b) = _shared(client, db, factory, ("Puerta A", "Puerta B"), status="creado")
    r = _changes(client, ev_id, a, status="en_proceso", manual=1, pending=0)          # en A lo pusieron «en proceso» a mano
    assert r.status_code == 200 and r.json()["status"] == "en_proceso"
    assert _changes(client, ev_id, b, status="creado", manual=0, pending=0).json()["status"] == "en_proceso"          # B (sin cambio propio) no lo devuelve
    assert _changes(client, ev_id, b, status="creado", manual=1).json()["status"] == "en_proceso"          # ni siquiera «a mano»: nunca retrocede por sincronización
    db.expire_all()
    assert db.get(Event, ev_id).status == "en_proceso"
    assert db.query(AuditAction).filter_by(action="status_sync").count() == 1


def test_local_copy_applies_cloud_status_forward_only_and_keeps_a_manual_reopen(db, factory):
    ev = factory.event("creado", cloud_event_id=77, local_shared=True, sync_status_seen="creado")
    assert node_sync.status_report(ev) == {"status": "creado", "manual": 0}
    assert node_sync.apply_cloud_status(db, ev, "en_proceso") is True and ev.status == "en_proceso"
    assert node_sync.apply_cloud_status(db, ev, "finalizado") is True and ev.status == "finalizado"
    ev.status = "en_proceso"                                     # reabierto A MANO en este servidor
    assert node_sync.status_report(ev)["manual"] == 1
    assert node_sync.apply_cloud_status(db, ev, "finalizado") is False and ev.status == "en_proceso"          # la nube no cambió: no se deshace la reapertura
    ev2 = factory.event("en_proceso", cloud_event_id=78, local_shared=True, sync_status_seen="creado")          # cambio viejo hecho sin red; otro ya finalizó
    assert node_sync.apply_cloud_status(db, ev2, "finalizado") is True and ev2.status == "finalizado"


def test_fast_cycle_runs_when_the_cloud_says_in_progress(db, factory):
    ev = factory.event("creado", cloud_event_id=77, local_shared=True, sync_status_seen="en_proceso")
    quiet = factory.event("creado", cloud_event_id=78, local_shared=True, sync_status_seen="creado")
    gone = factory.event("en_proceso", cloud_event_id=79, local_shared=True, sync_released_at=utcnow())
    ids = [e.id for e in node_sync.shared_events_now(db)]
    assert ev.id in ids and quiet.id not in ids and gone.id not in ids


# ------------------------------------------------------------------ Pieza 3: pasar todo el evento a internet
def test_release_all_with_everyone_up_to_date(client, factory, db):
    ev_id, (a, b) = _shared(client, db, factory, ("Puerta A", "Puerta B"))
    assert _changes(client, ev_id, b, pending=0).status_code == 200          # B reportó hace un momento: 0 pendientes
    info = client.get(f"/api/node/events/{ev_id}/nodes", headers=_hdr(a)).json()
    by = {n["name"]: n for n in info["nodes"]}
    assert by["Puerta A"]["is_caller"] and by["Puerta B"]["ok"] and info["needs_word"] is False
    assert client.post(f"/api/node/events/{ev_id}/release-all", json={"pending": 3}, headers=_hdr(a)).status_code == 409          # el que llama debe estar al día
    r = client.post(f"/api/node/events/{ev_id}/release-all", json={"pending": 0}, headers=_hdr(a))
    assert r.status_code == 200 and r.json()["leased"] is False
    db.expire_all()
    e = db.get(Event, ev_id)
    assert [n["node"] for n in event_lease.left_out(e)] == ["Puerta B"] and e.shared_nodes == []
    audit = db.query(AuditAction).filter_by(action="lease_release_all").one()
    assert "Puerta A" in audit.detail and "Puerta B: 0 pendientes" in audit.detail


def test_release_all_with_a_silent_server_needs_the_word(client, factory, db):
    ev_id, (a, b, c) = _shared(client, db, factory, ("Puerta A", "Puerta B", "Puerta C"))
    _changes(client, ev_id, b, pending=0)
    _changes(client, ev_id, c, pending=4)                                     # C tiene cosas sin subir
    info = client.get(f"/api/node/events/{ev_id}/nodes", headers=_hdr(a)).json()
    assert info["needs_word"] is True and {n["name"]: n["ok"] for n in info["nodes"]}["Puerta C"] is False
    r = client.post(f"/api/node/events/{ev_id}/release-all", json={"pending": 0}, headers=_hdr(a))
    assert r.status_code == 409 and "PASAR" in r.json()["detail"]
    db.expire_all()
    assert db.get(Event, ev_id).local_node_name == "Puerta A"                # no se soltó nada
    assert client.post(f"/api/node/events/{ev_id}/release-all", json={"pending": 0, "confirm": " pasar "}, headers=_hdr(a)).json()["leased"] is False
    db.expire_all()
    left = {n["node"]: n for n in event_lease.left_out(db.get(Event, ev_id))}
    assert set(left) == {"Puerta B", "Puerta C"} and left["Puerta C"]["pending"] == 4 and left["Puerta C"]["ok"] is False


def test_old_report_does_not_count(client, factory, db):
    ev_id, (a, b) = _shared(client, db, factory, ("Puerta A", "Puerta B"))
    _changes(client, ev_id, b, pending=0)
    db.expire_all()
    row = [n for n in db.get(Event, ev_id).shared_nodes if n.node_name == "Puerta B"][0]
    row.pending_reported_at = utcnow() - timedelta(hours=3)
    db.commit()
    assert client.get(f"/api/node/events/{ev_id}/nodes", headers=_hdr(a)).json()["needs_word"] is True


def test_cloud_button_asks_for_the_word_when_a_server_is_behind(client, factory, db):
    factory.staff("coordinador", "coord_seg")
    ev = factory.event("en_proceso")
    ev_id = ev.id
    login(client, "coord_seg")
    assert client.post(f"/api/events/{ev_id}/lease", json={"node_name": "Portátil 1"}).status_code == 200
    nodes = client.get(f"/api/events/{ev_id}/lease/nodes").json()
    assert nodes["needs_word"] is True and nodes["nodes"][0]["name"] == "Portátil 1" and nodes["nodes"][0]["pending"] is None
    r = client.post(f"/api/events/{ev_id}/lease/release")
    assert r.status_code == 409 and "PASAR" in r.json()["detail"]
    db.expire_all()
    assert db.get(Event, ev_id).local_node_name == "Portátil 1"
    assert client.post(f"/api/events/{ev_id}/lease/release", json={"confirm": "PASAR"}).json()["leased"] is False
    db.expire_all()
    assert [n["node"] for n in event_lease.left_out(db.get(Event, ev_id))] == ["Portátil 1"]          # el servidor que lo tenía puede subir tarde lo suyo


def test_cloud_button_with_shared_server_pending(client, factory, db):
    ev_id, (a, b) = _shared(client, db, factory, ("Puerta A", "Puerta B"))
    _changes(client, ev_id, a, pending=0)
    _changes(client, ev_id, b, pending=2)
    factory.staff("admin", "adm_seg")
    login(client, "adm_seg")
    assert client.post(f"/api/events/{ev_id}/lease/release", json={}).status_code == 409
    assert client.post(f"/api/events/{ev_id}/lease/release", json={"confirm": "PASAR"}).status_code == 200


# ------------------------------------------------------------------ Pieza 4: subida tardía en la nube
def test_late_upload_accepted_within_the_window_and_rejected_after(client, factory, db):
    ev_id, (a, b) = _shared(client, db, factory, ("Puerta A", "Puerta B"))
    (stranger,) = _nodes(db, factory, "Puerta Z")
    _changes(client, ev_id, b, pending=1)
    assert client.post(f"/api/node/events/{ev_id}/release-all", json={"pending": 0, "confirm": "PASAR"}, headers=_hdr(a)).status_code == 200
    assert client.get("/api/node/ping", headers=_hdr(b)).json()["released_events"] == [ev_id]
    assert client.get("/api/node/ping", headers=_hdr(stranger)).json()["released_events"] == []
    rec = {"records": [{"client_id": "sB-1-l1", "cedula": "1001", "method": "cedula"}]}
    r = client.post(f"/api/node/events/{ev_id}/access-logs", json=rec, headers=_hdr(b))
    assert r.status_code == 200 and r.json()["results"][0]["result"] == "created"
    assert client.post(f"/api/node/events/{ev_id}/access-logs", json=rec, headers=_hdr(b)).json()["results"][0]["result"] != "created"          # repetir no duplica
    assert client.post(f"/api/node/events/{ev_id}/uploaded", headers=_hdr(b)).json()["released"] is True
    ch = _changes(client, ev_id, b)
    assert ch.status_code == 409 and ch.headers.get("X-Node-Code") == "released"
    assert client.post(f"/api/node/events/{ev_id}/release", json={"pending": 0}, headers=_hdr(b)).headers.get("X-Node-Code") == "released"
    z = client.post(f"/api/node/events/{ev_id}/access-logs", json={"records": [{"client_id": "z1", "cedula": "1001"}]}, headers=_hdr(stranger))
    assert z.status_code == 409 and "no está asignado" in z.json()["detail"] and not z.headers.get("X-Node-Code")
    db.expire_all()
    assert db.query(AccessLog).filter_by(event_id=ev_id, client_id="sB-1-l1").count() == 1
    e = db.get(Event, ev_id)
    data = json.loads(e.local_left_out_json)
    for n in data["nodes"]:
        n["left_at"] = (utcnow() - timedelta(days=8)).isoformat()
    e.local_left_out_json = json.dumps(data)
    db.commit()
    late = client.post(f"/api/node/events/{ev_id}/access-logs", json={"records": [{"client_id": "sB-1-l2", "cedula": "1001"}]}, headers=_hdr(b))
    assert late.status_code == 409 and late.headers.get("X-Node-Code") == "released_expired"


# ------------------------------------------------------------------ Pieza 4: el servidor que quedó fuera (lado local)
@pytest.fixture()
def released_env(monkeypatch):
    monkeypatch.setenv("LOCAL_SERVER", "1")
    monkeypatch.setenv("PRODUCTION_URL", "https://nube.example")
    monkeypatch.setenv("NODE_TOKEN", "gwn_test")
    monkeypatch.setattr("app.peer_changes.node_tag", lambda: "smio")
    state = {"offline": False, "calls": [], "purged": []}

    def fake(method, path, body=None):
        state["calls"].append((method, path))
        if path == "/api/node/ping":
            return {"compatible": True, "shared_events": [], "released_events": []}
        if "/changes?" in path:
            raise node_sync.SyncError("Este evento ya pasó a internet desde otro servidor", code="released")
        if state["offline"] and (path.endswith("/access-logs") or path.endswith("/outbox")):
            raise node_sync.no_connection()
        if path.endswith("/access-logs"):
            return {"results": [{"client_id": r["client_id"], "result": "created"} for r in body["records"]]}
        if path.endswith("/outbox"):
            return {"results": [{"op_id": o["op_id"], "result": "ok"} for o in body["ops"]]}
        return {"ok": True, "saved": {}}
    monkeypatch.setattr(node_sync, "_call", fake)
    monkeypatch.setattr(node_sync, "push_backup", lambda db, ev: {"copy": False, "files": 0})
    monkeypatch.setattr(node_sync, "purge_returned", lambda db, ev: state["purged"].append(ev.id) or {"deleted": 0})
    return state


def _local_event_with_pending(db, factory):
    ev = factory.event("en_proceso", cloud_event_id=77, local_shared=True, sync_status_seen="en_proceso")
    factory.person(ev, "1001")
    db.add(AccessLog(tenant_id=ev.tenant_id, user_id="1001", record_type="Existente", event_id=ev.id, timestamp=utcnow()))
    db.commit()
    return ev


def test_left_out_server_blocks_and_never_purges_with_pending(db, factory, released_env):
    ev = _local_event_with_pending(db, factory)
    node_sync.mark_released(db, ev)                          # se enteró (ping o 409 «released») y justo se cayó el internet
    released_env["offline"] = True
    out = node_sync.upload_event(db, ev, force=True)
    assert out["released"] is True and out["ok"] is False
    db.expire_all()
    e = db.get(Event, ev.id)
    assert e.sync_released_at is not None and e.cloud_event_id == 77 and released_env["purged"] == []
    assert node_sync.pending_counts(db, e)["total"] == 1 and "Quedan 1 cambios" in e.sync_error
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as err:
        event_lease.assert_editable(e)                       # no se registra ni edita más en este servidor
    assert err.value.status_code == 423 and "ya está en internet" in err.value.detail
    assert e.id not in [x.id for x in node_sync.shared_events_now(db)]
    rel = node_sync.release_event(db, e)                     # «Salir solo este servidor» tampoco suelta nada mientras quede algo
    assert rel["ok"] is False and released_env["purged"] == []
    # vuelve el internet: sube como subida tardía y SOLO entonces suelta la copia y purga
    released_env["offline"] = False
    res = node_sync.upload_event(db, db.get(Event, ev.id), force=True)
    assert res["finished"] is True and res["pending"] == 0
    db.expire_all()
    assert db.get(Event, ev.id).cloud_event_id is None and released_env["purged"] == [ev.id]


def test_shared_cycle_learns_it_was_released_and_cleans_up_when_nothing_is_pending(db, factory, released_env):
    ev = factory.event("en_proceso", cloud_event_id=77, local_shared=True, sync_status_seen="en_proceso")
    out = node_sync.sync_shared(db, ev)                      # sube lo suyo (nada) y la consulta de cambios responde 409 «released»
    assert out["released"] is True and out["ok"] is True
    db.expire_all()
    e = db.get(Event, ev.id)
    assert e.sync_released_at is not None and e.cloud_event_id is None and released_env["purged"] == [ev.id]


def test_expired_window_keeps_everything_on_the_laptop(db, factory, released_env):
    ev = _local_event_with_pending(db, factory)
    ev.sync_released_at = utcnow() - timedelta(days=8)
    db.commit()
    released_env["calls"].clear()
    out = node_sync.upload_event(db, ev, force=True)
    assert out["ok"] is False and out.get("expired") is True and released_env["purged"] == []
    assert not [c for c in released_env["calls"] if c[1].endswith("/access-logs")]          # ya no insiste
    db.expire_all()
    e = db.get(Event, ev.id)
    assert e.cloud_event_id == 77 and "Venció el plazo" in e.sync_error and "No se borró nada" in e.sync_error


def test_ping_marks_released_events(db, factory):
    ev = factory.event("en_proceso", cloud_event_id=91)
    node_sync._refresh_released(db, {"released_events": [91]})
    db.expire_all()
    assert db.get(Event, ev.id).sync_released_at is not None
