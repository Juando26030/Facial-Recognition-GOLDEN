"""Plantilla de escarapela ficticia para el diseñador (pages_escarapela_texto.py). El modo sale de la variante (cookie vv=)."""
import mocks
from mocks import route

_MINE = ('grow', 'shrink', 'hgrow', 'hshrink')

_TXT = {"rotation": 0, "font_family": "Roboto", "font_color": "#000000", "align": "center"}


def _tpl(v):
    horizontal = (v or '').startswith('h')
    mode = 'shrink' if (v or '').endswith('shrink') else 'grow'
    if horizontal:
        els = [
            {**_TXT, "id": "n", "type": "text_variable", "variable": "first_name", "x": 1, "y": 4, "width": 70, "height": 10, "z_index": 1, "font_size": 20, "font_weight": "bold", "text_case": "upper"},
            {**_TXT, "id": "e", "type": "text_variable", "variable": "entity", "x": 1, "y": 16, "width": 70, "height": 7, "z_index": 2, "font_size": 13, "font_weight": "normal"},
            {"id": "q", "type": "qr", "variables": ["id"], "qr_mode": "code", "x": 74, "y": 4, "width": 24, "height": 24, "rotation": 0, "z_index": 3},
            {**_TXT, "id": "f", "type": "text_static", "content": "ORUM · GOLDEN", "x": 1, "y": 46, "width": 98, "height": 6, "z_index": 4, "font_size": 10, "font_weight": "normal"},
        ]
        return {"id": 1, "name": "Escarapela", "width_mm": 100, "height_mm": 58.9, "orientation": "horizontal", "background_type": "color", "background_value": "#FFFFFF", "elements": els, "text_overflow": mode}
    els = [
        {**_TXT, "id": "n", "type": "text_variable", "variable": "first_name", "x": 1, "y": 8, "width": 60, "height": 9, "z_index": 1, "font_size": 18, "font_weight": "bold", "text_case": "upper"},
        {**_TXT, "id": "a", "type": "text_variable", "variable": "last_name", "x": 1, "y": 18, "width": 60, "height": 9, "z_index": 2, "font_size": 18, "font_weight": "bold", "text_case": "upper"},
        {**_TXT, "id": "e", "type": "text_variable", "variable": "entity", "x": 1, "y": 29, "width": 60, "height": 6, "z_index": 3, "font_size": 12, "font_weight": "normal"},
        {"id": "q", "type": "qr", "variables": ["id"], "qr_mode": "code", "x": 18, "y": 40, "width": 26, "height": 26, "rotation": 0, "z_index": 4},
        {**_TXT, "id": "f", "type": "text_static", "content": "ORUM · GOLDEN", "x": 1, "y": 88, "width": 60, "height": 6, "z_index": 5, "font_size": 10, "font_weight": "normal"},
    ]
    return {"id": 1, "name": "Escarapela", "width_mm": 62, "height_mm": 100, "orientation": "vertical", "background_type": "color", "background_value": "#FFFFFF", "elements": els, "text_overflow": mode}


@route('GET', r'/api/events/\d+/badge-template')
def badge_tpl(v, q):
    if v not in _MINE:          # las demás pantallas (certificados) siguen con su simulación
        return {'name': 'Certificado de asistencia', 'width_mm': 297, 'height_mm': 210, 'updated_at': '2026-11-10T15:00:00'}
    return _tpl(v)


mocks.ROUTES.insert(0, mocks.ROUTES.pop(mocks.ROUTES.index(next(r for r in mocks.ROUTES if r[2] is badge_tpl))))          # antes que la de certificados


@route('GET', r'/api/events/\d+/categories')
def badge_cats(v, q):
    return {"categories": [], "badge_per_category": False}


@route('GET', r'/api/events/\d+/print-settings')
def badge_print_settings(v, q):
    return {"settings": {}}
