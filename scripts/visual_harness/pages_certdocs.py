"""Certificados y Documentos del evento para el arnés visual (datos ficticios en mocks_certdocs.py)."""


def context(key, v, Obj, simple):
    if key not in ('kiosk_certificados', 'kiosk_documentos'):
        return None
    import pages
    ev = pages.event(Obj, '')
    if v == 'fin':
        ev.status = 'finalizado'
    return key + '.html', {**simple, 'event': ev, 'sidebar_active': 'eventos', 'staff_role': 'admin'}
