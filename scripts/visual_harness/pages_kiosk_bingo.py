"""Bingo del operador para el arnés (datos ficticios)."""


def context(key, v, Obj, simple):
    if key != 'kiosk_bingo':
        return None
    import pages
    return 'kiosk_bingo.html', {**pages.kiosk_ctx(Obj, v), 'company_name': 'Golden'}
