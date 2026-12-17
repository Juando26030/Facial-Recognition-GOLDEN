"""API simulada (ficticia) de /sistema."""
from mocks import route


@route('GET', r'/api/ops/status')
def sis_status(v, q):
    ids = [('database', 'Base de datos', 'green', '12 ms'), ('connections', 'Conexiones', 'green', '4 de 20'), ('queue', 'Cola de trabajos', 'yellow', '3 pendientes'),
           ('errors', 'Errores', 'green', '0 en 1 h'), ('payments', 'Pagos', 'green', 'Al día'), ('emails', 'Correos', 'red', '2 fallidos'),
           ('events', 'Eventos', 'green', '1 en curso'), ('version', 'Versión', 'green', 'abc123'), ('backup', 'Respaldo', 'green', 'Hace 2 h')]
    items = [{'id': i, 'title': t, 'level': l, 'value': val, 'reason': 'Motivo de prueba' if l != 'green' else '', 'action': 'Revisar el servicio.' if l != 'green' else ''} for i, t, l, val in ids]
    return {'level': 'red', 'items': items}


@route('GET', r'/api/ops/deploy-allowed')
def sis_deploy(v, q):
    return {'allowed': False, 'hours': 2, 'reasons': ['Hay un evento en curso.']}
