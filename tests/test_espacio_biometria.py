"""0188 (opción B): lo biométrico vive POR ESPACIO de personas (evento suelto 'e<id>' o super evento 's<id>').

  * La misma cédula en dos eventos sueltos = dos filas: el vector y la foto de uno no sirven en el otro; solo se reconoce donde aceptó.
  * La supresión «all» y la revocación (derecho del titular) borran en TODOS los espacios del cliente, también la foto vieja sin espacio.
  * La purga de 7 días va por fila (cliente, espacio, cédula).
  * scripts/split_person_photos.py separa las fotos viejas en la carpeta de cada espacio, sin pisar nada, y borra las viejas al quedar completa la cédula.
"""
import json
from datetime import timedelta

import numpy as np

from app import consent, enroll, faces, jobs, person_space, privacy
from app.models import EventAttendee, SuperEvent, User
from app.storage import get_storage, legacy_photo_key, photo_key
from app.timeutil import utcnow
from tests.conftest import accept


def _vec(seed: int) -> list:
    return np.random.default_rng(seed).normal(0, 0.1, 128).round(6).tolist()


def _row(db, ev, uid="1001", face=True, captured_days_ago=1, photo=True):
    sk = person_space.space_of(ev)
    u = db.query(User).filter_by(id=uid, tenant_id=ev.tenant_id, space_key=sk).first()
    if u is None:
        u = User(id=uid, tenant_id=ev.tenant_id, space_key=sk, first_name="Ana", last_name="Mora")
        db.add(u)
        db.flush()
    if face:
        u.face_encoding = json.dumps(_vec(1))
        u.biometric_consent_at, u.biometric_consent_source = utcnow(), "kiosko"
        u.face_captured_at = utcnow() - timedelta(days=captured_days_ago)
    if not db.query(EventAttendee).filter_by(event_id=ev.id, user_id=uid).first():
        db.add(EventAttendee(event_id=ev.id, user_id=uid, tenant_id=ev.tenant_id))
    if photo:
        get_storage().put(photo_key(ev.tenant_id, uid, sk), b"JPEG")
    db.commit()
    return u


def _face(db, ev, uid="1001"):
    db.expire_all()
    u = db.query(User).filter_by(id=uid, tenant_id=ev.tenant_id, space_key=person_space.space_of(ev)).one()
    return bool(u.face_encoding), get_storage().exists(photo_key(ev.tenant_id, uid, u.space_key))


def _super(factory, db):
    factory.tenant("acme")
    sup = SuperEvent(tenant_id="acme", name="Super")
    db.add(sup)
    db.commit()
    return sup


# ------------------------------------------------------------------ reconocimiento y aceptación por espacio
def test_same_id_in_two_loose_events_with_acceptance_in_one_only_gets_a_vector_and_is_recognized_there(factory, db, monkeypatch):
    from app import crypto
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    for ev in (a, b):                                                   # la misma cédula, una foto (sin vector) en cada evento
        _row(db, ev, face=False)
    accept(db, a, "1001")                                               # aceptó SOLO en el evento a
    monkeypatch.setattr(crypto, "read_array", lambda key: np.zeros((8, 8, 3), dtype=np.uint8))
    monkeypatch.setattr(faces, "extract", lambda arr, **kw: [_vec(7)])
    for ev in (a, b):
        enroll.run_enroll({"tenant_id": ev.tenant_id, "uref": jobs.person_ref("1001"), "event_id": ev.id})
    assert _face(db, a) == (True, True)
    assert _face(db, b) == (False, False)                               # sin aceptación en b: ni vector ni foto en ESE espacio
    db.refresh(a)
    db.refresh(b)
    faces.clear_cache()
    assert faces.event_index(db, a).ids == ["1001"] and faces.event_index(db, b).ids == []


def test_a_vector_in_another_space_is_never_used_even_if_accepted_here(factory, db):
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    _row(db, a)                                                          # rostro solo en a
    _row(db, b, face=False, photo=False)
    accept(db, b, "1001")
    faces.clear_cache()
    db.refresh(b)
    assert faces.event_index(db, b).ids == []


def test_acceptance_is_per_space_but_a_minor_is_blocked_everywhere(factory, db):
    from datetime import date
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    _row(db, a, face=False, photo=False)
    _row(db, b, face=False, photo=False)
    accept(db, a, "1001")
    assert consent.has_any_acceptance(db, a.tenant_id, "1001", a) is True
    assert consent.has_any_acceptance(db, b.tenant_id, "1001", person_space.space_of(b)) is False
    db.query(User).filter_by(id="1001", space_key=person_space.space_of(b)).update({"birth_date": date(date.today().year - 10, 1, 1)})
    db.commit()
    assert consent.biometric_blocked(db, b.tenant_id, "1001", b) is True and consent.biometric_blocked(db, a.tenant_id, "1001", a) is True      # I1 (16-dic): un menor lo es en todos los espacios


def test_acceptance_in_another_event_of_the_same_super_event_counts(factory, db):
    sup = _super(factory, db)
    a = factory.event("en_proceso", facial_enabled=True, super_event_id=sup.id)
    b = factory.event("en_proceso", facial_enabled=True, super_event_id=sup.id)
    _row(db, a, face=False, photo=False)
    accept(db, b, "1001")
    assert consent.has_any_acceptance(db, a.tenant_id, "1001", a) is True


def test_purge_person_touches_only_the_space_of_the_event(factory, db):
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    _row(db, a)
    _row(db, b)
    get_storage().put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    assert privacy.purge_person(db, a, "1001") is True
    assert _face(db, a) == (False, False) and _face(db, b) == (True, True)
    assert get_storage().exists(legacy_photo_key(a.tenant_id, "1001"))          # la vieja sin espacio puede servirle a b: no se borra


# ------------------------------------------------------------------ derecho del titular: todos los espacios
def test_full_suppression_erases_every_space_and_the_old_photo(factory, db):
    sup = _super(factory, db)
    loose = factory.event("en_proceso", facial_enabled=True)
    s1 = factory.event("en_proceso", facial_enabled=True, super_event_id=sup.id)
    s2 = factory.event("finalizado", facial_enabled=True, super_event_id=sup.id)
    _row(db, loose)
    _row(db, s1)
    _row(db, s2)                                                                  # mismo espacio que s1: una sola fila
    get_storage().put(legacy_photo_key(loose.tenant_id, "1001"), b"OLD")
    assert db.query(User).filter_by(id="1001").count() == 2
    r = privacy.erase_person(db, loose, "1001", "all")
    assert r["found"] and r["spaces"] == 2 and r["had_biometrics"] is True
    db.expire_all()
    assert db.query(User).filter_by(id="1001").count() == 0 and db.query(EventAttendee).filter_by(user_id="1001").count() == 0
    for ev in (loose, s1):
        assert not get_storage().exists(photo_key(ev.tenant_id, "1001", person_space.space_of(ev)))
    assert not get_storage().exists(legacy_photo_key(loose.tenant_id, "1001"))


def test_revocation_erases_the_face_in_every_space_and_keeps_the_people(factory, db):
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    _row(db, a)
    _row(db, b)
    r = privacy.erase_person(db, a, "1001", "biometric")
    assert r["spaces"] == 2
    assert _face(db, a) == (False, False) and _face(db, b) == (False, False)
    assert all(u.is_biometric_enabled is False and u.first_name == "Ana" for u in db.query(User).filter_by(id="1001"))


# ------------------------------------------------------------------ retención de 7 días por espacio
def test_seven_day_purge_goes_row_by_row(factory, db):
    old = factory.event("finalizado", facial_enabled=True)
    old.finalized_at = utcnow() - timedelta(days=8)
    recent = factory.event("finalizado", facial_enabled=True)
    recent.finalized_at = utcnow() - timedelta(days=2)
    db.commit()
    _row(db, old)
    _row(db, recent)
    get_storage().put(legacy_photo_key(old.tenant_id, "1001"), b"OLD")
    r = privacy.purge_expired(db)
    assert (r["people"], r["errors"]) == (1, 0)
    assert _face(db, old) == (False, False) and _face(db, recent) == (True, True)
    assert get_storage().exists(legacy_photo_key(old.tenant_id, "1001"))         # la cédula sigue viva en otro espacio
    recent.finalized_at = utcnow() - timedelta(days=8)
    db.commit()
    assert privacy.purge_expired(db)["people"] == 1 and _face(db, recent) == (False, False)
    assert not get_storage().exists(legacy_photo_key(old.tenant_id, "1001"))     # C1 (16-dic): ninguna otra fila con rostro propio la necesita: se borra con la última


def test_a_manual_event_purge_respects_only_open_facial_events_of_the_same_space(factory, db):
    sup = _super(factory, db)
    ev = factory.event("finalizado", facial_enabled=True, super_event_id=sup.id)
    open_same = factory.event("en_proceso", facial_enabled=True, super_event_id=sup.id)
    _row(db, ev)
    _row(db, open_same)
    accept(db, open_same, "1001")
    r = privacy.purge_event(db, ev)
    assert r["kept_in_other_events"] == 1 and _face(db, ev) == (True, True)


# ------------------------------------------------------------------ separación de las fotos viejas
def test_split_photos_copies_the_old_photo_to_each_space_with_face_and_home_and_then_deletes_it(factory, db):
    from scripts.split_person_photos import split
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    c = factory.event("en_proceso", facial_enabled=True)
    _row(db, a, photo=False)                                      # con rostro: destino
    _row(db, b, face=False, photo=False)                          # sin nada biométrico, sin aceptación y evento más viejo que c: no es destino
    _row(db, c, face=False, photo=False)                          # evento más reciente sin rostro: tampoco (el hogar es a, que tiene la aceptación)
    accept(db, a, "1001")                                         # hogar = espacio con aceptación vigente
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    st.put(legacy_photo_key(a.tenant_id, "1001")[:-4] + ".selfie.jpg", b"SELFIE")
    st.put(legacy_photo_key(a.tenant_id, "9999"), b"ORPHAN")      # cédula sin ninguna fila: la vieja sobra
    assert split(db, dry_run=True)["copied"] == 2 and st.exists(legacy_photo_key(a.tenant_id, "1001"))      # en seco no cambia nada
    r = split(db)
    assert (r["copied"], r["legacy_deleted"], r["orphans_deleted"], r["errors"]) == (2, 1, 1, 0)
    sa = person_space.space_of(a)
    assert st.get(photo_key(a.tenant_id, "1001", sa)) == b"OLD" and st.get(enroll.selfie_photo_key(a.tenant_id, "1001", sa)) == b"SELFIE"
    for ev in (b, c):
        assert not st.exists(photo_key(ev.tenant_id, "1001", person_space.space_of(ev)))
    assert not st.exists(legacy_photo_key(a.tenant_id, "1001")) and not st.exists(legacy_photo_key(a.tenant_id, "9999"))
    assert split(db)["copied"] == 0                              # idempotente


def test_split_photos_never_overwrites_a_newer_photo_of_the_space(factory, db):
    from scripts.split_person_photos import split
    a = factory.event("en_proceso", facial_enabled=True)
    _row(db, a)                                                   # ya tiene SU foto en el espacio
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    split(db)
    assert st.get(photo_key(a.tenant_id, "1001", person_space.space_of(a))) == b"JPEG"
    assert not st.exists(legacy_photo_key(a.tenant_id, "1001"))


# ------------------------------------------------------------------ respaldo a la foto vieja (sin espacio): solo filas de antes de 0188
def test_the_old_photo_backs_up_only_rows_from_before_the_migration(factory, db):
    a = factory.event("en_proceso", facial_enabled=True)
    b = factory.event("en_proceso", facial_enabled=True)
    st = get_storage()
    st.put(legacy_photo_key(a.tenant_id, "1001"), b"OLD")
    _row(db, a, face=False, photo=False)                                          # única fila de la cédula: la persona de siempre
    assert enroll.resolve_photo(a.tenant_id, "1001", person_space.space_of(a), db=db) == legacy_photo_key(a.tenant_id, "1001")
    _row(db, b, face=False, photo=False)                                          # creada DESPUÉS en otro evento suelto, sin nada biométrico
    assert enroll.resolve_photo(b.tenant_id, "1001", person_space.space_of(b), db=db) is None          # no hereda la foto de otro evento
    assert enroll.resolve_photo(b.tenant_id, "2002", person_space.space_of(b), db=db) is None          # sin fila en el espacio: nada
    _row(db, a, face=True, photo=False)                                           # la fila de antes con su rostro: sigue usando la vieja
    assert enroll.resolve_photo(a.tenant_id, "1001", person_space.space_of(a), db=db) == legacy_photo_key(a.tenant_id, "1001")
    st.put(photo_key(b.tenant_id, "1001", person_space.space_of(b)), b"NEW")
    assert enroll.resolve_photo(b.tenant_id, "1001", person_space.space_of(b), db=db) == photo_key(b.tenant_id, "1001", person_space.space_of(b))
