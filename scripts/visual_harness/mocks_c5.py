"""API simulada del calendario: eventos largos y varios el mismo día (datos ficticios)."""
import datetime

from mocks import route


@route('GET', r'/api/events/calendar')
def cal_events(v, q):
    today = datetime.date.today()
    first = today.replace(day=1)
    out = []
    names = ['Congreso Nacional de Innovación, Tecnología Aplicada y Transformación Digital', 'Feria Pyme', 'Asamblea General de Copropietarios Torres del Parque',
             'Lanzamiento de Producto Acme', 'Feria Empresarial del Caribe', 'Capacitación Regional de Seguridad y Salud en el Trabajo']
    for i, n in enumerate(names):
        s = first + datetime.timedelta(days=3 + i * 2)
        e = s + datetime.timedelta(days=4 if i % 2 == 0 else 1)
        out.append({'id': i + 1, 'name': n, 'event_code': 'EV%02d' % i, 'tenant_name': 'Asociación Colombiana de Ingenieros de Sistemas', 'location': 'Centro de Convenciones Ágora',
                    'city': 'Bogotá', 'country': 'Colombia', 'status': 'creado', 'start_date': s.isoformat(), 'end_date': e.isoformat(), 'setup_date': s.isoformat(),
                    'event_time_start': '08:00', 'event_time_end': '18:00', 'commercial_name': 'María Fernanda Rodríguez', 'coordinator_name': 'Juan Pérez',
                    'bandana_color_name': 'Azul', 'notes': 'Notas largas del evento. ' * 4, 'extra': {}, 'switches': {}})
    # varios eventos el mismo día para forzar celdas muy altas
    for k in range(3):
        d = (first + datetime.timedelta(days=10)).isoformat()
        out.append({**out[0], 'id': 20 + k, 'name': 'Evento simultáneo %d con nombre largo para probar' % (k + 1), 'start_date': d, 'end_date': d})
    return out


@route('GET', r'/api/calendar/notes')
def cal_notes(v, q):
    return []


@route('GET', r'/api/event-template')
def cal_tpl(v, q):
    return 404, {'detail': 'sin plantilla'}, {}
