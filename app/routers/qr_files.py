"""Archivo que abre un QR de la escarapela (15-dic-2026). Público y sin login: el token de 128 bits es la única llave; no hay listado ni índice.
La subida la hace el diseñador (`POST /api/events/{id}/badge-template/upload-qr-file`, en badges.py); aquí solo se SIRVE. Endpoints `def` (acceso a almacenamiento síncrono)."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app import qr_file_core
from app.storage import get_storage, qr_file_key

router = APIRouter()


@router.get("/archivo/{token}/{filename}", include_in_schema=False)
def public_qr_file(token: str, filename: str) -> Response:
    parsed = qr_file_core.parse_public(token, filename)
    if parsed is None:
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    tok, ext = parsed
    media, inline = qr_file_core.FILE_TYPES[ext]
    resp = get_storage().response(qr_file_key(tok, ext), filename=None if inline else qr_file_core.clean_filename(filename, ext), media_type=media,
                                  headers={"X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer", "Cache-Control": "public, max-age=300"})
    return resp
