"""Registro de la puerta y Base de datos (roster) para el arnés: completa variables de contexto que faltaban (datos ficticios)."""


def context(key, v, Obj, simple):
    if key not in ('regpuerta', 'kiosk_roster'):
        return None
    import pages
    ev = pages.event(Obj, v)
    ctx = {**pages.kiosk_ctx(Obj, v), 'dependents_cfg_json': 'null', 'reg_card_fields_json': '[]', 'text_case_json': 'null', 'autoprint_rules': False,
           'company_name': 'Golden Eventos y Logística', 'roster_blocked': False}
    if key == 'kiosk_roster':
        ctx['staff_role'] = 'admin'
    return ('kiosk_registro.html' if key == 'regpuerta' else key + '.html'), ctx
