"""Ruleta, pedidos de Juan David del 17-dic-2026:
1) con varios ganadores la ruleta ya no se corre hacia abajo (la lista de ganadores tiene su propio desplazamiento);
2) se maneja con el teclado (Espacio/Enter girar o detener, F pantalla completa, «?» ayuda; «A» autoriza en la pantalla del operador) y el puntero se oculta;
3) el operador ve en vivo en qué ejecución va el sorteo («Ejecución 5 de 20», sacados, faltan, estado).
Las reglas del progreso son puras (app/roulette_progress.py); el resto se prueba leyendo el código, con Node y, con base, contra la API."""
import json
import pathlib
import re
import shutil
import subprocess
from datetime import datetime, timedelta

import pytest

from app import roulette_progress as rp

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 17, 15, 0, 0)


def _t(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _latest(total=20, secs=60, id_=9):
    return {"id": id_, "total": total, "created_at": (NOW - timedelta(seconds=secs)).isoformat()}


def _live(shown, secs=3, id_=9, total=20, **kw):
    return {"draw_id": id_, "shown": shown, "total": total, "at": (NOW - timedelta(seconds=secs)).isoformat(), **kw}


# ------------------------------------------------------------------ progreso (puro)
def test_nothing_running_waits_for_authorization():
    p = rp.progress(None, 0, None, None, NOW)
    assert p["state"] == "esperando_autorizacion" and p["title"] == "Esperando autorización" and p["total"] == 0


def test_spinning_says_which_execution_how_many_were_drawn_and_how_many_are_left():
    p = rp.progress(None, 0, _latest(), _live(4), NOW)
    assert p["state"] == "girando" and p["title"] == "Ejecución 5 de 20"
    assert (p["step"], p["shown"], p["remaining"], p["total"]) == (5, 4, 16, 20)
    assert "Ganadores ya sacados: 4 · faltan 16" in p["detail"]


def test_a_fresh_draw_without_reports_counts_as_spinning_and_an_old_one_as_finished():
    p = rp.progress(None, 0, _latest(secs=10), None, NOW)
    assert p["state"] == "girando" and p["title"] == "Ejecución 1 de 20" and p["remaining"] == 20
    p = rp.progress(None, 0, _latest(secs=rp.START_GRACE_SECONDS + 1), None, NOW)
    assert p["state"] == "terminado" and p["shown"] == 20 and p["remaining"] == 0


def test_finished_and_queue_and_interrupted():
    p = rp.progress(None, 0, _latest(), _live(20), NOW)
    assert p["state"] == "terminado" and p["title"] == "Terminado · 20 de 20"
    auth = {"label": "Premio mayor", "queue": True, "step": 2, "at": NOW.isoformat()}           # fila: el paso 3 de 3 ya está habilitado
    p = rp.progress(auth, 3, _latest(), _live(20, queue_step=2, queue_total=3), NOW)
    assert p["state"] == "listo" and "terminó con 20 de 20" in p["detail"]
    p = rp.progress(None, 3, _latest(), _live(4, queue_step=2, queue_total=3), NOW)
    assert (p["queue_step"], p["queue_total"]) == (2, 3) and "sorteo 2 de 3 de la fila" in p["detail"]
    p = rp.progress(None, 0, _latest(), _live(7, secs=rp.STALE_SECONDS + 5), NOW)
    assert p["state"] == "interrumpido" and p["title"] == "Ejecución 8 de 20" and "dejó de informar" in p["detail"]


def test_a_report_about_an_older_draw_is_ignored():
    p = rp.progress(None, 0, _latest(id_=10, secs=500), _live(3, id_=9), NOW)
    assert p["state"] == "terminado" and p["draw_id"] == 10


def test_clean_report_only_accepts_the_latest_draw_and_clamps_numbers():
    assert rp.clean_report({"draw_id": 9, "shown": 99}, 9, 20)["shown"] == 20
    assert rp.clean_report({"draw_id": 9, "shown": -3}, 9, 20)["shown"] == 0
    assert rp.clean_report({"draw_id": 8, "shown": 1}, 9, 20) is None
    assert rp.clean_report({"draw_id": "x", "shown": 1}, 9, 20) is None
    assert rp.clean_report({"draw_id": 9, "shown": 1}, None, 0) is None


# ------------------------------------------------------------------ pantalla del sorteo (texto)
def test_display_keeps_the_wheel_fixed_with_many_winners():
    css = _t("static/css/gw-ruleta-display.css")
    assert "grid-template-rows: minmax(0, 1fr)" in css                                   # la fila mide el alto de la pantalla
    assert "max-height: 100%; min-height: 0; overflow: hidden" in css                    # la columna de datos no la empuja
    assert ".rr-result--multi { flex: 0 1 auto; min-height: 0;" in css and "overflow-y: auto" in css
    assert "align-self: center; justify-self: center" in css
    page = _t("templates/roulette_display.html")
    assert "prev.classList.add('rr-past')" in page and "$('result').prepend(card)" in page          # el último grande arriba; los anteriores compactos
    assert 'id="progress"' in page and "Ganador ${shown + 1} de ${total}" in page


def test_display_keyboard_cursor_and_progress_report():
    page = _t("templates/roulette_display.html")
    assert "url_for('static', path='js/roulette-keys.js')" in page and "RouletteKeys.displayAction(e)" in page
    assert "RouletteKeys.hideIdleCursor(document.documentElement, 2000)" in page and 'id="keysHelp"' in page
    assert "if (e.target === $('spinBtn')) return;" in page                             # con el foco en el botón no gira dos veces
    assert "`${base}/progress`" in page and "if (!draw.draw_id) return;" in page          # solo la pantalla que giró informa
    assert page.count("setInterval(") == 1                                               # el único sigue siendo la cuenta atrás del inicio «solo»
    css = _t("static/css/gw-ruleta-display.css")
    assert ".rr-nocursor, .rr-nocursor * { cursor: none !important; }" in css


def test_operator_screen_shows_live_progress_and_has_the_a_shortcut():
    ui = _t("templates/kiosk_ruleta.html")
    for needle in ('id="liveBox"', 'id="liveTitle"', 'id="liveShown"', 'id="liveLeft"', 'id="liveQueue"', "paintLive(a.progress)",
                   "if (document.hidden) return;", "visibilitychange", "RouletteKeys.operatorAction(e)", 'aria-keyshortcuts="A"', "data-gw-nofold"):
        assert needle in ui, needle
    assert "setInterval(" not in ui and " onclick=" not in ui and "alert(" not in ui
    css = _t("static/css/gw-ruleta.css")
    block = css[css.index(".gw-ruleta-live {"):]
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", block)                            # solo tokens --gw-*, ningún color suelto


def test_progress_route_and_authorization_progress_are_in_the_router():
    src = _t("app/routers/roulette.py")
    assert '@public_router.post("/r/{token}/progress")' in src and "def report_progress(" in src and "async def report_progress" not in src
    assert '"progress": _progress(db, cfg)' in src and 'b.pop("live", None)' in src and "with_for_update()" in src


# ------------------------------------------------------------------ atajos (Node)
def test_keys_module_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node no está instalado")
    expr = ("const K=require('./static/js/roulette-keys.js');const ev=(key,o)=>Object.assign({key,target:{tagName:'BODY'}},o||{});"
            "console.log(JSON.stringify(["
            "K.displayAction(ev(' ')),K.displayAction(ev('Enter')),K.displayAction(ev('f')),K.displayAction(ev('F')),K.displayAction(ev('?')),K.displayAction(ev('Escape')),"
            "K.displayAction(ev('x')),K.displayAction(ev(' ',{repeat:true})),K.displayAction(ev(' ',{target:{tagName:'INPUT',type:'text'}})),"
            "K.displayAction(ev('f',{ctrlKey:true})),K.operatorAction(ev('a')),K.operatorAction(ev('A',{shiftKey:true})),"
            "K.operatorAction(ev('a',{target:{tagName:'TEXTAREA'}})),K.operatorAction(ev('a',{metaKey:true})),"
            "K.isTyping({tagName:'INPUT',type:'checkbox'}),K.isTyping({tagName:'SELECT'}),K.DISPLAY_HELP.length]))")
    out = json.loads(subprocess.run([node, "-e", expr], capture_output=True, text=True, cwd=ROOT, check=True).stdout)
    assert out == ["spin", "spin", "fullscreen", "fullscreen", "help", "close", None, None, None, None, "authorize", None, None, None, False, True, 5]


# ------------------------------------------------------------------ con base
def _setup(client, factory, db, n=6):
    from tests.conftest import login
    staff = factory.staff("coordinador", "coord1")
    ev = factory.event("en_proceso", coordinator=staff)
    for i in range(1, n + 1):
        factory.person(ev, f"{1000 + i}", f"Nombre{i}", f"Apellido{i}")
    db.commit()
    login(client, "coord1")
    return ev


def test_the_display_reports_progress_and_the_operator_sees_it(client, factory, db):
    from tests.conftest import login
    ev = _setup(client, factory, db)
    api = f"/api/events/{ev.id}/roulette"
    assert client.put(f"{api}/behavior", json={"mode": "ordered", "winners": ["1001", "1002", "1003"]}).status_code == 200
    token = client.post(f"{api}/display-link").json()["url"].rsplit("/r/", 1)[1]
    assert client.post(f"{api}/authorize", json={"label": "Rifa"}).status_code == 200
    assert client.get(f"{api}/authorization").json()["progress"]["state"] == "listo"
    client.post("/logout")
    draw = client.post(f"/r/{token}/spin").json()
    assert client.post(f"/r/{token}/progress", json={"draw_id": draw["draw_id"] - 1, "shown": 1}).status_code == 400      # solo el último sorteo
    assert client.post(f"/r/{token}/progress", json={"draw_id": draw["draw_id"], "shown": 1}).json() == {"ok": True}
    assert client.post("/r/no-existe/progress", json={"draw_id": draw["draw_id"], "shown": 1}).status_code == 404
    login(client, "coord1")
    p = client.get(f"{api}/authorization").json()["progress"]
    assert p["state"] == "girando" and p["title"] == "Ejecución 2 de 3" and (p["shown"], p["remaining"]) == (1, 2)
    assert "live" not in client.get(api).json()["behavior"]                              # el progreso no se mezcla con el comportamiento
    client.post("/logout")
    client.post(f"/r/{token}/progress", json={"draw_id": draw["draw_id"], "shown": 3})
    login(client, "coord1")
    p = client.get(f"{api}/authorization").json()["progress"]
    assert p["state"] == "terminado" and p["title"] == "Terminado · 3 de 3"
    assert client.put(f"{api}/behavior", json={"mode": "ordered", "winners": ["1002", "1001"]}).json()["winners"] == ["1002", "1001"]      # guardar sigue igual
