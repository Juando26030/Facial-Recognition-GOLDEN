"""API ficticia del bingo."""
from mocks import route


@route('GET', r'/api/events/\d+/bingo')
def bingo_state(v, q):
    cur = None if v == 'empty' else {'id': 1, 'label': 'Primer premio', 'pattern_label': 'Línea', 'mode_label': 'Todos al azar', 'status': 'running', 'pace': 'auto', 'balls': [5, 17, 33, 48, 62, 9, 21],
                                      'count': 7, 'cards': 120, 'next_in': 4, 'winners': [], 'interval_min': 6, 'interval_max': 9, 'is_random': True}
    return {'current': cur, 'games': [] if v == 'empty' else [{**cur, 'winners': []}],
            'cards': {'total': 120, 'assigned': 100, 'virtual': 80, 'printed': 30, 'external': 10},
            'patterns': [{'key': 'line', 'label': 'Línea', 'cells': [0, 1, 2, 3, 4]}, {'key': 'row', 'label': 'Fila', 'cells': [5, 6, 7, 8, 9]}],
            'modes': [{'key': 'all', 'label': 'Al azar entre todos'}, {'key': 'single_fixed', 'label': 'Cartón elegido'}],
            'settings': {'voice': True, 'kinds': {'virtual': True, 'printed': True, 'external': False}}, 'display_url': 'https://app.ejemplo.test/bingo/abc123'}


@route('GET', r'/api/events/\d+/bingo/cards.*')
def bingo_cards(v, q):
    return {'items': [], 'total': 0}
