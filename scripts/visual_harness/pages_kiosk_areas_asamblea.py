"""Control de áreas y Asamblea para el arnés (datos ficticios en mocks_kiosk_areas_asamblea.py)."""


def context(key, v, Obj, simple):
    if key not in ('kiosk_areas', 'kiosk_asamblea'):
        return None
    import pages
    ctx = {**pages.kiosk_ctx(Obj, v), 'staff_role': 'admin', 'company_name': 'Golden Eventos y Logística', 'reg_card_fields_json': '[]'}
    ctx['event'].areas_enabled = True
    ctx['event'].areas_autoscan = False
    ctx['event'].areas_dwell_enabled = False
    ctx['event'].dwell_prize_enabled = False
    ctx['event'].code_enabled = False
    return key + '.html', ctx
