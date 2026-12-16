"""Auditoría de la opción B (0188, 15-dic-2026): CADA EVENTO TIENE SU PROPIA BASE DE PERSONAS (solo se comparte en un super evento).

Esta prueba lee el código de `app/` (sin base de datos, por AST) y falla si aparece un acceso a `users` que pueda mezclar las personas de varios eventos:
  * `….query(User…)`  (también `query(User.id, …)`)
  * `db.get(User, …)` (la llave ahora es (id, tenant_id, space_key): con dos columnas ni siquiera funciona)
  * `User(…)`         (una persona nueva sin espacio)
  * `….join(User, …)` / `outerjoin(User, …)` con una condición que no sea la de 3 columnas (`person_space.join_on(Hija)` o una que nombre `space_key`)

Regla (razonable, no frágil): se acepta si la FUNCIÓN que lo contiene menciona el espacio (`space_key`, `person_space` o `space_of`); para un JOIN, la propia
condición debe nombrarlo. Lo normal es usar `person_space.users_q(db, event)`, `person_space.get(db, event, uid)`, `person_space.new_user(event, …)` y
`person_space.join_on(Hija)`.

Excepciones (lista permitida, a propósito: tocan TODAS las bases del cliente):
  * `app/person_space.py`, `app/person_space_core.py`: la propia capa de espacios.
  * `app/models.py`: definiciones de los modelos.
  * `app/privacy.py › erase_person`: supresión / revocación (Ley 1581) aplica a todos los espacios del cliente.
  * `app/ops_runner.py`: barridos globales del Job de operaciones (purga, menores, exportación de datos de una persona por habeas data).
  * Las migraciones (`alembic/`) y los `scripts/` quedan fuera: solo se revisa `app/`.
  * Cualquier otro acceso global INTENCIONAL se marca en la misma línea (o en la línea anterior) con el comentario `# espacio: global (motivo)`.
    Usarlo solo cuando de verdad haya que mirar todas las bases del cliente (privacidad, CRM de contactos, etc.) y con el motivo escrito.
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "app"
MARKER = "espacio: global"
SPACE_WORDS = ("space_key", "person_space", "space_of")

ALLOWED_FILES = {
    "app/person_space.py",
    "app/person_space_core.py",
    "app/models.py",
    "app/ops_runner.py",
}
ALLOWED_FUNCTIONS = {
    ("app/privacy.py", "erase_person"),
}


def _is_user(node) -> bool:
    return (isinstance(node, ast.Name) and node.id == "User") or (
        isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "User")


def _kind(call: ast.Call):
    f, a0 = call.func, (call.args[0] if call.args else None)
    if isinstance(f, ast.Name) and f.id == "User":
        return "User(...)"
    if not isinstance(f, ast.Attribute) or a0 is None:
        return None
    if f.attr == "query" and _is_user(a0):
        return "query(User)"
    if f.attr == "get" and isinstance(a0, ast.Name) and a0.id == "User":
        return "db.get(User, ...)"
    if f.attr in ("join", "outerjoin") and isinstance(a0, ast.Name) and a0.id == "User":
        return "join(User, ...)"
    return None


def scan_source(src: str, rel: str) -> list:
    """Hallazgos («archivo:línea tipo en función») de un archivo. Pura: se prueba también con un texto inventado."""
    if rel in ALLOWED_FILES:
        return []
    tree = ast.parse(src)
    lines = src.splitlines()
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def owner(node):
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
        return None

    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kind = _kind(node)
        if kind is None:
            continue
        fn = owner(node)
        name = fn.name if fn else "<módulo>"
        if (rel, name) in ALLOWED_FUNCTIONS:
            continue
        span = lines[max(node.lineno - 2, 0):node.end_lineno]
        if any(MARKER in ln for ln in span):
            continue
        if kind == "join(User, ...)":
            seg = ast.get_source_segment(src, node) or ""
            ok = "space_key" in seg or "join_on" in seg
        else:
            body = "\n".join(lines[(fn.lineno - 1 if fn else 0):(fn.end_lineno if fn else len(lines))])
            ok = any(w in body for w in SPACE_WORDS)
        if not ok:
            out.append(f"{rel}:{node.lineno} {kind} en {name}")
    return out


def test_scanner_catches_cross_space_access():
    """La auditoría no es de adorno: detecta los patrones prohibidos y deja pasar los buenos."""
    bad = (
        "def a(db, event):\n    return db.query(User).filter(User.tenant_id == event.tenant_id).all()\n"
        "def b(db, t, uid):\n    return db.get(User, (uid, t))\n"
        "def c(t):\n    return User(id='1', tenant_id=t)\n"
        "def d(db):\n    return db.query(EventAttendee, User).join(User, (User.id == EventAttendee.user_id) & (User.tenant_id == EventAttendee.tenant_id)).all()\n"
    )
    found = scan_source(bad, "app/zz_fake.py")
    assert sorted(f.split(" ", 1)[1] for f in found) == sorted(["query(User) en a", "db.get(User, ...) en b", "User(...) en c", "join(User, ...) en d"])
    good = (
        "def a(db, event):\n    return person_space.users_q(db, event).filter(User.id == '1').first()\n"
        "def b(db, event, ids):\n    return db.query(User).filter(User.tenant_id == event.tenant_id, User.space_key == person_space.space_of(event)).all()\n"
        "def c(db, event):\n    return db.query(EventAttendee, User).join(User, person_space.join_on(EventAttendee)).all()\n"
        "def d(db, t):\n    return db.query(User).filter(User.tenant_id == t).count()  # espacio: global (prueba)\n"
    )
    assert scan_source(good, "app/zz_fake.py") == []
    assert scan_source(bad, "app/person_space.py") == []


def test_no_cross_space_person_access_in_app():
    findings = []
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        findings += scan_source(path.read_text(encoding="utf-8"), rel)
    assert not findings, ("Acceso a personas sin espacio (opción B): usar person_space.users_q/get/new_user/join_on, o marcar `# espacio: global (motivo)` "
                          "si de verdad debe mirar todas las bases del cliente:\n  " + "\n  ".join(findings))
