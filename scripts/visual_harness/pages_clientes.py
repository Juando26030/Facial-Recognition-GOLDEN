"""Clientes - Cuentas para el arnés visual."""


def context(key, v, Obj, simple):
    if key != 'clientes':
        return None
    return 'clientes.html', {**simple, 'staff_role': 'super_admin', 'sidebar_active': 'clientes', 'can_dl_digitadores': True, 'can_dl_clientes': True}
