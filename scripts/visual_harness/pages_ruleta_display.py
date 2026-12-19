"""Pantalla del sorteo (proyector, /r/<token>) para el arnés: datos ficticios (ver mocks_ruleta_display.py)."""


def context(key, v, Obj, simple):
    if key != 'roulette_display':
        return None
    return 'roulette_display.html', {'token': 'demo', 'event_name': 'Evento de prueba'}
