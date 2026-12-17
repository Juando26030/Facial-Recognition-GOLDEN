"""API simulada de «Diseñar plantilla para eventos» (datos ficticios: la plantilla de fábrica)."""
import json
from pathlib import Path
from mocks import route

_DATA = json.loads((Path(__file__).with_name('mock_plantilla_evento.json')).read_text(encoding='utf-8'))


@route('GET', r'/api/event-template')
def tpl_get(v, q):
    return _DATA


import mocks  # noqa: E402
mocks.ROUTES.insert(0, mocks.ROUTES.pop())      # gana a otras simulaciones de la misma ruta
