"""API simulada de la pantalla del sorteo (/r/<token>): datos FICTICIOS. Variante (?v=): «n20», «n5»… = cuántos ganadores trae el giro; «jackpot» = estilo casino; «manual» = giro libre."""
import re

from mocks import route

STYLE = {
    "title": "¡Sorteo!", "title_font": "Bebas Neue", "title_color": "#FFFFFF", "font_family": "Montserrat", "text_color": "#FFFFFF",
    "colors": ["#D4AF37", "#0A0E2E", "#B8941F", "#1B2456", "#E8C766", "#141B47"], "background_color": "#0A0E2E", "background_image": "", "logo": "",
    "pointer_color": "#FF4D6D", "winner_bg": "#D4AF37", "winner_color": "#0A0E2E", "spin_seconds": 1, "wheel_style": "circular", "winner_fields": ["entity"],
    "top_images_cfg": [], "name_scale": 100, "fields_scale": 150, "top_images": [], "spin_mode": "fixed", "voice": False,
}


def _n(v):
    m = re.search(r'n(\d+)', v or '')
    return int(m.group(1)) if m else 1


@route('GET', r'/r/(\w+)/state')
def rd_state(v, q, tok):
    style = {**STYLE, "wheel_style": "jackpot" if "jackpot" in (v or '') else "circular"}
    return {"style": style, "event_name": "Evento de prueba", "event_status": "en_proceso", "latest_id": 7, "draw": None,
            "authorized": True, "authorized_label": "Sorteo de prueba", "authorized_next": None}


@route('POST', r'/r/(\w+)/spin')
def rd_spin(v, q, tok):
    n = _n(v)
    winners = [{"position": i, "name": f"Persona Ficticia Número {i}", "fields": [{"label": "Empresa", "value": f"Empresa Ficticia {i} S.A.S.", "entity": True}]} for i in range(1, n + 1)]
    pool = [f"Persona Ficticia {i}" for i in range(1, 60)]
    out = {"draw_id": 8, "mode": "filter_random", "is_random": True, "winners": winners, "pool": pool, "label": "Sorteo de prueba", "spin_seconds": 1}
    if "manual" in (v or ''):
        out["spin_mode"] = "manual"          # giro libre: Espacio inicia y Espacio detiene
    return out
