"""API simulada (datos FICTICIOS) para la ficha de oportunidad: cotizaciones de la oportunidad."""
from mocks import route


@route('GET', r'/api/crm/opportunities/(\d+)/quotes')
def opp_quotes(v, q, oid):
    items = [] if v == 'empty' else [
        {'id': 1, 'number': 3001, 'version': 2, 'title': 'Cotización con computadores', 'stage': 'enviada', 'total': '14875000.00', 'currency': 'COP', 'created_at': '2026-11-10T15:00:00', 'archived': False, 'is_last': True},
        {'id': 2, 'number': 3002, 'version': 1, 'title': 'Cotización sin computadores', 'stage': 'borrador', 'total': '9800000.00', 'currency': 'COP', 'created_at': '2026-11-11T09:00:00', 'archived': False, 'is_last': False}]
    return {'items': items}
