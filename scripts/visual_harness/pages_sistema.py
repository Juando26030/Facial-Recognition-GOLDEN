"""Estado del sistema para el arnés visual."""


def context(key, v, Obj, simple):
    if key != 'sistema':
        return None
    return 'sistema.html', {**simple, 'staff_role': 'super_admin', 'sidebar_active': 'sistema'}
