"""API simulada (datos FICTICIOS) de /plataforma."""
from mocks import route


@route('GET', r'/api/platform/orgs')
def pl_orgs(v, q):
    usage = {'events_per_month': 3, 'users': 5, 'attendees_per_event': 1200, 'attendees_total': 5400, 'events_total': 22, 'clients': 14}
    ent = {'events_per_month': 4, 'users': 5, 'attendees_per_event': 2000, 'facial': True, 'crm': False}
    orgs = [{'id': 1, 'name': 'Golden Eventos', 'internal': True, 'plan': 'internal', 'plan_label': 'Interno', 'status': 'active', 'legal_name': 'Golden Eventos y Logística S.A.S.', 'nit': '900.000.000-1',
             'contact_email': 'info@ejemplo.com', 'contact_phone': '+57 300 000 0000', 'usage': usage, 'entitlements': {}, 'notes': ''}]
    for i, n in enumerate(['Eventos del Caribe', 'Fiestas Andinas', 'Ferias del Sur'], 2):
        orgs.append({'id': i, 'name': n, 'internal': False, 'plan': 'pro', 'plan_label': 'Pro', 'status': 'active', 'legal_name': n + ' S.A.S.', 'nit': '900.123.45%d-7' % i,
                     'contact_email': 'gerencia@ejemplo.com', 'contact_phone': '+57 300 123 4567', 'usage': usage, 'entitlements': ent, 'notes': 'Prueba hasta enero'})
    keys = [{'key': 'events_per_month', 'label': 'Eventos por mes', 'numeric': True}, {'key': 'users', 'label': 'Usuarios', 'numeric': True},
            {'key': 'attendees_per_event', 'label': 'Asistentes por evento', 'numeric': True}, {'key': 'facial', 'label': 'Facial', 'numeric': False}, {'key': 'crm', 'label': 'CRM', 'numeric': False}]
    return {'orgs': orgs, 'plans': [{'key': 'pro', 'label': 'Pro', 'values': ent}], 'keys': keys, 'external_accounts_ready': False}
