"""API simulada (ficticia) de Certificados y Documentos."""
from mocks import route


@route('GET', r'/api/events/\d+/badge-template')
def cd_tpl(v, q):
    return {'name': 'Certificado de asistencia', 'width_mm': 297, 'height_mm': 210, 'updated_at': '2026-11-10T15:00:00'}


@route('GET', r'/api/users')
def cd_users(v, q):
    return [{'id': i, 'name': f'Persona de ejemplo {i}', 'certificate': i % 3 != 0} for i in range(1, 40)]


@route('GET', r'/api/events/\d+/certificates/public-link')
def cd_link(v, q):
    return {'url': 'https://app.ejemplo.test/certificados/abc123def456'}


@route('GET', r'/api/events/\d+/documents')
def cd_docs(v, q):
    return [{'id': i, 'name': f'Contrato de logística {i}', 'filename': f'contrato_{i}.pdf', 'size_bytes': 120000 * i, 'created_at': '2026-11-10T15:00:00', 'description': 'Documento de ejemplo' if i % 2 else '', 'archived': False} for i in range(1, 6)]
