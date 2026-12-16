"""0188 (opción B, 15-dic-2026): reparto de las fotos biométricas VIEJAS (sin espacio: `<prefijo>/<cliente>/known_people/<cédula>.jpg`, y su `.pending.jpg` /
`.selfie.jpg`) en la carpeta de cada espacio que las usa (`known_people/<espacio>/<cédula>…`, ver app/storage.photo_key).

Por cada cédula con foto vieja:
  * destinos = las filas de esa cédula en el cliente con ROSTRO PROPIO (vector o constancia; la fila «hogar» de la migración solo si lo conserva) o, si la
    cédula tiene UNA sola fila, esa (la persona de siempre: p. ej. su foto cargada espera la aceptación). Misma regla de `enroll.legacy_allowed`;
  * se COPIA cada imagen vieja a cada destino donde aún no exista (no pisa nada: idempotente; las bytes van tal cual, cifradas igual);
  * cuando todos los destinos tienen su copia, se BORRAN las viejas (las versiones no vigentes las borra la regla de ciclo de vida del bucket);
  * sin ningún destino (la cédula ya no existe en el cliente, o ninguna fila suya tiene rostro propio) la foto vieja sobra: se borra.
Corre SOLA cada día en el Job de ops, como primer paso de la purga biométrica (`ops_runner.purge`), y a mano con `python -m app.ops_runner split-photos`
o `python scripts/split_person_photos.py [--dry-run]`. Solo lista los archivos sueltos de `known_people/` (no baja a las carpetas de los espacios): sin fotos
viejas cuesta una lista por cliente. Solo conteos en la salida y en los logs: nunca cédulas ni rutas (la ruta lleva la cédula).
"""
import logging
import os
from typing import Dict, List, Optional

from sqlalchemy import text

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


def _targets(db, tenant: str, uid: str) -> Optional[List[str]]:
    """Espacios que deben tener la foto (filas con rostro propio + la fila hogar si tiene rostro propio o es la única fila); None si la cédula ya no tiene
    ninguna fila en el cliente; [] si ninguna fila puede usarla (la vieja sobra)."""
    rows = db.execute(text("""SELECT space_key, (face_encoding IS NOT NULL OR biometric_consent_at IS NOT NULL)
                              FROM users WHERE tenant_id = :t AND id = :u"""), {"t": tenant, "u": uid}).all()
    if not rows:
        return None
    if len(rows) == 1:
        return [rows[0][0]]                                   # la única fila de la cédula: la persona de siempre (su foto puede estar esperando la aceptación)
    # C1 (16-dic-2026): con varias filas, solo las que tienen rostro propio. La fila hogar de la migración ya conserva su rostro si tenía aceptación (o
    # pre-cálculo autorizado): si no lo tiene, no hereda la foto (antes se le copiaba siempre).
    return sorted(sk for sk, bio in rows if bio)


def split(db, dry_run: bool = False) -> dict:
    """Separa las fotos viejas de TODOS los clientes (ver el encabezado). Devuelve solo conteos."""
    from app.storage import get_storage, key_of, list_shallow, photo_key
    st = get_storage()
    prefix = os.getenv("BIOMETRIC_KEY_PREFIX", "")
    total = {"cedulas": 0, "copied": 0, "legacy_deleted": 0, "orphans_deleted": 0, "incomplete": 0, "errors": 0, "dry_run": bool(dry_run)}
    tenants = [r[0] for r in db.execute(text("SELECT id FROM tenants ORDER BY id"))]
    for tenant in tenants:
        folder = key_of(prefix, tenant, "known_people")
        try:
            groups = _legacy_groups(list_shallow(st, folder), folder)          # solo los archivos sueltos (las carpetas de los espacios no se recorren)
        except Exception as exc:  # noqa: BLE001
            total["errors"] += 1
            log.error("separación de fotos: no se pudo listar un cliente (%s)", type(exc).__name__)
            continue
        for uid, files in groups.items():
            total["cedulas"] += 1
            try:
                spaces = _targets(db, tenant, uid)
                if not spaces:                                      # ya no existe en el cliente, o ninguna fila suya puede usarla: la foto vieja sobra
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
            except Exception as exc:  # noqa: BLE001 — se sigue con las demás; se puede repetir
                total["errors"] += 1
                log.error("separación de fotos: falló una cédula (%s; se puede repetir)", type(exc).__name__)          # sin traza: la ruta lleva la cédula
    log.info("separación de fotos: %s", total)
    return total
