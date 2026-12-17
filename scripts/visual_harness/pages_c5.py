"""Calendario para el arnés visual (datos ficticios en mocks_c5.py)."""


def context(key, v, Obj, simple):
    if key != 'calendario':
        return None
    return 'calendario.html', {**simple, 'staff_role': 'admin', 'sidebar_active': 'calendario', 'staff_id': 1, 'assign_calendar': False,
                               'crm_calendar': False, 'crm_calendar_admin': False}
