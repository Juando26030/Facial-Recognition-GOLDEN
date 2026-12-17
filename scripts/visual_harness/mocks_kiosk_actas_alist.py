from mocks import route


@route('GET', r'/api/events/\d+/acts')
def acts(v, q):
    a = [{'id': i, 'title': t, 'status': s, 'status_label': l, 'created_at': '2026-11-09T14:30:00', 'coordinator_signed': s != 'borrador', 'client_signed': s == 'firmada', 'pdf': s == 'firmada', 'format': 'text', 'body': 'x'}
         for i, (t, s, l) in enumerate([('Novedades del primer día', 'firmada', 'Firmada'), ('Corte de energía en sala 2', 'registrado', 'Registrada'), ('Borrador cierre', 'borrador', 'Borrador')], 1)]
    return {'acts': a, 'can_write': True, 'is_client': False}


@route('GET', r'/api/events/\d+/inventory-checklist')
def chk(v, q):
    lines = [{'category': c, 'name': f'Elemento {i}', 'notes': 'Nota' if i % 3 == 0 else '', 'assigned': 10 + i, 'unit': 'und', 'out': 10 + i if i % 2 else 2, 'returned': 0, 'consumed': 0}
             for c in ('Sonido', 'Mobiliario', 'Papelería') for i in range(1, 6)]
    return {'available': True, 'source': 'cloud', 'lines': lines, 'fetched_at': '2026-11-09T14:30:00'}
