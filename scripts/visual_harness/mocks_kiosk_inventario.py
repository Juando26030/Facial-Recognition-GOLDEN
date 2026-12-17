"""API simulada (ficticia) del control de inventario del kiosco."""
from mocks import route

_ITEMS = [{'id': i, 'name': n, 'available': a, 'initial_qty': t, 'is_group': False, 'parent_id': None, 'max_per_person': 1, 'allow_multiple': False}
          for i, (n, a, t) in enumerate([('Kit de bienvenida', 612, 850), ('Bolso institucional', 300, 850), ('Almuerzo', 0, 850)], 1)]


@route('GET', r'/api/events/\d+/inventory')
def kinv_items(v, q):
    return _ITEMS


@route('GET', r'/api/events/\d+/inventory/deliveries')
def kinv_del(v, q):
    return []
