"""15-dic-2026 (agente C): coordinador puede configurar todo el evento, estado del evento desde el kiosco, diseño de Parámetros y cambio de cédula con historial de zonas/inventario.

Las pruebas «puras» (sin base) corren con `python3 -m pytest --noconftest tests/test_cambios_15_dic_c.py -k pure`; las que usan `client`/`factory` corren en CI."""
import ast
import glob
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------------------------------------------ 1) permisos: auditoría de rutas por rol mínimo
# Rutas DEL EVENTO que a propósito exigen más que coordinador (todo lo demás del evento lo puede hacer un coordinador). Motivo de cada una en la respuesta de la sesión y en el CHANGELOG.
RESTRICTED_EVENT_ROUTES = {
    ("DELETE", "/users/{user_id}/logs"): "borrado definitivo del histórico de accesos (super_admin)",
    ("DELETE", "/events/{event_id}/areas/{area_id}"): "borrado definitivo (super_admin, solo archivado)",
    ("DELETE", "/events/{event_id}/inventory/{item_id}"): "borrado definitivo (super_admin)",
    ("PUT", "/events/{event_id}/precalculo-autorizado"): "declaración legal con anexo firmado e indemnidad (super_admin)",
    ("GET", "/events/{event_id}/delivery"): "entrega al cliente / facturación (comercial)",
    ("POST", "/events/{event_id}/delivery/link"): "entrega al cliente / facturación (comercial)",
    ("POST", "/events/{event_id}/delivery/send-email"): "entrega al cliente / facturación (comercial)",
    ("DELETE", "/events/{event_id}/documents/{doc_id}"): "borrado definitivo (super_admin)",
    ("DELETE", "/events/{event_id}/expenses/{expense_id}"): "borrado definitivo (super_admin)",
    ("GET", "/events/{event_id}/local-backups"): "respaldos del servidor local (super_admin)",
    ("GET", "/events/{event_id}/local-backups/download"): "respaldos del servidor local (super_admin)",
    ("POST", "/events/{event_id}/staff-users/assign-existing"): "asignar personal existente (comercial)",
    ("DELETE", "/events/{event_id}"): "borrado definitivo del evento (super_admin)",
    ("POST", "/events/{event_id}/archive"): "archivar el evento (admin)",
    ("POST", "/events/{event_id}/restore"): "restaurar el evento (admin)",
    ("POST", "/events/{event_id}/restore-data"): "reabrir la base archivada (super_admin)",
    ("GET", "/events/{event_id}/revert-to-created"): "devolver a Creado con datos (admin)",
    ("POST", "/events/{event_id}/revert-to-created"): "devolver a Creado con datos (admin)",
    ("GET", "/events/{event_id}/status-changes"): "bitácora de estados (admin)",
    ("POST", "/events/{event_id}/forms/{form_id}/payments/{payment_id}/refund"): "reembolsos: sale dinero (admin)",
    ("POST", "/events/{event_id}/forms/{form_id}/payments/{payment_id}/refunds/{refund_id}/{action}"): "reembolsos: sale dinero (admin)",
    ("GET", "/events/{event_id}/forms/{form_id}/export"): "exportar formulario entre entornos (admin)",
    ("POST", "/events/{event_id}/forms-import/preview"): "importar formulario entre entornos (admin)",
    ("POST", "/events/{event_id}/forms-import"): "importar formulario entre entornos (admin)",
    ("DELETE", "/events/{event_id}/forms/{form_id}"): "borrado definitivo (super_admin)",
    ("DELETE", "/events/{event_id}/form-templates/{template_id}"): "borrado definitivo (super_admin)",
    ("POST", "/events/{event_id}/biometrics/purge"): "borrado irreversible de rostros (admin)",
    ("DELETE", "/events/{event_id}/users/{user_id}/biometrics"): "borrado irreversible de rostros (admin)",
    ("GET", "/events/{event_id}/public-link"): "nombre público del enlace: evita suplantaciones (comercial)",
    ("PUT", "/events/{event_id}/public-link"): "nombre público del enlace: evita suplantaciones (comercial)",
}
_LEVEL = {"cliente": 0, "digitador": 1, "coordinador": 2, "comercial": 3, "admin": 4, "super_admin": 5}


def _role_of(node, env):
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.Call):
        f = ast.unparse(node.func)
        if f in ("require_role", "require_platform_role", "require_role_or_any", "require_role_or_client"):
            try:
                return ast.literal_eval(node.args[0])
            except Exception:
                return None
        if f == "require_role_excluding":
            try:
                return ast.literal_eval(node.args[0])
            except Exception:
                return None
    return None


def _event_routes_min_level():
    """{(MÉTODO, ruta): nivel mínimo} de las rutas de /events/{event_id}… y /users/{user_id}… según el rol que piden sus Depends (resuelve las constantes del módulo)."""
    out = {}
    for fn in sorted(glob.glob(os.path.join(ROOT, "app", "routers", "*.py"))):
        tree = ast.parse(open(fn, encoding="utf-8").read())
        env = {}
        for n in tree.body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                r = _role_of(n.value, env)
                if r:
                    env[n.targets[0].id] = r
        for n in ast.walk(tree):
            if not isinstance(n, ast.FunctionDef):
                continue
            for d in n.decorator_list:
                if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ("get", "post", "put", "patch", "delete") and d.args):
                    continue
                path = ast.literal_eval(d.args[0])
                if "{event_id}" not in path and not path.startswith("/users/{user_id}"):
                    continue
                if os.path.basename(fn) in ("accounting.py", "almacen.py", "gastos_eventos.py", "crm.py"):
                    continue          # módulos de plataforma/contabilidad/almacén: no son «Parámetros del evento»
                levels = []
                for a in ast.walk(n.args):
                    if isinstance(a, ast.Call) and ast.unparse(a.func) == "Depends" and a.args:
                        r = _role_of(a.args[0], env)
                        if r in _LEVEL:
                            levels.append(_LEVEL[r])
                out[(d.func.attr.upper(), path)] = max(levels) if levels else 0
    return out


def test_pure_event_routes_above_coordinator_are_exactly_the_restricted_list():
    above = {k for k, lvl in _event_routes_min_level().items() if lvl > _LEVEL["coordinador"]}
    unexpected = sorted(above - set(RESTRICTED_EVENT_ROUTES))
    assert not unexpected, f"Rutas del evento que exigen más que coordinador y no están justificadas en RESTRICTED_EVENT_ROUTES: {unexpected}"
    stale = sorted(k for k in RESTRICTED_EVENT_ROUTES if k not in _event_routes_min_level() or _event_routes_min_level()[k] <= _LEVEL["coordinador"])
    assert not stale, f"Quedaron en la lista rutas que ya no están restringidas (quitarlas): {stale}"


def test_pure_reprint_mode_is_coordinator_configuration():
    src = _read("app", "routers", "reprint.py")
    head = src.split("def set_mode(")[1].split(":\n", 1)[0]
    assert "Depends(DECIDER)" in head and "Depends(ADMIN)" not in head
    assert "can_change_reprint = staff_role in ['coordinador', 'admin', 'super_admin']" in _read("templates", "kiosk_parametros.html")


# ------------------------------------------------------------------------------------------------ 2) estado del evento en la franja del kiosco
def test_pure_event_status_bar_is_shared_partial_and_static_js():
    side = _read("templates", "_sidebar.html")
    assert '{% include "_event_status_bar.html" %}' in side
    part = _read("templates", "_event_status_bar.html")
    assert "js/event-status-bar.js" in part and "url_for('static'" in part
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", part), "el parcial no lleva <script> en línea"
    js = _read("static", "js", "event-status-bar.js")
    for needle in ("confirmStatusChange", "gwApiError", "showToast", "method: 'PATCH'", "navigator.onLine", "revertEventToCreated"):
        assert needle in js, needle
    assert "alert(" not in js and "confirm(" not in js.replace("confirmStatusChange", "")
    css = _read("static", "css", "design-system.css")
    block = css[css.index("Estado del evento en la franja de arriba"):]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", block), "sin colores sueltos"


# ------------------------------------------------------------------------------------------------ 3) Parámetros: columna de secciones ocultable y tabla de campos
def test_pure_params_layout_assets():
    js = _read("static", "js", "params-layout.js")
    assert "localStorage" in js and "try {" in js and "gw-tabs--rail" in js and "data-gw-fieldscroll" in js and "data-label" in js
    tpl = _read("templates", "kiosk_parametros.html")
    assert "js/params-layout.js" in tpl and "data-gw-fieldscroll" in tpl
    css = _read("static", "css", "parametros.css")
    block = css[css.index("Parámetros · diseño (15-dic-2026"):]
    assert "position: sticky; top: 0" in block and "left: 0" in block and "max-height" in block and "@media (max-width: 640px)" in block
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", block), "sin colores sueltos"


# ------------------------------------------------------------------------------------------------ 4) cambio de cédula: todas las tablas con llave foránea a users siguen a la persona
def test_pure_cedula_change_covers_every_table_with_fk_to_users():
    """Toda tabla con llave foránea a `users` tiene `event_id`: así `event_person.move_person_rows` (que recorre las tablas con user_id + event_id) las reapunta y borrar el User viejo no falla con ForeignKeyViolation (evento 36)."""
    pytest.importorskip("sqlalchemy")          # solo metadatos de las tablas: no necesita base, sí la librería
    from app.models import Base
    missing = []
    for table in Base.metadata.sorted_tables:
        if table.name == "users":
            continue
        if any(fk.column.table.name == "users" for fk in table.foreign_keys) and "event_id" not in table.c:
            missing.append(table.name)
    assert not missing, f"Tablas con FK a users sin columna event_id (no se reapuntan al cambiar la cédula): {missing}"


def test_cedula_change_as_coordinator_moves_zone_and_inventory_history(client, factory, db):
    from app.models import AreaMovement, EventArea, InventoryDelivery, InventoryItem
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_ced")
    ev = factory.event(status="en_proceso", coordinator=coord)
    factory.person(ev, "1000", registered=True)
    area = EventArea(event_id=ev.id, name="Zona A")
    item = InventoryItem(event_id=ev.id, name="Morral", initial_qty=10)
    db.add_all([area, item])
    db.commit()
    db.add(AreaMovement(event_id=ev.id, area_id=area.id, user_id="1000", tenant_id=ev.tenant_id, direction="in", method="manual"))
    db.add(InventoryDelivery(event_id=ev.id, item_id=item.id, batch_id="b1", user_id="1000", tenant_id=ev.tenant_id, qty=1))
    db.commit()
    login(client, "coord_ced")
    r = client.put(f"/api/users/1000/cedula?event_id={ev.id}", json={"new_id": "2000"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(AreaMovement).filter_by(user_id="2000").count() == 1 and db.query(AreaMovement).filter_by(user_id="1000").count() == 0
    assert db.query(InventoryDelivery).filter_by(user_id="2000").count() == 1


def test_cedula_that_only_exists_in_another_event_of_the_same_client_is_allowed(client, factory):
    """A) Cada evento tiene su propia base: una cédula que solo existe en OTRO evento del cliente no bloquea el cambio (la persona se une a esa cédula en este evento)."""
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_ced2")
    ev = factory.event(status="en_proceso", coordinator=coord)
    other = factory.event(status="en_proceso", coordinator=coord)
    factory.person(ev, "1000")
    factory.person(other, "3000")          # la misma empresa ya tiene a alguien con esa cédula en OTRO evento
    login(client, "coord_ced2")
    r = client.put(f"/api/users/1000/cedula?event_id={ev.id}", json={"new_id": "3000"})
    assert r.status_code == 200, r.text


def test_cedula_already_in_the_same_event_is_a_clear_409(client, factory):
    """B) Si la cédula nueva ya está en ESTE evento, sigue siendo un 409 con el motivo claro."""
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_ced3")
    ev = factory.event(status="en_proceso", coordinator=coord)
    factory.person(ev, "1000")
    factory.person(ev, "3000")
    login(client, "coord_ced3")
    r = client.put(f"/api/users/1000/cedula?event_id={ev.id}", json={"new_id": "3000"})
    assert r.status_code == 409 and "Ya hay otra persona con esa cédula en este evento" in r.json()["detail"]


def test_old_cedula_stays_in_the_other_event_when_it_changes_in_this_one(client, factory, db):
    """C) La cédula vieja sigue existiendo para el otro evento donde la persona también está."""
    from app.models import EventAttendee, User
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_ced4")
    ev = factory.event(status="en_proceso", coordinator=coord)
    other = factory.event(status="en_proceso", coordinator=coord)
    factory.person(ev, "1000")
    factory.person(other, "1000")
    login(client, "coord_ced4")
    assert client.put(f"/api/users/1000/cedula?event_id={ev.id}", json={"new_id": "2000"}).status_code == 200
    db.expire_all()
    assert db.query(User).filter_by(id="1000", tenant_id=ev.tenant_id).first() is not None
    assert db.query(EventAttendee).filter_by(event_id=other.id, user_id="1000").first() is not None
    assert db.query(EventAttendee).filter_by(event_id=ev.id, user_id="2000").first() is not None
    assert db.query(EventAttendee).filter_by(event_id=ev.id, user_id="1000").first() is None


def test_cedula_change_of_a_person_outside_the_event_is_a_404(client, factory):
    """F4: una persona que no está en la base de ESTE evento no se renombra desde aquí."""
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_ced5")
    ev = factory.event(status="en_proceso", coordinator=coord)
    other = factory.event(status="en_proceso", coordinator=coord)
    factory.person(other, "4000")
    login(client, "coord_ced5")
    r = client.put(f"/api/users/4000/cedula?event_id={ev.id}", json={"new_id": "4001"})
    assert r.status_code == 404 and "en este evento" in r.json()["detail"]


# ------------------------------------------------------------------------------------------------ 1) recorrido de rutas con un coordinador sobre un evento propio
_SKIP_FRAGMENTS = ("/accounting/", "/almacen/", "/gastos", "/node/", "/node-sync/", "/event-transfer/", "archive", "restore", "delete", "purge", "duplicate", "transfer", "export", "logout", "reset", "revert")


def test_coordinator_is_never_refused_by_role_on_own_event_routes(client, factory):
    """Recorre las rutas GET de la app que cuelgan de un evento y, con una cuenta de coordinador sobre un evento suyo, ninguna que no esté en la lista de restringidas responde «No tienes permiso»."""
    from fastapi.routing import APIRoute
    from app.main import app
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_walk")
    ev = factory.event(status="creado", coordinator=coord)
    login(client, "coord_walk")
    restricted = {p for (_m, p) in RESTRICTED_EVENT_ROUTES}
    checked = 0
    seen = [r for r in app.routes if getattr(r, "path", None)]
    for route in seen:
        if "GET" not in (getattr(route, "methods", None) or ()) or "{event_id}" not in route.path or not route.path.startswith("/api/"):
            continue
        tail = route.path[len("/api"):]
        if tail in restricted or any(f in route.path for f in _SKIP_FRAGMENTS) or "{" in route.path.replace("{event_id}", ""):
            continue
        r = client.get(route.path.replace("{event_id}", str(ev.id)))
        detail = ""
        try:
            detail = str(r.json().get("detail", ""))
        except Exception:
            pass
        assert not (r.status_code == 403 and "No tienes permiso para esta acción" in detail), f"{route.path} rechaza al coordinador por rol"
        checked += 1
    assert checked > 20, f"revisadas {checked}; rutas {len(seen)}; tipos {sorted({type(r).__name__ for r in seen})}; con event_id {sum('{event_id' in r.path for r in seen)}; ejemplo {[r.path for r in seen[:3]]}"


def test_coordinator_sets_reprint_mode_on_own_event(client, factory):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_rp")
    ev = factory.event(status="en_proceso", coordinator=coord)
    login(client, "coord_rp")
    assert client.put(f"/api/events/{ev.id}/reprint-mode", json={"disabled": True}).status_code == 200
    assert client.put(f"/api/events/{ev.id}/reprint-mode", json={"disabled": False}).status_code == 200


def test_event_status_bar_renders_on_kiosk_pages_for_coordinator(client, factory):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_bar")
    ev = factory.event(status="en_proceso", coordinator=coord)
    login(client, "coord_bar")
    page = client.get(f"/kiosk/{ev.id}/parametros").text
    assert "js/event-status-bar.js" in page and f'data-event-id="{ev.id}"' in page and 'data-status="en_proceso"' in page
