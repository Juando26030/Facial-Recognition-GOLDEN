"""Legalizaciones y Preimpresiones para el arnés (datos ficticios en mocks_legpre.py)."""


def context(key, v, Obj, simple):
    if key not in ('legalizaciones', 'preimpresiones'):
        return None
    import pages
    return ('kiosk_' + key + '.html'), {**pages.kiosk_ctx(Obj, v), 'company_name': 'Golden Eventos y Logística', 'staff_role': 'coordinador'}
