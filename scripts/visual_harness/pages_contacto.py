"""Tarjeta pública de contacto (18-dic-2026): /t/<id>.<firma> y /tarjeta/<token>, pintada en el servidor. Datos ficticios.
Claves: tarjeta_contacto (?v=full|min|largo|gone)."""


def context(key, v, Obj, simple):
    if key != 'tarjeta_contacto':
        return None
    cards = {
        'full': {'name': 'María Fernanda Pérez', 'initials': 'MP', 'company': 'Orum Eventos', 'title': 'Gerente comercial', 'phone': '300 123 4567', 'email': 'maria@ejemplo.test',
                 'tel': '3001234567', 'whatsapp': '573001234567'},
        'min': {'name': 'Juan Pérez', 'initials': 'JP', 'company': '', 'title': '', 'phone': '300 765 4321', 'email': '', 'tel': '3007654321', 'whatsapp': '573007654321'},
        'largo': {'name': 'Juan Sebastián Alejandro Rodríguez Castañeda de la Hoz', 'initials': 'JS', 'company': 'Corporación Universitaria Minuto de Dios – Sede Bogotá Calle 80',
                  'title': 'Coordinador general de logística y producción de eventos', 'phone': '+57 300 123 4567', 'email': 'juan.sebastian.rodriguez.castaneda@corporacion-ejemplo.test',
                  'tel': '+573001234567', 'whatsapp': '573001234567'},
    }
    card = cards.get(v or 'full')
    return 'contact_card.html', {'token': '', 'event_name': 'Congreso Nacional de Logística 2026', 'available': card is not None, 'card': card, 'vcard_url': '/t/123456.k3j9a8x0p2qz/vcard',
                                 'logo_url': '/static/img/logo-golden.png', 'brand_css': '', 'request': Obj(session={}, query_params={}, base_url='https://app.ejemplo.test/')}
