"""API simulada (datos FICTICIOS) de Control de áreas y Asamblea."""
from mocks import route

NAMES = ['Ana María Gómez', 'Luis Pérez', 'Sofía Díaz', 'Carlos Rodríguez', 'Valentina Ospina', 'Mateo López', 'Daniela Fernández', 'Pedro Ruiz']


@route('GET', r'/api/events/\d+/areas')
def areas(v, q):
    return [{'id': 1, 'name': 'Salón A', 'inside': 12, 'allow_reentry': True, 'is_group': False, 'parent_id': None},
            {'id': 2, 'name': 'Salón B', 'inside': 4, 'allow_reentry': False, 'is_group': False, 'parent_id': None},
            {'id': 3, 'name': 'Auditorio', 'inside': 30, 'allow_reentry': True, 'is_group': False, 'parent_id': None}]


@route('GET', r'/api/events/\d+/areas/\d+/presence')
def presence(v, q):
    return [{'id': str(1000 + i), 'name': NAMES[i % 8], 'direction': 'in' if i % 3 else 'out', 'time': f'2026-12-17T1{i % 10}:0{i % 6}:00'} for i in range(14)]


def _q(i, status, text):
    opts = [{'id': 'y', 'text': 'Sí'}, {'id': 'n', 'text': 'No'}]
    res = {'options': [{'id': 'y', 'text': 'Sí', 'percent': 62, 'votes': 31, 'weight': 31}, {'id': 'n', 'text': 'No', 'percent': 38, 'votes': 19, 'weight': 19}],
           'winner': 'y', 'decision': 'Aprobada', 'approved': True, 'cast_votes': 50, 'cast_weight': 50, 'annulled': 0}
    return {'id': i, 'position': i, 'text': text, 'kind': 'yes_no', 'kind_label': 'Sí o no', 'majority': 'simple', 'majority_label': 'Mayoría simple', 'majority_percent': 50, 'secret': False,
            'status': status, 'options': opts, 'participation': {'votes': 50, 'weight': 50, 'weight_percent': 61, 'annulled': 0}, 'result': res, 'by_proxy': 3, 'by_operator': 1}


@route('GET', r'/api/events/\d+/assembly')
def assembly(v, q):
    return {'settings': {'quorum_basis': 'weight', 'quorum_percent': 50, 'max_proxies': 2, 'geo': {'enabled': False, 'lat': None, 'lng': None, 'radius_m': 150, 'polygon': []}},
            'display_url': None, 'voters': 80,
            'quorum': {'reached': True, 'basis': 'weight', 'required': 50, 'present_people': 52, 'total_people': 80, 'weight_percent': 61, 'by_proxy_people': 3},
            'questions': [_q(1, 'open', '¿Aprueba el presupuesto del próximo año?'), _q(2, 'closed', '¿Aprueba el acta anterior?'), _q(3, 'draft', '¿Elige a la nueva junta?')],
            'kinds': [{'key': 'yes_no', 'label': 'Sí o no'}], 'majorities': [{'key': 'simple', 'label': 'Mayoría simple'}]}


@route('GET', r'/api/events/\d+/assembly/voters')
def voters(v, q):
    return {'total': 8, 'shown': 8, 'quorum': {}, 'voters': [{'id': i, 'name': NAMES[i % 8], 'unit': f'Apto {100 + i}', 'weight': 1.25, 'present': i % 2 == 0, 'proxy_to': None, 'holds': [], 'link': ''} for i in range(8)]}
