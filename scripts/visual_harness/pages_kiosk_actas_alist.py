"""Actas de novedades e Inventario del evento (alistamiento) para el arnés; datos ficticios."""


def context(key, v, Obj, simple):
    if key not in ('kiosk_actas', 'kiosk_alistamiento'):
        return None
    import pages
    ctx = {**pages.kiosk_ctx(Obj, v), 'company_name': 'Golden Eventos y Logística'}
    return key + '.html', ctx
