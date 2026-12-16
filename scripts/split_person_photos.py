"""0188 (opción B): reparto de las fotos biométricas viejas (sin espacio) en la carpeta de cada espacio. La lógica vive en `app/photo_split.py` (corre sola cada
día en el Job de ops, antes de la purga biométrica); este script la corre a mano. Se puede repetir sin riesgo.

    python scripts/split_person_photos.py --dry-run     # solo cuenta
    python scripts/split_person_photos.py               # copia y borra
También: `python -m app.ops_runner split-photos` (SPLIT_DRY_RUN=1 para solo contar).
"""
import os
import sys

if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    from dotenv import load_dotenv
    load_dotenv()

from app.photo_split import SUFFIXES, _legacy_groups, _targets, split  # noqa: E402,F401  (se reexportan: pruebas y uso a mano)


def main() -> int:
    from app.database import SessionLocal
    dry = "--dry-run" in sys.argv
    with SessionLocal() as db:
        r = split(db, dry_run=dry)
    print(r)
    return 1 if r["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
