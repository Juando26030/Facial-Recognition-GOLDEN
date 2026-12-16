"""Pruebas automáticas (Sprint 4). Corren contra una base de datos de PRUEBAS separada (nunca la de desarrollo):
`TEST_DATABASE_URL`, o por defecto la misma instancia de `DATABASE_URL` pero con base `golden_test`. Se aplican
las migraciones reales de Alembic (así cada corrida también prueba que las migraciones suben limpias).

El motor biométrico (dlib/face_recognition) se reemplaza por un doble: las pruebas no necesitan el modelo real ni
fotos, y así también corren en CI sin compilar dlib."""
import os
import sys
from types import ModuleType
from unittest.mock import MagicMock
from urllib.parse import urlsplit, urlunsplit

import pytest

# --- 1) base de pruebas: se decide ANTES de importar la app (app/database.py lee DATABASE_URL al importarse) ---
from dotenv import load_dotenv

load_dotenv()
_dev_url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/golden_db")
_parts = urlsplit(_dev_url)
TEST_URL = os.getenv("TEST_DATABASE_URL") or urlunsplit(_parts._replace(path="/golden_test"))
TEST_DB_NAME = urlsplit(TEST_URL).path.lstrip("/")
assert "test" in TEST_DB_NAME, f"Por seguridad las pruebas solo corren contra una base con 'test' en el nombre (es '{TEST_DB_NAME}')"
os.environ["DATABASE_URL"] = TEST_URL
os.environ.pop("DIRECT_DATABASE_URL", None)   # las migraciones de las pruebas van siempre a la base de pruebas
os.environ["FORM_PUBLIC_CACHE_SECONDS"] = "0"   # sin cache del estado publico de formularios: cada prueba ve el estado real (una prueba propia la activa)
os.environ["FORM_MAX_LOCK_WAITERS"] = "0"     # sin tope de esperas del bloqueo del formulario: las pruebas con envíos simultáneos en hilos verifican la INTEGRIDAD del cupo y no deben depender de los tiempos (el tope se prueba a propósito en tests/test_form_backpressure.py)
os.environ["BULK_STEPS_ALLOW_CLEAR"] = "1"          # la carga por pasos exige llave de cifrado en la nube; en pruebas locales se permite sin ella (una prueba propia comprueba el rechazo)
os.environ["FACE_PROCESSES"] = "0"             # el motor facial (doble) corre en el mismo proceso: las pruebas lo reemplazan con monkeypatch
os.environ["JOBS_WORKER"] = "off"              # sin hilo de trabajos en segundo plano: cada prueba los ejecuta a la vista (ver _jobs_inline)
os.environ.pop("ENVIRONMENT", None)          # las pruebas corren como desarrollo
os.environ["TRUST_CF_CONNECTING_IP"] = "1"    # las pruebas simulan la VM detrás de Cloudflare; el valor por defecto del código es "0" (E6) y tests/test_proxy_settings.py lo comprueba
os.environ["DIGITADOR_LOGIN_CONTROL"] = "0"   # S1: las pruebas antiguas inician sesión como digitador sin la autorización del coordinador; tests/test_seguridad_cierre_sesion.py la enciende
os.environ["PUBLIC_BASE_URL"] = "http://test.local"  # fijo y determinista (NO se quita: un simple pop() se reintroducía solo desde el .env
# local en cuanto algún módulo de la app —p. ej. app/database.py— volvía a llamar load_dotenv(), que con override=False rellena
# cualquier variable AUSENTE; así, quien tuviera un PUBLIC_BASE_URL real en su .env veía pasar las pruebas de la escarapela
# digital enviada por la cola de trabajos (Fase 0), y CI —sin ningún .env— las veía fallar con el buzón vacío: bug real
# encontrado 2026-09-27 al fusionar a main. Los tests que sí necesitan probar "sin PUBLIC_BASE_URL" ya usan
# monkeypatch.delenv("PUBLIC_BASE_URL") puntualmente (ver test_badge_email_link_is_absolute...).
for _k in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "GRAPH_SENDER", "SMTP_HOST"):
    os.environ.pop(_k, None)                 # nunca enviar correo real desde una prueba

# --- 2) doble del motor biométrico ---
if "face_recognition" not in sys.modules or os.getenv("FORCE_FACE_STUB", "1") == "1":
    stub = ModuleType("face_recognition")
    stub.face_encodings = MagicMock(return_value=[])
    stub.face_distance = MagicMock(return_value=[0.0])
    stub.face_locations = MagicMock(return_value=[])
    stub.load_image_file = MagicMock()
    sys.modules["face_recognition"] = stub


def _ensure_database():
    import psycopg2

    admin = urlunsplit(urlsplit(TEST_URL)._replace(path="/postgres"))
    conn = psycopg2.connect(admin)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB_NAME,))
        if not cur.fetchone():
            cur.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    conn.close()


@pytest.fixture(scope="session", autouse=True)
def _database():
    _ensure_database()
    from alembic import command
    from alembic.config import Config

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    command.downgrade(cfg, "base")   # arranca siempre de cero
    command.upgrade(cfg, "head")
    yield


def _wipe_test_files():
    """Las pruebas escriben archivos (fotos, logos...) en data/<cliente>/ con clientes de mentira; se borran para que
    un archivo que quedó de una prueba no contamine la siguiente (bug real: una foto vieja rompía la carga masiva)."""
    import shutil
    for tenant in ("acme", "otro"):
        shutil.rmtree(os.path.join("data", tenant), ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean_tables(_database):
    """Vacía todas las tablas de datos antes de cada prueba (no toca alembic_version)."""
    from sqlalchemy import text
    from app.database import engine
    from app.models import Base

    import threading
    for t in threading.enumerate():          # una carga en segundo plano de la prueba anterior no puede seguir tocando la base
        if t.name.startswith("bulk-"):
            t.join(timeout=60)
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE audit_consent_logs DISABLE TRIGGER USER"))      # solo aquí (base de pruebas): en la real esa tabla no se vacía jamás
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        conn.execute(text("ALTER TABLE audit_consent_logs ENABLE TRIGGER USER"))
    _wipe_test_files()
    from app import faces, formsvc
    faces.clear_cache()
    formsvc.invalidate_public_cache()
    from app import idle as _idle
    _idle._general_cache.set("m", _idle.DEFAULT_MINUTES)          # el tiempo general de sesión (Apariencia) se guarda 30 s en memoria: cada prueba empieza con el de siempre y sin una consulta extra (las que cuentan consultas)
    from app.routers import forms_public
    forms_public._limiter.reset()          # el limite por IP es en memoria: cada prueba empieza de cero
    forms_public._code_fails.reset()
    yield
    _wipe_test_files()


@pytest.fixture(autouse=True)
def _server_never_left_locked(monkeypatch, tmp_path):
    """Bloqueo del servidor local (app/server_lock.py): `lock()` escribe SERVER_DISABLED en os.environ, en su caché de 10 s y en config/local.env. Una prueba que lo activa no puede dejar
    cerradas a las siguientes («Este servidor local fue deshabilitado…»): cada prueba parte con el servidor abierto y con su propio local.env en una carpeta temporal."""
    from app import server_lock
    monkeypatch.setenv("LOCAL_ENV_FILE", str(tmp_path / "local.env"))
    monkeypatch.delenv("SERVER_DISABLED", raising=False)
    server_lock._cache.update(at=0.0, locked=False)
    yield
    os.environ.pop("SERVER_DISABLED", None)
    server_lock._cache.update(at=0.0, locked=False)


@pytest.fixture(autouse=True)
def _no_wompi_status_network(monkeypatch):
    """`GET quote` del formulario público consulta la página de estado PÚBLICA de Wompi (`wompi.service_problem`, https://wompi.statuspage.io): una prueba que depende de un servicio externo falla
    cuando Wompi reporta una incidencia («service» en la respuesta) o tarda en responder (timeout de 4 s). Aquí la caché de ese estado queda fija en «opera normal» y no hay red; las pruebas
    de `service_status` ponen su propio `urlopen` y vacían `data` (ver tests/test_form_payments.py)."""
    import time

    from app import wompi
    monkeypatch.setitem(wompi._status, "at", time.time() + 10 ** 9)
    monkeypatch.setitem(wompi._status, "data", {"indicator": "none", "description": ""})


@pytest.fixture(autouse=True)
def _no_wompi_reference_network(monkeypatch):
    """Reintentar un pago consulta a Wompi por la referencia del intento anterior (`wompi.reference_state`, D1). Las pruebas no tienen red: por defecto Wompi «no tiene ninguna
    transacción»; las pruebas del reintento seguro ponen su propio estado («pending», «unknown»…)."""
    from app import wompi
    monkeypatch.setattr(wompi, "reference_state", lambda cfg, reference: "none")


@pytest.fixture(autouse=True)
def _fresh_public_limiter(monkeypatch):
    """El límite por IP de las páginas públicas de aceptación vive en memoria del proceso: cada prueba parte de cero (si no, las pruebas de una sola IP se estorban entre sí)."""
    from app.routers import aceptar
    from app.ttlcache import SlidingLimiter
    monkeypatch.setattr(aceptar, "_limiter", SlidingLimiter())
    from app.routers import reprint as reprint_router
    monkeypatch.setattr(reprint_router, "_limiter", SlidingLimiter())
    from app import login_control
    login_control.reset_poll_limits()


@pytest.fixture(autouse=True)
def _jobs_inline(monkeypatch):
    """En produccion los trabajos en segundo plano los ejecuta un worker; en las pruebas «despertar al worker» los ejecuta en el acto (asi el
    comportamiento visible es el de siempre). Las pruebas de la cola usan `jobs.enqueue`/`run_once` directamente."""
    from app import jobs
    monkeypatch.setattr(jobs, "kick", lambda *a, **k: jobs.drain())


@pytest.fixture(autouse=True)
def _good_face_analysis(monkeypatch):
    """B2d y la prueba de movimiento miden la cara con dlib (`faces.analyze`). Las imágenes de prueba son cuadros grises: por defecto se simula una selfie buena, de frente;
    las pruebas de calidad y de movimiento lo cambian."""
    from app import faces
    monkeypatch.setattr(faces, "analyze", lambda image, **kw: {"faces": 1, "face_h": 0.5, "yaw": 0.0, "sharp": 100.0, "luma": 120.0, "encoding": [0.0] * 128})


@pytest.fixture()
def db():
    from app.database import SessionLocal

    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture()
def outbox(monkeypatch):
    """Correos que la app intentó enviar (no sale nada al exterior)."""
    sent = []

    def fake_send_mail(to, subject, body, attachments=None, html=None, reply_to=None):
        sent.append({"to": to, "subject": subject, "body": body, "html": html, "reply_to": reply_to})
        return {"sent": True, "detail": "prueba"}

    monkeypatch.setattr("app.routers.auth.send_mail", fake_send_mail)
    monkeypatch.setattr("app.routers.event_report.send_mail", fake_send_mail)
    monkeypatch.setattr("app.digital_badge.send_mail", fake_send_mail)
    monkeypatch.setattr("app.routers.forms.send_mail", fake_send_mail)
    monkeypatch.setattr("app.acceptlink.send_mail", fake_send_mail)
    monkeypatch.setattr("app.acceptmail.send_mail", fake_send_mail)
    monkeypatch.setattr("app.consent_receipt.send_mail", fake_send_mail)
    monkeypatch.setattr("app.reprint.send_mail", fake_send_mail)
    monkeypatch.setattr("app.staff_credentials.send_mail", fake_send_mail)
    monkeypatch.setattr("app.final_db.send_mail", fake_send_mail)
    return sent


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, follow_redirects=False) as c:
        yield c


# ------------------------------- fábricas -------------------------------
PASSWORD = "Prueba#2026"


@pytest.fixture()
def factory(db):
    from app.auth import hash_password
    from app.models import Event, EventStaffAuthorization, StaffUser, Tenant, User

    class F:
        counter = 0

        def tenant(self, tenant_id="acme"):
            t = db.query(Tenant).filter_by(id=tenant_id).first()
            if not t:
                t = Tenant(id=tenant_id, client_code=f"C{tenant_id}", name=tenant_id.upper())
                db.add(t)
                db.commit()
            return t

        def staff(self, role, username=None, password=PASSWORD, email=None, tenant_id=None, phone=None, **extra):
            self.counter += 1
            if tenant_id:
                self.tenant(tenant_id)          # el cliente debe existir antes que su staff (llave foránea)
            full_name = extra.pop("full_name", None) or f"{role} {self.counter}"
            s = StaffUser(
                username=username or f"{role}{self.counter}", password_hash=hash_password(password), role=role,
                full_name=full_name, email=email, tenant_id=tenant_id,
                phone=phone or f"+57300000{self.counter:04d}", **extra,
            )
            db.add(s)
            db.commit()
            return s

        def event(self, status="en_proceso", tenant_id="acme", coordinator=None, commercial=None, **extra):
            self.tenant(tenant_id)
            self.counter += 1
            e = Event(
                tenant_id=tenant_id, event_code=f"EV{self.counter}", name=f"Evento {self.counter}", status=status,
                coordinator_staff_id=coordinator.id if coordinator else None,
                commercial_staff_id=commercial.id if commercial else None, **extra,
            )
            db.add(e)
            db.commit()
            return e

        def authorize(self, event, staff):
            db.add(EventStaffAuthorization(event_id=event.id, staff_user_id=staff.id))
            db.commit()

        def person(self, event, user_id="1001", first_name="Ana", last_name="Prueba", attend=True, registered=False):
            from app import person_space
            from app.models import EventAttendee

            sk = person_space.space_of(event)          # 0188 (opción B): la persona vive en el espacio del evento
            u = db.query(User).filter_by(id=user_id, tenant_id=event.tenant_id, space_key=sk).first()
            if not u:
                u = User(id=user_id, tenant_id=event.tenant_id, space_key=sk, first_name=first_name, last_name=last_name)
                db.add(u)
                db.commit()
            if attend:
                db.add(EventAttendee(event_id=event.id, user_id=u.id, tenant_id=event.tenant_id, space_key=sk))
                db.commit()
            if registered:          # 19-nov-2026: la escarapela solo se imprime a quien ya está registrado (acreditado) en el evento
                from app.models import AccessLog
                db.add(AccessLog(tenant_id=event.tenant_id, user_id=u.id, space_key=sk, event_id=event.id, record_type="Existente", registration_method="tradicional"))
                db.commit()
            return u

    return F()


def login(client, username, password=PASSWORD):
    return client.post("/login", data={"username": username, "password": password})


def accept(db, ev, uid, adult=True):
    """La PERSONA aceptó el reconocimiento facial en ese evento (registro en audit_consent_logs): sin esto el reconocimiento no la usa (L1)."""
    from app import consent
    consent.record(db, tenant_id=ev.tenant_id, user_id=uid, event_id=ev.id, version="v1.1_test", legal_text_hash="b" * 64, accepted=True, adult=adult, reason="consent")
    db.commit()
