"""Control de inventario del kiosco para el arnés (datos ficticios; solo 'kiosk_inventario')."""


def context(key, v, Obj, simple):
    if key != 'kiosk_inventario':
        return None
    import pages
    return 'kiosk_inventario.html', {**pages.kiosk_ctx(Obj, v), 'company_name': 'Golden Eventos y Logística', 'inventory_assigned': False, 'reg_card_fields_json': '[]'}
