"""API simulada (FICTICIA) de estadísticas de formulario y etiquetas del almacén."""
from mocks import route


@route('GET', r'/api/forms/5/stats')
def fs_stats(v, q):
    return {'form': {'id': 5, 'name': 'Inscripción general', 'state': 'activo', 'state_label': 'Activo'}, 'event': {'name': 'Feria Ejemplo 2026'},
            'generated_at': '2026-12-17T15:00:00Z', 'includes_tests': False,
            'summary': {'registered': 320, 'companions': 40, 'people_total': 360, 'visits': 900, 'conversion_pct': 35, 'last_at': '17/12 09:10'},
            'origin': {'known': 200, 'new': 100, 'unknown': 20}, 'capacity': {'total': 500, 'used': 320, 'left': 180, 'pct': 64, 'full': False},
            'quotas': [{'id': 'a', 'label': 'Cupo general', 'rule': 'Todos', 'limit': 300, 'used': 200, 'left': 100, 'pct': 66, 'closed': False, 'full': False, 'schedule': None},
                       {'id': 'b', 'label': 'Cupo VIP', 'rule': 'Tipo = VIP', 'limit': 50, 'used': 45, 'left': 5, 'pct': 90, 'closed': False, 'full': False, 'schedule': None}],
            'distributions': [{'label': 'Tipo de asistente', 'answered': 320, 'items': [{'label': 'General', 'count': 200, 'pct': 62}, {'label': 'VIP', 'count': 45, 'pct': 14}, {'label': 'Prensa', 'count': 75, 'pct': 24}]}],
            'timeline': {'labels': ['1', '2', '3'], 'datasets': [{'label': 'Nuevas', 'data': [10, 20, 30]}, {'label': 'Acumuladas', 'data': [10, 30, 60]}]}}
