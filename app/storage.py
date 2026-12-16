"""Almacenamiento de archivos (fotos, adjuntos, archivos de formularios, informes, logos, firmas) detrás de UNA interfaz.

Hoy: carpeta local (`STORAGE_LOCAL_DIR`, por defecto `data`). Después (Cloud Run): Cloud Storage, cambiando solo `STORAGE_BACKEND` y
agregando la clase `GcsStorage` con los mismos métodos — el resto del código nunca toca el sistema de archivos directamente.

Una CLAVE es una ruta relativa con «/» (por ejemplo `acme/known_people/1001.jpg`). Los valores viejos guardados en la base como
`data/acme/...` se aceptan igual (se les quita el prefijo `data/`), así que no hace falta migrar nada.

`response()` devuelve la respuesta HTTP que sirve el archivo: en local lo lee del disco; con Cloud Storage lo transmite por la app en
trozos (sin URLs firmadas: no piden el permiso de firmar a la cuenta de servicio, y fotos/firmas se sirven descifradas por la app de
todos modos). Las rutas que lo usan no notan la diferencia.

Cloud Storage: `STORAGE_BACKEND=gcs`, `GCS_BUCKET` y, opcional, `GCS_PREFIX` (carpeta dentro del bucket). Credenciales: las de la
cuenta de servicio del servicio de Cloud Run (nunca una llave en archivo)."""
import mimetypes
from datetime import timedelta
import os
import shutil
from typing import Iterable, List, Optional, Protocol
from urllib.parse import quote

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...
    def delete_all_versions(self, key: str) -> int: ...      # borra también las versiones NO vigentes (bucket con versionado); devuelve cuántas quedaron sin poder borrarse
    def move(self, src: str, dst: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def list(self, prefix: str) -> List[str]: ...
    def response(self, key: str, filename: Optional[str] = None, media_type: Optional[str] = None, headers: Optional[dict] = None) -> Response: ...
    def ping(self) -> None: ...


def normalize_key(key: str) -> str:
    """Clave limpia: sin `data/` delante (valores viejos), sin «..», sin barras iniciales ni rutas absolutas."""
    key = (key or "").replace("\\", "/").lstrip("/")
    if key.startswith("data/"):
        key = key[5:]
    parts = [p for p in key.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or (parts and ":" in parts[0]):
        raise ValueError("clave de almacenamiento inválida")
    return "/".join(parts)


def key_of(*parts: object) -> str:
    """Arma una clave a partir de trozos (tenant, carpeta, archivo...)."""
    return normalize_key("/".join(str(p) for p in parts))


class LocalStorage:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)

    def _path(self, key: str) -> str:
        path = os.path.abspath(os.path.join(self.root, normalize_key(key)))
        if os.path.commonpath([path, self.root]) != self.root:
            raise ValueError("clave de almacenamiento inválida")
        return path

    def put(self, key: str, data: bytes) -> str:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)                       # nunca queda un archivo a medio escribir
        return normalize_key(key)

    def get(self, key: str) -> bytes:
        with open(self._path(key), "rb") as fh:
            return fh.read()

    def exists(self, key: str) -> bool:
        try:
            return os.path.isfile(self._path(key))
        except ValueError:
            return False

    def delete(self, key: str) -> None:
        try:
            os.remove(self._path(key))
        except FileNotFoundError:
            pass

    def delete_all_versions(self, key: str) -> int:      # disco local: no hay versiones
        self.delete(key)
        return 0

    def move(self, src: str, dst: str) -> None:
        target = self._path(dst)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.replace(self._path(src), target)

    def delete_prefix(self, prefix: str) -> None:
        shutil.rmtree(self._path(prefix), ignore_errors=True)

    def list_files(self, prefix: str) -> List[str]:
        """Solo los archivos DIRECTAMENTE en la carpeta (sin bajar a subcarpetas)."""
        base = self._path(prefix)
        try:
            names = sorted(n for n in os.listdir(base) if os.path.isfile(os.path.join(base, n)) and not n.endswith(".part"))
        except (FileNotFoundError, NotADirectoryError):
            return []
        return [normalize_key(os.path.relpath(os.path.join(base, n), self.root)) for n in names]

    def list_times(self, prefix: str) -> List[tuple]:
        """[(clave, hora UTC de la última modificación)] de todo lo que hay bajo la carpeta (recursivo)."""
        from datetime import datetime, timezone
        out = []
        for key in self.list(prefix):
            try:
                out.append((key, datetime.fromtimestamp(os.path.getmtime(self._path(key)), tz=timezone.utc).replace(tzinfo=None)))
            except OSError:
                continue
        return out

    def list(self, prefix: str) -> List[str]:
        base = self._path(prefix)
        out: List[str] = []
        for folder, _, files in os.walk(base):
            for name in files:
                if not name.endswith(".part"):
                    out.append(normalize_key(os.path.relpath(os.path.join(folder, name), self.root)))
        return sorted(out)

    def response(self, key: str, filename: Optional[str] = None, media_type: Optional[str] = None, headers: Optional[dict] = None) -> Response:
        if not self.exists(key):
            raise HTTPException(status_code=404, detail="Archivo no encontrado")
        return FileResponse(self._path(key), filename=filename, media_type=media_type or mimetypes.guess_type(key)[0], headers=headers)

    def ping(self) -> None:
        """Comprueba que se puede escribir (para /readyz)."""
        os.makedirs(self.root, exist_ok=True)
        probe = os.path.join(self.root, ".readyz")
        with open(probe, "wb") as fh:
            fh.write(b"ok")
        os.remove(probe)


class GcsStorage:
    """Mismos métodos que LocalStorage sobre un bucket de Cloud Storage (`google-cloud-storage`, importado solo si se usa)."""

    def __init__(self, bucket: str, prefix: str = "", client=None):
        from google.cloud import storage as gcs
        from google.cloud.exceptions import NotFound
        self._missing = NotFound
        self.client = client or gcs.Client()
        self.bucket = self.client.bucket(bucket)
        self.prefix = normalize_key(prefix)

    def _name(self, key: str) -> str:
        k = normalize_key(key)
        return f"{self.prefix}/{k}" if self.prefix and k else (self.prefix or k)

    def _folder(self, prefix: str) -> str:
        name = self._name(prefix)
        return f"{name}/" if name else ""        # «acme/» y no «acme»: borrar/listar acme nunca toca acme2

    def put(self, key: str, data: bytes) -> str:
        self.bucket.blob(self._name(key)).upload_from_string(data, content_type=mimetypes.guess_type(key)[0] or "application/octet-stream")
        return normalize_key(key)                # una subida a Cloud Storage es atómica: nunca queda a medias

    def get(self, key: str) -> bytes:
        try:
            return self.bucket.blob(self._name(key)).download_as_bytes()
        except self._missing:
            raise FileNotFoundError(key)

    def exists(self, key: str) -> bool:
        try:
            return self.bucket.blob(self._name(key)).exists()
        except ValueError:
            return False

    def delete(self, key: str) -> None:
        try:
            self.bucket.blob(self._name(key)).delete()
        except self._missing:
            pass

    def delete_all_versions(self, key: str) -> int:
        """Borra la versión vigente y todas las no vigentes de ESE objeto. Devuelve cuántas versiones NO se pudieron borrar (p. ej. por permisos): la supresión lo informa, no lo oculta."""
        name, failed = self._name(key), 0
        for blob in self.client.list_blobs(self.bucket, prefix=name, versions=True):
            if blob.name != name:
                continue
            try:
                blob.delete(generation=blob.generation)
            except self._missing:
                pass
            except Exception:  # noqa: BLE001 — se informa en la respuesta
                failed += 1
        return failed

    def move(self, src: str, dst: str) -> None:
        try:
            self.bucket.rename_blob(self.bucket.blob(self._name(src)), self._name(dst))
        except self._missing:
            raise FileNotFoundError(src)

    def delete_prefix(self, prefix: str) -> None:
        for blob in self.client.list_blobs(self.bucket, prefix=self._folder(prefix)):
            try:
                blob.delete()
            except self._missing:
                pass

    def list(self, prefix: str) -> List[str]:
        cut = len(self.prefix) + 1 if self.prefix else 0
        return sorted(b.name[cut:] for b in self.client.list_blobs(self.bucket, prefix=self._folder(prefix)))

    def list_times(self, prefix: str) -> List[tuple]:
        """[(clave, hora UTC de la última modificación)] de todo lo que hay bajo la carpeta (recursivo)."""
        from datetime import timezone
        cut = len(self.prefix) + 1 if self.prefix else 0
        out = []
        for b in self.client.list_blobs(self.bucket, prefix=self._folder(prefix)):
            when = getattr(b, "updated", None)
            if when is not None and when.tzinfo is not None:
                when = when.astimezone(timezone.utc).replace(tzinfo=None)
            out.append((b.name[cut:], when))
        return sorted(out, key=lambda kv: kv[0])

    def list_files(self, prefix: str) -> List[str]:
        """Solo los objetos DIRECTAMENTE bajo la carpeta (delimitador «/»: no baja a las subcarpetas)."""
        cut = len(self.prefix) + 1 if self.prefix else 0
        return sorted(b.name[cut:] for b in self.client.list_blobs(self.bucket, prefix=self._folder(prefix), delimiter="/"))

    def response(self, key: str, filename: Optional[str] = None, media_type: Optional[str] = None, headers: Optional[dict] = None) -> Response:
        blob = self.bucket.blob(self._name(key))
        try:
            blob.reload()
        except self._missing:
            raise HTTPException(status_code=404, detail="Archivo no encontrado")
        out = {"content-length": str(blob.size), **(headers or {})}
        if filename:                              # mismo encabezado que arma FileResponse
            quoted = quote(filename)
            out["content-disposition"] = f"attachment; filename*=utf-8''{quoted}" if quoted != filename else f'attachment; filename="{filename}"'

        def chunks():
            with blob.open("rb") as fh:
                while chunk := fh.read(1 << 20):
                    yield chunk
        return StreamingResponse(chunks(), media_type=media_type or blob.content_type or mimetypes.guess_type(key)[0], headers=out)

    _SIGN_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

    def _signing_kwargs(self) -> dict:
        """Cómo firmar una URL. Con una llave de archivo (desarrollo) las credenciales ya saben firmar: no hace falta nada más. En Cloud Run no hay llave: se firma con la API IAM (signBlob), y esa llamada
        exige un token con el alcance `cloud-platform`; las credenciales del cliente de Storage solo traen alcances de Storage (error real en staging, 2026-10-07: «insufficient authentication
        scopes»). Por eso se piden credenciales APARTE con `cloud-platform`, se refrescan y se pasan `service_account_email` y `access_token` a `generate_signed_url`."""
        from google.auth.credentials import Signing
        creds = getattr(self, "_sign_creds", None)
        if creds is None:
            import google.auth
            creds, _ = google.auth.default(scopes=self._SIGN_SCOPES)
            self._sign_creds = creds
        if isinstance(creds, Signing):
            return {}
        if not creds.valid:
            from google.auth.transport.requests import Request as AuthRequest
            creds.refresh(AuthRequest())
        email = getattr(creds, "service_account_email", None)
        if not email or email == "default" or not creds.token:
            raise RuntimeError("No se pudo firmar la URL de subida: las credenciales no son de una cuenta de servicio (falta serviceAccountTokenCreator sobre sí misma o la API iamcredentials)")
        return {"service_account_email": email, "access_token": creds.token}

    def signed_put_url(self, key: str, content_type: str, max_bytes: int, expires_seconds: int) -> tuple:
        """URL firmada v4 para que el NAVEGADOR suba directo al bucket (app/uploads.py). Devuelve (url, encabezados que el navegador
        debe mandar tal cual: van firmados). En Cloud Run la cuenta de servicio no tiene llave privada: se firma con la API IAM
        (signBlob), que exige `roles/iam.serviceAccountTokenCreator` de la cuenta sobre sí misma. El bucket necesita CORS para PUT
        desde el dominio de la app (deploy/gcs-app-cors.json)."""
        headers = {"Content-Type": content_type, "x-goog-content-length-range": f"0,{max_bytes}"}
        kwargs = self._signing_kwargs()
        url = self.bucket.blob(self._name(key)).generate_signed_url(
            version="v4", method="PUT", expiration=timedelta(seconds=expires_seconds), headers=dict(headers), **kwargs)   # copia: la biblioteca le agrega «Host» a lo que recibe y eso no debe viajar al navegador
        return url, headers

    def signed_get_url(self, key: str, filename: str, expires_seconds: int = 600) -> str:
        """URL firmada v4 para que el NAVEGADOR descargue directo del bucket un archivo grande (el instalador del servidor local, app/local_installer.py): Cloud Run/Firebase cortan una respuesta
        larga que pase por la app (60 s). Misma firma que `signed_put_url`. El archivo se descarga con el nombre `filename`."""
        kwargs = self._signing_kwargs()
        return self.bucket.blob(self._name(key)).generate_signed_url(
            version="v4", method="GET", expiration=timedelta(seconds=expires_seconds), response_disposition=f'attachment; filename="{filename}"', **kwargs)

    def ping(self) -> None:
        """Lectura mínima del bucket (para /readyz; /readyz solo lo usa el arranque, nunca los chequeos frecuentes)."""
        next(iter(self.client.list_blobs(self.bucket, max_results=1)), None)


_storage: Optional[Storage] = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        backend = os.getenv("STORAGE_BACKEND") or "local"      # vacío = local (así lo documentan .env.example y .env.staging.example)
        if backend == "gcs":
            bucket = os.getenv("GCS_BUCKET")
            if not bucket:
                raise RuntimeError("STORAGE_BACKEND=gcs necesita GCS_BUCKET")
            _storage = GcsStorage(bucket, os.getenv("GCS_PREFIX", ""))
        elif backend == "local":
            _storage = LocalStorage(os.getenv("STORAGE_LOCAL_DIR", "data"))
        else:
            raise RuntimeError(f"STORAGE_BACKEND={backend!r} no existe (use local o gcs)")
    return _storage


def reset_storage() -> None:
    """Las pruebas lo usan para releer `STORAGE_LOCAL_DIR`."""
    global _storage
    _storage = None


def delete_many(keys: Iterable[str]) -> None:
    store = get_storage()
    for key in keys:
        store.delete(key)


# ------------------------------------------------------------------ claves de los archivos de la aplicación (un solo lugar, para no repetir rutas por todo el código)
def photo_key(tenant_id: str, user_id: str, space: str) -> str:
    """Foto biométrica de la persona EN UN ESPACIO (0188, opción B: `<prefijo>/<cliente>/known_people/<espacio>/<cédula>.jpg`; espacio de app/person_space.py).
    BIOMETRIC_KEY_PREFIX (en la nube «biometric», en la VM vacío) las junta bajo UN prefijo común, para que la regla de ciclo de vida borre en 1 día
    las versiones viejas que dejan la purga y las correcciones (deploy/gcs-app-lifecycle.json)."""
    from app.person_space_core import check
    return key_of(os.getenv("BIOMETRIC_KEY_PREFIX", ""), tenant_id, "known_people", check(space), f"{user_id}.jpg")


def list_shallow(st, prefix: str) -> List[str]:
    """Archivos directamente en `prefix` (sin subcarpetas) con cualquier almacenamiento: `list_files` si lo tiene; si no, `list` filtrado."""
    if hasattr(st, "list_files"):
        return st.list_files(prefix)
    lead = normalize_key(prefix).rstrip("/") + "/"
    return [k for k in st.list(prefix) if k.startswith(lead) and "/" not in k[len(lead):]]


def list_times(st, prefix: str) -> List[tuple]:
    """[(clave, hora UTC o None)] bajo `prefix` con cualquier almacenamiento: `list_times` si lo tiene; si no, `list` sin hora (None = edad desconocida:
    quien barre la trata como vieja)."""
    if hasattr(st, "list_times"):
        return st.list_times(prefix)
    return [(k, None) for k in st.list(prefix)]


def legacy_photo_key(tenant_id: str, user_id: str) -> str:
    """Clave de ANTES de 0188 (`<prefijo>/<cliente>/known_people/<cédula>.jpg`, sin espacio). Solo se LEE como respaldo (app/enroll.resolve_photo) y se borra
    en las supresiones; nada nuevo se escribe aquí. Ojo: listar `known_people/` también devuelve las carpetas de los espacios."""
    return key_of(os.getenv("BIOMETRIC_KEY_PREFIX", ""), tenant_id, "known_people", f"{user_id}.jpg")


def space_photo_prefix(tenant_id: str, space: str) -> str:
    """Carpeta de las fotos de un espacio completo (con «/» final), para borrarlo de una vez (app/person_space.delete_space_if_empty)."""
    from app.person_space_core import check
    return key_of(os.getenv("BIOMETRIC_KEY_PREFIX", ""), tenant_id, "known_people", check(space)) + "/"


def badge_asset_key(tenant_id: str, filename: str) -> str:
    """Imágenes de plantillas (fondos, logos) y de formularios/ruleta: se comparten en `badge_assets` por cliente. Nunca se confía en la ruta que manda el cliente."""
    return key_of(tenant_id, "badge_assets", os.path.basename(filename))


def qr_file_key(token: str, ext: str) -> str:
    """Archivo que un QR de escarapela abre al escanearlo (15-dic-2026): se guarda bajo `qr_files/<token><ext>`; el token (128 bits al azar) es la única llave, sin listado."""
    return key_of("qr_files", f"{token}{ext}")


def form_file_key(tenant_id: str, form_id: int, stored: str = "") -> str:
    return key_of(tenant_id, "form_files", form_id, os.path.basename(stored)) if stored else key_of(tenant_id, "form_files", form_id)
