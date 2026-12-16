"""0188 (opción B, 15-dic-2026): separa las fotos biométricas VIEJAS (sin espacio: `<prefijo>/<cliente>/known_people/<cédula>.jpg`, y su `.pending.jpg` /
`.selfie.jpg`) en la carpeta de cada espacio que las usa (`known_people/<espacio>/<cédula>…`, ver app/storage.photo_key).

Por cada cédula con foto vieja:
  * destinos = las filas de esa cédula en el cliente que tienen algo biométrico (vector, constancia u hora de captura) + la fila «hogar» (misma regla de la
    migración 0188: el espacio con aceptación vigente y, entre esos, el del evento más reciente; sin aceptación, el del evento más reciente; sin eventos, 'x');
  * se COPIA cada imagen vieja a cada destino donde aún no exista (no pisa nada: idempotente; las bytes van tal cual, cifradas igual);
  * cuando todos los destinos tienen su copia, se BORRAN las viejas (las versiones no vigentes las borra la regla de ciclo de vida del bucket);
  * una cédula sin ninguna fila en el cliente ya no justifica su foto: se borra la vieja (misma regla de app/enroll.delete_photos con legacy=True).
Solo conteos en la salida y en los logs: nunca cédulas ni rutas (la ruta lleva la cédula). Se puede repetir sin riesgo.

    python scripts/split_person_photos.py --dry-run     # solo cuenta
    python scripts/split_person_photos.py               # copia y borra
También: `python -m app.ops_runner split-photos` (SPLIT_DRY_RUN=1 para solo contar).
"""
import logging
import os
import sys
from typing import Dict, List, Optional

if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    from dotenv import load_dotenv
    load_dotenv()

from sqlalchemy import text  # noqa: E402

log = logging.getLogger("golden.split_photos")
SUFFIXES = (".pending.jpg", ".selfie.jpg", ".jpg")          # el orden importa: los sufijos largos primero


def _legacy_groups(keys: List[str], folder: str) -> Dict[str, Dict[str, str]]:
    """{cédula: {sufijo: clave}} de las fotos viejas: archivos DIRECTAMENTE en `known_people/` (las carpetas de los espacios se ignoran)."""
    out: Dict[str, Dict[str, str]] = {}
    lead = folder + "/"
    for key in keys:
        if not key.startswith(lead):
            continue
        name = key[len(lead):]
        if "/" in name:
            continue
        for suf in SUFFIXES:
            if name.endswith(suf) and len(name) > len(suf):
                out.setdefault(name[: -len(suf)], {})[suf] = key
                break
    return out


_HOME_SQL = """
WITH acc AS (
  SELECT DISTINCT {space_e} AS sk FROM (
    SELECT DISTINCT ON (event_id) event_id, reason, accepted_biometric, confirmed_adult FROM audit_consent_logs
    WHERE tenant_id = :t AND user_id = :u ORDER BY event_id, consent_timestamp_utc DESC, id DESC) l
  JOIN events e ON e.id = l.event_id
  WHERE l.reason = 'consent' AND l.accepted_biometric AND l.confirmed_adult),
last AS (
  SELECT space_key AS sk, max(event_id) AS ev FROM ({children}) c GROUP BY space_key)
SELECT u.space_key FROM users u LEFT JOIN last ON last.sk = u.space_key
WHERE u.tenant_id = :t AND u.id = :u
ORDER BY (u.space_key IN (SELECT sk FROM acc)) DESC, last.ev DESC NULLS LAST, (u.space_key = 'x') ASC, u.space_key
LIMIT 1"""


def _targets(db, tenant: str, uid: str) -> Optional[List[str]]:
    """Espacios que deben tener la foto (filas con algo biométrico + la fila hogar); None si la cédula ya no tiene ninguna fila en el cliente."""
    from app.person_space import CHILD_TABLES, SPACE_SQL
    rows = db.execute(text("""SELECT space_key, (face_encoding IS NOT NULL OR biometric_consent_at IS NOT NULL OR face_captured_at IS NOT NULL)
                              FROM users WHERE tenant_id = :t AND id = :u"""), {"t": tenant, "u": uid}).all()
    if not rows:
        return None
    out = {sk for sk, bio in rows if bio}
    children = " UNION ALL ".join(f"SELECT space_key, event_id FROM {t} WHERE tenant_id = :t AND user_id = :u AND event_id IS NOT NULL" for t in CHILD_TABLES)
    home = db.execute(text(_HOME_SQL.format(space_e=SPACE_SQL("e"), children=children)), {"t": tenant, "u": uid}).scalar()  # nosec B608 - SQL armado con piezas fijas del código
    if home:
        out.add(home)
    return sorted(out)


def split(db, dry_run: bool = False) -> dict:
    """Separa las fotos viejas de TODOS los clientes (ver el encabezado). Devuelve solo conteos."""
    from app.storage import get_storage, key_of, photo_key
    st = get_storage()
    prefix = os.getenv("BIOMETRIC_KEY_PREFIX", "")
    total = {"cedulas": 0, "copied": 0, "legacy_deleted": 0, "orphans_deleted": 0, "incomplete": 0, "errors": 0, "dry_run": bool(dry_run)}
    tenants = [r[0] for r in db.execute(text("SELECT id FROM tenants ORDER BY id"))]
    for tenant in tenants:
        folder = key_of(prefix, tenant, "known_people")
        try:
            groups = _legacy_groups(st.list(folder), folder)
        except Exception:  # noqa: BLE001
            total["errors"] += 1
            log.error("separación de fotos: no se pudo listar un cliente", exc_info=True)
            continue
        for uid, files in groups.items():
            total["cedulas"] += 1
            try:
                spaces = _targets(db, tenant, uid)
                if spaces is None:                                  # ya no existe en el cliente: la foto vieja sobra
                    if not dry_run:
                        for key in files.values():
                            st.delete(key)
                    total["orphans_deleted"] += 1
                    continue
                complete = True
                for sk in spaces:
                    base = photo_key(tenant, uid, sk)
                    for suf, src in files.items():
                        dst = base[: -len(".jpg")] + suf
                        if st.exists(dst):
                            continue
                        if dry_run:
                            total["copied"] += 1
                            complete = False
                            continue
                        st.put(dst, st.get(src))
                        total["copied"] += 1
                        if not st.exists(dst):
                            complete = False
                if complete and not dry_run:
                    for key in files.values():
                        st.delete(key)
                    total["legacy_deleted"] += 1
                elif not complete and not dry_run:
                    total["incomplete"] += 1
            except Exception:  # noqa: BLE001 — se sigue con las demás; se puede repetir
                total["errors"] += 1
                log.error("separación de fotos: falló una cédula (se puede repetir)", exc_info=True)
    log.info("separación de fotos: %s", total)
    return total


def main() -> int:
    from app.database import SessionLocal
    dry = "--dry-run" in sys.argv
    with SessionLocal() as db:
        r = split(db, dry_run=dry)
    print(r)
    return 1 if r["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
