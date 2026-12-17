"""Estadísticas del evento para el arnés (datos ficticios)."""


def context(key, v, Obj, simple):
    if key != 'kiosk_estadisticas':
        return None
    import pages
    return 'kiosk_estadisticas.html', {**pages.kiosk_ctx(Obj, v), 'embed': False, 'public_view': None, 'stats_base': None, 'company_name': 'Golden'}
