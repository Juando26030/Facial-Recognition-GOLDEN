"""Ruleta (configuración) y Entrar con mi rostro para el arnés (datos ficticios)."""


def context(key, v, Obj, simple):
    if key not in ('kiosk_ruleta', 'kiosk_rostro'):
        return None
    import pages
    ctx = {**pages.kiosk_ctx(Obj, v), 'not_found': 'No te encontramos. Acércate al personal de acreditación.'}
    return key + '.html', ctx
