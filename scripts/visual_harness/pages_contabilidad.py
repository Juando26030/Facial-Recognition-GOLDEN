"""Contabilidad para el arnés visual (datos ficticios en mocks_contabilidad.py)."""


def context(key, v, Obj, simple):
    if key != 'contabilidad':
        return None
    return 'contabilidad.html', {**simple, 'staff_role': 'admin', 'sidebar_active': 'contabilidad'}
