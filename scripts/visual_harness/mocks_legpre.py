"""API ficticia de Legalizaciones y Preimpresiones."""
from mocks import route

KINDS = [('hospedaje', 'Hospedaje'), ('pasaje', 'Pasajes'), ('taxi_terminal', 'Taxis terminal'), ('taxi_ciudad', 'Taxis ciudad'), ('digitador', 'Digitadores(as)'), ('alimentacion', 'Alimentación'), ('otro', 'Otros gastos')]


@route('GET', r'/api/events/\d+/legalization')
def leg(v, q):
    lines = [{'id': i, 'kind': 'hospedaje', 'date': '2026-11-0%d' % i, 'vendor_name': 'Hotel Ejemplo %d' % i, 'tax_id': '900123', 'amount': 250000 * i, 'iva': 0, 'archived': False, 'approved': None,
              'has_support': True, 'has_evidence': False, 'concept': 'Noche'} for i in range(1, 4)]
    return {'header': {'status': 'borrador', 'responsible_name': 'Ana Ejemplo', 'responsible_cc': '123', 'advance_amount': 500000, 'legalization_date': '2026-11-10', 'event_code': 'CNIT26', 'event_name': 'Feria Pyme', 'city': 'Bogotá', 'review_note': ''},
            'summary': {'total': 1500000, 'devolver': 0, 'reembolsar': 1000000, 'hospedaje': 1500000}, 'lines': lines, 'kinds': [{'kind': k, 'label': l} for k, l in KINDS],
            'file_name': 'Legalizacion_CNIT26.xlsx', 'can_review': False}


@route('GET', r'/api/events/\d+/preprint/fields')
def pfields(v, q):
    return [{'key': 'category', 'label': 'Categoría', 'type': 'text'}, {'key': 'entity', 'label': 'Entidad', 'type': 'text'}]


@route('GET', r'/api/events/\d+/preprint/people')
def ppeople(v, q):
    ppl = [{'id': str(1000 + i), 'name': 'Persona Ejemplo %d' % i, 'entity': 'Ministerio %d' % (i % 3), 'role': '', 'categories': ['VIP'], 'status': 'registrado' if i % 2 else 'no_registrado',
            'preprinted_at': '2026-11-18T10:00:00' if i % 4 == 0 else None, 'times_printed': 0} for i in range(30)]
    return {'event_status': 'creado' if v == 'creado' else 'en_proceso', 'can_preprint': True, 'max_batch': 300, 'register_on_print': False, 'total': 30, 'preprinted': 8, 'pending': 22, 'people': ppl}
