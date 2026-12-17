"""Editor de formularios para el arnés visual (diseño estático; la API no está simulada, el JS solo muestra vacío)."""


def context(key, v, Obj, simple):
    if key != 'kiosk_formulario_editor':
        return None
    from pages import kiosk_ctx
    return 'kiosk_formulario_editor.html', {**kiosk_ctx(Obj, v), 'form_id': 7}
