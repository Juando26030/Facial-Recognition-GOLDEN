"""15-dic-2026 (parte D): (1) Zonas e Inventario no operan con personas «No registradas»; (2) cada evento con su propia base (cédula repetida en otro evento no bloquea ni se mezcla).
Pruebas puras (sin base): reglas de decisión y que el código mantenga lo acordado."""
import re

from app import event_person as ep


def _read(path):
    return open(path, encoding="utf-8").read()


# --- 1. no entregar / no pasar a no registrados -----------------------------------------------------------------------------------------------------------------------
def test_no_registrado_se_bloquea():
    assert ep.blocks_unregistered("123456", False) is True
    assert ep.blocks_unregistered("123456", True) is False


def test_persona_prueba_siempre_puede_probarse():
    assert ep.blocks_unregistered("PRUEBA", False) is False
    assert ep.blocks_unregistered(" prueba ", False) is False


def test_servidor_exige_registro_en_zonas_e_inventario():
    src = _read("app/routers/areas_inventory.py")
    assert "NOT_REGISTERED_MSG" in src and "regístrala primero" in src
    movement = src[src.index("def _apply_movement"):src.index("@router.post(\"/events/{event_id}/areas/{area_id}/movement\")")]
    assert movement.index("require_registered(db, event, user)") < movement.index("db.add(AreaMovement(")          # antes de crear el movimiento
    assert movement.index('if direction == "in":') < movement.index("require_registered(db, event, user)") < movement.index("cat_restrict.problem")
    deliver = src[src.index("def deliver("):src.index("@router.get(\"/events/{event_id}/inventory/deliveries\")")]
    assert deliver.index("require_registered(db, event, user)") < deliver.index("db.add(InventoryDelivery(")          # antes de entregar
    assert "status_code=409" in src[src.index("def require_registered"):src.index("def require_registered") + 400]


def test_entrega_asignada_ya_exigia_registro():
    assert "NOT_REGISTERED" in _read("app/inv_assign.py") and "is_registered" in _read("app/inv_assign.py")


def test_pantallas_no_ofrecen_continuar():
    card = _read("static/js/person-card.js")
    assert "canOperate" in card and "PRUEBA" in card
    areas = _read("static/js/areas.js")
    assert "notRegistered(" in areas and "canOperate" in areas          # también sin red (la copia local sabe el estado)
    inv = _read("static/js/inventario.js")
    assert "canOperate" in inv and "const action = !canOp ? ''" in inv          # sin botón «Entregar»
    assert re.search(r"deliver\(\)[^\n]*\n[^\n]*canOperate", inv) or "canOperate(users.find" in inv          # y deliver() lo vuelve a comprobar (escaneo automático)


# --- 2. cada evento con su propia base --------------------------------------------------------------------------------------------------------------------------------
def test_cedula_nueva_existe_en_este_evento_se_rechaza():
    plan = ep.plan_cedula_change(in_scope_new=True, elsewhere=False, target_exists=True)
    assert plan["action"] == "reject"
    assert ep.plan_cedula_change(in_scope_new=True, elsewhere=True, target_exists=False)["action"] == "reject"


def test_cedula_nueva_solo_existe_en_otro_evento_no_bloquea():
    plan = ep.plan_cedula_change(in_scope_new=False, elsewhere=False, target_exists=True)
    assert plan["action"] == "rename_all" and plan["create_target"] is False and plan["delete_old"] is True
    assert plan["copy_biometrics"] is False          # se une a una persona que ya existía: no se le copia el rostro de otra


def test_persona_vieja_en_otros_eventos_no_se_renombra_para_todos():
    plan = ep.plan_cedula_change(in_scope_new=False, elsewhere=True, target_exists=False)
    assert plan["action"] == "move_event_only" and plan["scope"] == "event"
    assert plan["delete_old"] is False                  # la cédula vieja sigue viva en los demás eventos
    assert plan["create_target"] is True
    assert plan["copy_biometrics"] is False             # la nueva nace sin rostro ni consentimiento heredado
    assert ep.plan_cedula_change(in_scope_new=False, elsewhere=True, target_exists=True)["create_target"] is False


def test_persona_solo_aqui_se_muda_completa_como_siempre():
    plan = ep.plan_cedula_change(in_scope_new=False, elsewhere=False, target_exists=False)
    assert plan == {"action": "rename_all", "create_target": True, "copy_biometrics": True, "delete_old": True, "scope": "tenant"}


def test_campos_distintos_solo_nombres_no_valores():
    got = ep.different_fields({"first_name": "Ana", "email": "a@x.co", "phone": "1"}, {"first_name": "Ana", "email": "b@x.co", "phone": " ", "last_name": "Ruiz"}, ("first_name", "last_name", "email", "phone"))
    assert got == ["last_name", "email"]          # el teléfono tecleado en blanco no cuenta; nunca se devuelve el valor


def test_el_consentimiento_nunca_se_reescribe():
    assert "audit_consent_logs" in ep.NEVER_REWRITE


def test_endpoint_cedula_usa_la_regla_por_evento():
    src = _read("app/routers/api.py")
    body = src[src.index("def update_user_cedula"):src.index("def delete_user_logs")]
    assert "Ya existe otra persona con esa cédula en este cliente" not in body
    assert "plan_cedula_change" in body and "move_person_rows" in body and "Ya hay otra persona con esa cédula en este evento" in body
    assert "is_suppressed" in body                      # supresión (Ley 1581) también al corregir la cédula
    assert "face_encoding=user.face_encoding" not in body          # el rostro solo se copia cuando la persona vivía únicamente aquí (copy_biometrics)


def test_el_modelo_tiene_las_tablas_de_persona_que_se_mueven():
    src = _read("app/event_person.py")
    assert 'Base.metadata.sorted_tables' in src and '"user_id" in t.c and "event_id" in t.c' in src
