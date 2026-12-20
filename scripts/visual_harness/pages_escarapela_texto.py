"""18-dic-2026 texto largo de la escarapela: el diseñador (templates/badge_editor.html) con el interruptor «Dar prioridad al texto» / «Respetar el tamaño». Datos ficticios.
Variantes (?v=): grow | shrink | hgrow (horizontal, dar prioridad) | hshrink. La plantilla la sirve mocks_escarapela_texto.py."""


def context(key, v, Obj, simple):
    if key != 'badge_editor':
        return None
    import pages
    ctx = {**pages.kiosk_ctx(Obj, ''), 'template_kind': 'badge', 'kind_name': 'escarapelas', 'company_name': 'Golden Eventos y Logística', 'last_name_hidden': False}
    return 'badge_editor.html', ctx
