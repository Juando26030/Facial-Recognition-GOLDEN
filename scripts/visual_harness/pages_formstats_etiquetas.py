"""Estadísticas de formulario y etiquetas del almacén para el arnés (datos ficticios en mocks_formstats_etiquetas.py)."""


def context(key, v, Obj, simple):
    if key == 'form_stats':
        return 'form_stats.html', {**simple, 'staff_name': 'Ana Ejemplo', 'back_url': '/formularios', 'back_label': 'Volver', 'client_view': False, 'public_view': None,
                                   'form_id': 5, 'event_id': 42, 'event_name': 'Feria Ejemplo 2026', 'form_name': 'Inscripción general', 'api_url': '/api/forms/5/stats', 'blocked_message': ''}
    if key == 'almacen_etiquetas':
        return 'almacen_etiquetas.html', {**simple}
    return None
