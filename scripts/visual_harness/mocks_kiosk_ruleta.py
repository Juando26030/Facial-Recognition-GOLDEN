"""API simulada de la ruleta (datos ficticios)."""
from mocks import route


@route('GET', r'/api/events/\d+/roulette')
def rl_get(v, q):
    return {'behavior': {'queue': [], 'mode': 'filter_random', 'winners': [], 'count': 1, 'batch_size': 1, 'filter': {'conditions': []}, 'exclude_previous_winners': True, 'all_reset_at': None},
            'style': {}, 'fonts': ['Roboto'], 'modes': ['single_fixed', 'ordered', 'shuffled', 'all', 'filter_manual', 'filter_random'], 'winner_field_choices': [],
            'has_display_link': False, 'candidates_total': 320, 'event_status': 'en_proceso', 'authorized': False}


@route('GET', r'/api/events/\d+/roulette/fields')
def rl_fields(v, q):
    return [{'key': 'status', 'label': 'Estado de registro', 'type': 'choice', 'choices': [['registrado', 'Registrado']]}]


@route('GET', r'/api/events/\d+/roulette/display-link')
def rl_link(v, q):
    return {'url': 'https://app.example/r/abc', 'has_link': False}


@route('GET', r'/api/events/\d+/roulette/draws')
def rl_draws(v, q, *a):
    return []


@route('GET', r'/api/events/\d+/roulette/candidates')
def rl_cands(v, q):
    return {'people': [{'id': str(i), 'name': 'Persona Ficticia %d' % i, 'document': str(1000 + i)} for i in range(20)], 'total': 20}


@route('GET', r'/api/events/\d+/roulette/(round|authorization)')
def rl_round(v, q, *a):
    return {}


@route('GET', r'/api/events/\d+/roulette/queue')
def rl_queue(v, q):
    return {'steps': []}
