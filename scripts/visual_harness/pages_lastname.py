"""18-dic-2026 «ocultar apellidos si no lo uso» (app/lastname.py): Parámetros › Campos con el control «Este evento usa apellidos» y Registro sin la columna/campo «Apellidos». Datos ficticios."""
import json


def context(key, v, Obj, simple):
    if key not in ('ln_params', 'ln_reg'):
        return None
    import pages
    mode = {'si': 'required', 'opc': 'optional', 'no': 'hidden'}.get(v, 'auto')
    hidden = mode in ('hidden', 'auto')
    fc = [dict(c) for c in pages.FIELD_CONFIGS]
    for c in fc:
        c['locked'] = c['key'] in ('id', 'first_name', 'last_name')
        if c['key'] == 'last_name':
            c['required'] = mode == 'required'
            if hidden:
                c['hidden'] = True
    shown = [c for c in fc if not c.get('hidden')]
    ln_state = {'required': mode == 'required', 'hidden': hidden, 'mode': mode, 'source': 'auto' if mode == 'auto' else 'manual', 'auto': False,
                'manual': {'required': True, 'optional': False}.get(mode), 'total': 120, 'with_last': 8}
    ctx = {**pages.kiosk_ctx(Obj, ''), 'last_name_state': ln_state, 'last_name_hidden': hidden}
    if key == 'ln_params':
        ctx.update({'field_configs_json': json.dumps(fc)})
        return 'kiosk_parametros.html', ctx
    ctx.update({'field_configs': shown, 'field_configs_json': json.dumps(shown), 'field_labels': {c['key']: c['label'] for c in shown},
                'dependents_cfg_json': 'null', 'reg_card_fields_json': '[]', 'text_case_json': 'null', 'autoprint_rules': False, 'company_name': 'Golden Eventos y Logística', 'roster_blocked': False})
    return 'kiosk_registro.html', ctx
