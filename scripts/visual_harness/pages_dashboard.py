"""Portal de inicio del staff para el arnés (datos ficticios)."""


def context(key, v, Obj, simple):
    if key != 'portal':
        return None
    import sys
    sys.path.insert(0, '../..')
    from app.portal import portal_items
    return 'portal.html', {**simple, 'staff_role': 'admin', 'sidebar_active': 'inicio', 'first_name': 'Maria', 'can_admin': True, 'items': portal_items('admin', crm_visible=True)}
