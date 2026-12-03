"""docs/30 · fase 8 (3-dic-2026): revisión de costos de Neon y Cloud. Lo que se fija aquí: el ritmo y el reposo de las pantallas públicas (una pestaña de proyector olvidada no mantiene
despierta la base), la ruleta ya no consulta con la pestaña oculta, y la limpieza de avisos y trabajos viejos."""
import re
from datetime import timedelta
from pathlib import Path

from app import display_rest

ROOT = Path(__file__).resolve().parent.parent


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf8")


def test_display_cadence_never_rests_during_an_event_in_progress():
    c = display_rest.cadence
    assert c(live=True, event_status="creado", idle_seconds=99999) == {"poll": 2, "rest": False}
    assert c(live=False, event_status="en_proceso", idle_seconds=99999) == {"poll": 10, "rest": False}          # en pleno evento jamás entra en reposo
    assert c(live=False, event_status="creado", idle_seconds=60) == {"poll": 15, "rest": False}
    assert c(live=False, event_status="finalizado", idle_seconds=1800) == {"poll": 900, "rest": True}
    assert display_rest.REST >= 600                                                                              # el reposo debe dejar dormir a Neon (se apaga a los 5 min sin consultas)


def test_idle_clock_restarts_whenever_something_is_live():
    t = [1000.0]
    clock = display_rest.IdleClock(lambda: t[0])
    assert clock.seconds_idle(7, live=False) == 0
    t[0] += 2000
    assert clock.seconds_idle(7, live=False) == 2000 and clock.seconds_idle(8, live=False) == 0
    assert clock.seconds_idle(7, live=True) == 0
    t[0] += 50
    assert clock.seconds_idle(7, live=False) == 50


def test_public_screens_only_ask_while_visible_and_know_how_to_rest():
    for name, state in (("bingo-display.js", "/bingo/${token}/state"), ("bingo-card.js", "/bingo/c/${token}/state"), ("asamblea-display.js", "/asamblea/${token}/state"),
                        ("asamblea-voto.js", "/asamblea/v/${token}/state")):
        js = read("static", "js", name)
        assert "if (document.hidden) return;" in js and "setInterval(" not in js and state in js, name
        assert "?fresh=1" in js and "resting = !!d.rest" in js and "if (resting) tick(true)" in js, name                # en reposo: tocar la pantalla consulta al instante
    page = read("templates", "roulette_display.html")
    assert "setInterval(poll" not in page and "if (document.hidden) return;" in page and "eventStatus !== 'en_proceso'" in page and "900000" in page
    assert '"event_status": event.status' in read("app", "routers", "roulette.py")
    assert "!document.hidden) fetchQr()" in read("templates", "digital_badge.html")
    for router in ("bingo.py", "assembly.py"):
        src = read("app", "routers", router)
        assert "display_rest.cadence(" in src and "def _snapshot(db: Session, event_id: int, fresh: bool = False)" in src and "> 5.0" in src, router
    # las páginas de la polla no sondean nunca
    assert not re.search(r"setInterval\(|setTimeout\(", read("static", "js", "polla-publica.js") + read("static", "js", "polla-participante.js"))


def test_bingo_screen_rests_only_outside_the_event_and_a_touch_reads_fresh(client, factory, db):
    from app.routers import bingo
    from tests.conftest import login
    bingo._SNAP.clear()
    bingo._TOKENS.clear()
    bingo._IDLE.clear()
    bingo._FRESH.clear()
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("creado", coordinator=coord)
    login(client, "coord")
    token = client.post(f"/api/events/{ev.id}/bingo/display-link").json()["url"].rsplit("/bingo/", 1)[1]
    first = client.get(f"/bingo/{token}/state").json()
    assert first["poll"] == 15 and first["rest"] is False
    bingo._IDLE._last[ev.id] -= 3600                                                   # una hora sin nada en vivo y el evento no está en proceso
    bingo._SNAP.clear()
    rest = client.get(f"/bingo/{token}/state").json()
    assert rest["rest"] is True and rest["poll"] == 900
    cached_until = bingo._SNAP[ev.id][0]
    client.get(f"/bingo/{token}/state")
    assert bingo._SNAP[ev.id][0] == cached_until                                       # en reposo ni siquiera relee la base: sirve la copia
    client.get(f"/bingo/{token}/state?fresh=1")
    assert bingo._SNAP[ev.id][0] != cached_until                                       # tocar la pantalla sí lee la base…
    again = bingo._SNAP[ev.id][0]
    client.get(f"/bingo/{token}/state?fresh=1")
    assert bingo._SNAP[ev.id][0] == again                                              # …pero como mucho una vez cada 5 s por evento
    ev.status = "en_proceso"
    db.commit()
    bingo._SNAP.clear()
    live = client.get(f"/bingo/{token}/state").json()
    assert live["rest"] is False and live["poll"] == 10
    bingo._IDLE.clear()


def test_old_read_notifications_and_finished_notice_jobs_are_pruned(db, factory):
    from app import notifications
    from app.models import Job, Notification
    from app.timeutil import utcnow
    s = factory.staff("coordinador", "coord")
    old, now = utcnow() - timedelta(days=200), utcnow()
    db.add_all([Notification(staff_user_id=s.id, kind="event_x", title="vieja leída", created_at=old, read_at=old),
                Notification(staff_user_id=s.id, kind="event_x", title="vieja sin leer", created_at=old),
                Notification(staff_user_id=s.id, kind="event_x", title="nueva leída", created_at=now, read_at=now),
                Job(kind="notification_push", payload_json="{}", status="done", run_at=old, created_at=old, finished_at=old),
                Job(kind="notification_push", payload_json="{}", status="queued", run_at=old, created_at=old),
                Job(kind="consent_receipt", payload_json="{}", status="done", run_at=old, created_at=old, finished_at=old, dedupe_key="receipt:x")])
    db.commit()
    assert notifications.purge_old(db) == {"notifications": 1, "jobs": 1}
    assert sorted(n.title for n in db.query(Notification).all()) == ["nueva leída", "vieja sin leer"]
    assert sorted((j.kind, j.status) for j in db.query(Job).all()) == [("consent_receipt", "done"), ("notification_push", "queued")]          # lo que usa su llave para no repetirse se conserva
