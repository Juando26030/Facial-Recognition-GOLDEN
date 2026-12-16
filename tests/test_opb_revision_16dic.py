"""Opción B (0188): correcciones de la revisión del 16-dic-2026. DATOS SINTÉTICOS.

  C1  la foto vieja sin espacio solo la retiene otra fila CON rostro propio (vector o constancia); la hora de captura sola no da respaldo; la purga la limpia.
  C2  cambio de cédula: la foto vieja solo se copia si la fila podía usarla (calculado antes de renombrar) y arranca su reloj de retención.
  I1  una fecha de menor en cualquier espacio bloquea y borra lo biométrico de TODAS las filas de la cédula; la fusión no deja rostro a un menor.
  IB  al mover un evento las fotos que sobran se borran DESPUÉS del commit (nada si se deshace).
  IC  no se mueve con una carga de base en curso.
  I5  textos y orden de la confirmación en Editar evento.
  Reparto automático de las fotos viejas antes de la purga diaria (ops_runner.purge → app/photo_split.split).
"""
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app import consent, enroll, person_space, privacy
from app import models as m
from app.models import EventAttendee, User
from app.storage import LocalStorage, get_storage, legacy_photo_key, list_shallow, photo_key
from app.timeutil import utcnow
from tests.conftest import accept, login

ROOT = Path(__file__).resolve().parent.parent


def _row(db, ev, uid="1001", face=False, captured=False, birth=None):
    sk = person_space.space_of(ev)
    u = db.query(User).filter_by(id=uid, tenant_id=ev.tenant_id, space_key=sk).first()
    if u is None:
        u = User(id=uid, tenant_id=ev.tenant_id, space_key=sk, first_name="Ana", last_name="Mora", is_biometric_enabled=True)
        db.add(u)
        db.flush()
    if face:
        u.face_encoding = json.dumps([0.1] * 128)
        u.biometric_consent_at, u.biometric_consent_source = utcnow(), "kiosko"
    if captured:
        u.face_captured_at = utcnow() - timedelta(days=1)
    if birth is not None:
        u.birth_date = birth
    if not db.query(EventAttendee).filter_by(event_id=ev.id, user_id=uid).first():
        db.add(EventAttendee(event_id=ev.id, user_id=uid, tenant_id=ev.tenant_id))
    db.commit()
    return u


def _super(db, tenant="acme"):
    if not db.get(m.Tenant, tenant):
        db.add(m.Tenant(id=tenant, client_code=f"C{tenant}", name=tenant.upper()))
        db.flush()
    s = m.SuperEvent(tenant_id=tenant, name="Super")
    db.add(s)
    db.commit()
    return s.id


def _root(client, factory):
    factory.staff("super_admin", "root")
    login(client, "root")


# ------------------------------------------------------------------ C1
def test_legacy_photo_is_kept_only_for_another_row_with_its_own_face(factory, db):
    a, b = factory.event("finalizado"), factory.event("finalizado")
    _row(db, a, face=True)
    _row(db, b)                                                                  # copia SIN rostro en otro espacio
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    assert enroll.legacy_deletable(db, a.tenant_id, "1001", person_space.space_of(a))          # la copia sin rostro de b no la retiene
    assert not enroll.legacy_deletable(db, a.tenant_id, "1001", person_space.space_of(b))      # a SÍ tiene rostro propio
    privacy.purge_person(db, a, "1001")                                         # borrar el rostro de a: ya nadie con rostro propio la necesita
    assert not st.exists(legacy_photo_key(a.tenant_id, "1001"))
    db.expire_all()
    ua = person_space.get(db, a, "1001")
    assert ua.face_encoding is None and ua.face_captured_at is None              # _erase limpia también la hora de captura


def test_capture_time_alone_never_gives_access_to_the_old_photo(factory, db):
    a, b = factory.event("finalizado"), factory.event("finalizado")
    _row(db, a, captured=True)                                                   # solo hora de captura
    _row(db, b, captured=True)
    get_storage().put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    assert not enroll.legacy_allowed(db, a.tenant_id, "1001", person_space.space_of(a))
    assert enroll.resolve_photo(a.tenant_id, "1001", person_space.space_of(a), db=db) is None
    c = factory.event("finalizado")
    _row(db, c, "2002")                                                          # única fila de su cédula: la persona de siempre
    get_storage().put(legacy_photo_key(c.tenant_id, "2002"), b"OLD2")
    assert enroll.resolve_photo(c.tenant_id, "2002", person_space.space_of(c), db=db) == legacy_photo_key(c.tenant_id, "2002")


def test_deleting_an_event_removes_the_old_photo_when_the_remaining_copy_has_no_face(client, db, factory):
    _root(client, factory)
    a, b = factory.event("finalizado"), factory.event("finalizado")
    _row(db, a, face=True)
    _row(db, b)
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    st.put(photo_key(a.tenant_id, "1001", person_space.space_of(a)), b"A")
    a.archived_at = utcnow()
    db.commit()
    assert client.delete(f"/api/events/{a.id}").status_code == 200
    assert not st.exists(photo_key(a.tenant_id, "1001", f"e{a.id}")) and not st.exists(legacy_photo_key(a.tenant_id, "1001"))


def test_split_targets_only_rows_with_their_own_face_or_the_only_row(factory, db):
    from app.photo_split import split
    a, b = factory.event("finalizado"), factory.event("finalizado")
    _row(db, a)                                                                  # dos filas sin rostro propio: nadie puede usar la vieja
    _row(db, b)
    c = factory.event("finalizado")
    _row(db, c, "2002", captured=True)                                           # una sola fila (foto cargada esperando la aceptación)
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    st.put(legacy_photo_key(a.tenant_id, "2002"), b"OLD2")
    r = split(db)
    assert r["errors"] == 0 and r["orphans_deleted"] == 1 and r["copied"] == 1
    assert not st.exists(legacy_photo_key(a.tenant_id, "1001"))
    assert not any(st.exists(photo_key(a.tenant_id, "1001", person_space.space_of(e))) for e in (a, b))
    assert st.get(photo_key(c.tenant_id, "2002", person_space.space_of(c))) == b"OLD2" and not st.exists(legacy_photo_key(c.tenant_id, "2002"))


def test_the_ops_purge_runs_the_photo_split_first(factory, db, monkeypatch):
    from app import ops_runner, photo_split
    order = []
    monkeypatch.setattr(photo_split, "split", lambda db_, dry_run=False: order.append("split") or {"errors": 0, "copied": 0})
    real = privacy.purge_expired
    monkeypatch.setattr(privacy, "purge_expired", lambda db_: order.append("purge") or real(db_))
    out = ops_runner.purge()
    assert order == ["split", "purge"] and '"photo_split"' in out
    monkeypatch.setattr(photo_split, "split", lambda db_, dry_run=False: {"errors": 1})
    with pytest.raises(RuntimeError, match="reparto de fotos"):
        ops_runner.purge()


def test_list_shallow_does_not_go_into_space_folders(tmp_path):
    st = LocalStorage(str(tmp_path))
    st.put("acme/known_people/1001.jpg", b"1")
    st.put("acme/known_people/e5/1001.jpg", b"2")
    assert st.list_files("acme/known_people") == ["acme/known_people/1001.jpg"]

    class OnlyList:
        def list(self, prefix):
            return st.list(prefix)
    assert list_shallow(OnlyList(), "acme/known_people") == ["acme/known_people/1001.jpg"]


# ------------------------------------------------------------------ C2
def test_cedula_change_copies_the_old_photo_only_if_the_row_could_use_it(client, db, factory):
    factory.staff("admin", "adm")
    login(client, "adm")
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    _row(db, a)                                                                  # sin rostro y con otra fila: no puede usar la vieja
    _row(db, b, face=True)
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    r = client.put(f"/api/users/1001/cedula?event_id={a.id}", json={"new_id": "1009"})
    assert r.status_code == 200, r.text
    assert not st.exists(photo_key(a.tenant_id, "1009", person_space.space_of(a)))
    assert st.exists(legacy_photo_key(a.tenant_id, "1001"))                      # b (con rostro) la sigue necesitando
    c = factory.event("en_proceso")
    _row(db, c, "3003")                                                          # única fila de su cédula: sí puede
    st.put(legacy_photo_key(c.tenant_id, "3003"), b"OLD3")
    r = client.put(f"/api/users/3003/cedula?event_id={c.id}", json={"new_id": "3004"})
    assert r.status_code == 200, r.text
    assert st.get(photo_key(c.tenant_id, "3004", person_space.space_of(c))) == b"OLD3"
    db.expire_all()
    assert person_space.get(db, c, "3004").face_captured_at is not None          # la copia corre el reloj de retención
    assert not st.exists(legacy_photo_key(c.tenant_id, "3003"))                  # la vieja ya no la necesita nadie


# ------------------------------------------------------------------ I1
def test_a_minor_birth_date_in_one_space_blocks_and_erases_every_row(factory, db):
    from datetime import date
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    _row(db, a, face=True)
    _row(db, b, face=True, birth=date.today().replace(year=date.today().year - 10))
    st = get_storage()
    for ev in (a, b):
        st.put(photo_key(ev.tenant_id, "1001", person_space.space_of(ev)), b"X")
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    assert consent.biometric_blocked(db, a.tenant_id, "1001", a)                  # la fecha está en b, pero bloquea también en a
    n = privacy.erase_minor(db, a.tenant_id, "1001")
    db.commit()
    assert n == 2
    db.expire_all()
    for ev in (a, b):
        u = person_space.get(db, ev, "1001")
        assert u.face_encoding is None and u.biometric_consent_at is None and u.face_captured_at is None and u.is_biometric_enabled is False
        assert not st.exists(photo_key(ev.tenant_id, "1001", person_space.space_of(ev)))
    assert not st.exists(legacy_photo_key(a.tenant_id, "1001"))
    assert consent.latest(db, a.tenant_id, "1001", a.id) is None                 # no se registra revocación


def test_merging_into_a_super_event_leaves_no_face_on_a_minor(factory, db):
    from datetime import date
    sid = _super(db)
    s1 = factory.event("creado", super_event_id=sid)
    _row(db, s1, birth=date.today().replace(year=date.today().year - 12))       # en el super evento consta como menor
    ev = factory.event("finalizado")
    _row(db, ev, face=True)
    accept(db, ev, "1001")
    person_space.move_event(db, ev, None, sid)
    db.commit()
    db.expire_all()
    u = person_space.get(db, s1, "1001")
    assert u.face_encoding is None and u.biometric_consent_at is None


# ------------------------------------------------------------------ IB / IC / vista previa
def test_move_deletes_leftover_photos_only_after_commit(factory, db):
    sid = _super(db)
    factory.event("creado", super_event_id=sid)
    ev = factory.event("finalizado")
    _row(db, ev)
    st = get_storage()
    key = photo_key(ev.tenant_id, "1001", f"e{ev.id}")
    st.put(key, b"A")
    person_space.move_event(db, db.get(m.Event, ev.id), None, sid)
    assert st.exists(key)                                                        # aún sin commit: nada borrado
    db.rollback()
    assert st.exists(key)                                                        # se deshizo: tampoco
    person_space.move_event(db, db.get(m.Event, ev.id), None, sid)
    db.commit()
    assert not st.exists(key)


def test_moving_is_blocked_while_a_bulk_load_is_running(client, db, factory):
    _root(client, factory)
    sid = _super(db)
    ev = factory.event("finalizado")
    _row(db, ev)
    db.add(m.BulkJob(id="j1", event_id=ev.id, status="running", updated_at=utcnow(), created_at=utcnow()))
    db.commit()
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 409 and "carga de base" in r.json()["detail"]
    with pytest.raises(ValueError, match="carga de base"):
        person_space.move_event(db, db.get(m.Event, ev.id), None, sid)
    db.rollback()
    job = db.get(m.BulkJob, "j1")
    job.updated_at = utcnow() - timedelta(hours=1)                               # sin latido: se da por interrumpida y ya no bloquea
    db.commit()
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 200, r.text


def test_preview_does_not_count_faces_the_target_already_has(factory, db):
    sid = _super(db)
    s1 = factory.event("creado", super_event_id=sid)
    _row(db, s1, face=True)                                                      # el destino ya tiene su rostro
    ev = factory.event("finalizado")
    _row(db, ev, face=True)
    _row(db, ev, "2002", face=True)
    accept(db, ev, "1001")
    accept(db, ev, "2002")
    pv = person_space.preview_move(db, ev, sid)
    assert pv["with_face"] == 1


# ------------------------------------------------------------------ I5 (texto de la pantalla, sin base)
def test_edit_event_confirms_the_people_move_before_saving_anything():
    html = (ROOT / "templates/_event_edit_modal.html").read_text(encoding="utf-8")
    submit = html.split("form.addEventListener('submit'")[1]
    i_move = submit.index("confirmPeopleMove(eventId")
    for later in ("contactsCtrl.save()", "saveLink()", "invCtrl.save()", "fetch(`/api/events/${eventId}`"):
        assert i_move < submit.index(later), later
    fn = html.split("async function confirmPeopleMove")[1].split("form.addEventListener")[0]
    assert "String(t == null ? '' : t)" not in fn                                # sin respaldo que deje pasar HTML
    assert "tendrán que volver a aceptar la autorización y tomarse la foto en este evento" in fn
    visible = re.sub(r"\{#.*?#\}", "", html, flags=re.S)
    assert "superevento" not in visible.lower().replace("super evento", "")


# ------------------------------------------------------------------ pendientes cerrados (16-dic): borrar persona y cambio de cédula después del commit, SAVEPOINT, barrido
def test_removing_a_person_deletes_her_photos_only_after_commit(client, db, factory, monkeypatch):
    factory.staff("admin", "adm2")
    login(client, "adm2")
    ev = factory.event("en_proceso")
    _row(db, ev)
    st = get_storage()
    key = photo_key(ev.tenant_id, "1001", person_space.space_of(ev))
    st.put(key, b"A")
    seen = []
    real = person_space.after_commit_photo_deletes
    monkeypatch.setattr(person_space, "after_commit_photo_deletes", lambda db_, t, items=(), prefixes=(): seen.append(st.exists(key)) or real(db_, t, items, prefixes))
    r = client.delete(f"/api/users/1001?event_id={ev.id}")
    assert r.status_code == 200 and r.json()["fully_deleted"], r.text
    assert seen == [True] and not st.exists(key)                                 # se agendó con la foto aún ahí y se borró al confirmar


def test_cedula_change_moves_photos_by_copy_and_deletes_the_old_ones_after_commit(client, db, factory):
    factory.staff("admin", "adm3")
    login(client, "adm3")
    ev = factory.event("en_proceso")
    _row(db, ev)
    st, sk = get_storage(), person_space.space_of(ev)
    st.put(photo_key(ev.tenant_id, "1001", sk), b"A")
    st.put(enroll.selfie_photo_key(ev.tenant_id, "1001", sk), b"S")
    r = client.put(f"/api/users/1001/cedula?event_id={ev.id}", json={"new_id": "1002"})
    assert r.status_code == 200, r.text
    assert st.get(photo_key(ev.tenant_id, "1002", sk)) == b"A" and st.get(enroll.selfie_photo_key(ev.tenant_id, "1002", sk)) == b"S"
    assert not st.exists(photo_key(ev.tenant_id, "1001", sk)) and not st.exists(enroll.selfie_photo_key(ev.tenant_id, "1001", sk))


def test_a_rolled_back_savepoint_discards_the_deletes_scheduled_inside_it(factory, db):
    ev = factory.event("finalizado")
    st, sk = get_storage(), person_space.space_of(ev)
    keep, gone = photo_key(ev.tenant_id, "1001", sk), photo_key(ev.tenant_id, "2002", sk)
    st.put(keep, b"K")
    st.put(gone, b"G")
    person_space.after_commit_photo_deletes(db, ev.tenant_id, [("2002", sk, False)])          # en la transacción de afuera: se cumple
    try:
        with db.begin_nested():
            person_space.after_commit_photo_deletes(db, ev.tenant_id, [("1001", sk, False)])
            with db.begin_nested():                                              # un SAVEPOINT liberado dentro del que se deshace: también se descarta
                person_space.after_commit_photo_deletes(db, ev.tenant_id, [("1001", sk, False)])
            raise RuntimeError("se deshace el SAVEPOINT")
    except RuntimeError:
        pass
    db.commit()
    assert st.exists(keep) and not st.exists(gone)


def test_the_daily_split_sweeps_photos_of_rows_that_no_longer_exist(factory, db, monkeypatch):
    from app.photo_split import split
    ev = factory.event("finalizado")
    _row(db, ev)                                                                 # 1001 existe en el espacio; 9999 no
    st, sk = get_storage(), person_space.space_of(ev)
    st.put(photo_key(ev.tenant_id, "1001", sk), b"A")
    st.put(photo_key(ev.tenant_id, "9999", sk), b"Z")
    st.put(enroll.pending_photo_key(ev.tenant_id, "9999", sk), b"P")
    assert split(db)["swept"] == 0                                               # recién subidas (< 2 h): pueden estar en camino
    monkeypatch.setenv("PHOTO_SWEEP_MIN_AGE_MINUTES", "0")
    assert split(db, dry_run=True)["swept"] == 1 and st.exists(photo_key(ev.tenant_id, "9999", sk))
    db.add(m.BulkJob(id="j2", event_id=ev.id, status="running", updated_at=utcnow(), created_at=utcnow()))
    db.commit()
    assert split(db)["swept"] == 0                                               # con una carga en curso en el espacio no se barre
    db.get(m.BulkJob, "j2").status = "done"
    db.commit()
    r = split(db)
    assert r["swept"] == 1 and r["errors"] == 0
    assert st.exists(photo_key(ev.tenant_id, "1001", sk))
    assert not st.exists(photo_key(ev.tenant_id, "9999", sk)) and not st.exists(enroll.pending_photo_key(ev.tenant_id, "9999", sk))
    assert split(db)["swept"] == 0                                               # idempotente
