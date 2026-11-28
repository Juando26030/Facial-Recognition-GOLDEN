"""28-nov-2026: Inventario y Zonas vuelven a pedir la lista de personas (alguien registrado hace poco debe aparecer sin recargar)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_inventario_refreshes_people_when_not_found():
    js = (ROOT / "static/js/inventario.js").read_text(encoding="utf-8")
    assert "function refreshUsers" in js and "ensureFresh" in js and "onMiss" in js
    assert "visibilitychange" in js and "setInterval" in js
    assert "await ensureFresh(d.cedula)" in js and "ensureFresh(r.cedula)" in js          # la cámara también actualiza antes de decir «no está»


def test_zonas_and_finder_hooks():
    assert "function refreshUsers" in (ROOT / "static/js/areas.js").read_text(encoding="utf-8")
    assert "cfg.onMiss" in (ROOT / "static/js/person-finder.js").read_text(encoding="utf-8")
