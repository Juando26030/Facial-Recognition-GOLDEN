"""Plataforma (SaaS) para el arnés visual (datos ficticios en mocks_plataforma.py)."""


def context(key, v, Obj, simple):
    if key != 'plataforma':
        return None
    return 'plataforma.html', {**simple, 'staff_role': 'super_admin', 'sidebar_active': 'plataforma'}
