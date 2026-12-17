"""API simulada (datos FICTICIOS) de Contabilidad."""
from mocks import route


@route('GET', r'/api/accounting/events')
def ct_events(v, q):
    evs = [{'id': i, 'name': f'Evento ejemplo {i}', 'client': 'Cliente Ficticio SAS', 'code': f'EV-{100 + i}', 'start': '2026-11-10', 'end': '2026-11-12', 'invoices': i % 3 != 0,
            'invoiced': 8000000 * i, 'collected': 3000000 * i, 'pending': 5000000 * i, 'overdue': 0 if i % 2 else 1000000, 'staff_cost': 900000 * i} for i in range(1, 15)]
    return {'from': '2026-11-01', 'to': '2026-12-17', 'events': evs, 'totals': {'invoiced': 90000000, 'collected': 40000000, 'pending': 50000000, 'overdue': 3000000, 'staff_cost': 9000000}}
