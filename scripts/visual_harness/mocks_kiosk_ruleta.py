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


@route('GET', r'/api/events/\d+/roulette/round')
def rl_round(v, q, *a):
    return {}


# Progreso en vivo (17-dic-2026). Variante (?v=): «girando» (ejecución 5 de 20, fila 2 de 3), «listo», «terminado», «interrumpido»; sin variante: nada en curso.
@route('GET', r'/api/events/\d+/roulette/authorization')
def rl_auth(v, q, *a):
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
    from datetime import datetime, timedelta
    from app.roulette_progress import progress
    now = datetime(2026, 12, 17, 15, 0, 0)
    latest = {"id": 9, "total": 20, "created_at": (now - timedelta(seconds=60)).isoformat()}
    live = {"draw_id": 9, "shown": 4, "total": 20, "at": (now - timedelta(seconds=3)).isoformat(), "queue_step": 2, "queue_total": 3}
    auth = None
    if 'listo' in (v or ''):
        auth, live = {"label": "Premio mayor", "queue": True, "step": 2, "at": now.isoformat()}, {**live, "shown": 20}
    elif 'terminado' in (v or ''):
        live = {**live, "shown": 20}
    elif 'interrumpido' in (v or ''):
        live = {**live, "at": (now - timedelta(minutes=30)).isoformat()}
    elif 'girando' not in (v or ''):
        latest, live = None, None
    p = progress(auth, 3, latest, live, now)
    return {"authorized": bool(auth), "label": (auth or {}).get("label", ""), "queue": bool(auth), "step": 2 if auth else 0, "total": 3 if auth else 0, "progress": p}


@route('GET', r'/api/events/\d+/roulette/queue')
def rl_queue(v, q):
    return {'steps': []}
