"""Asamblea (docs/30, fase 6): módulo del kiosco para asambleas de copropiedad o de cualquier grupo que decide algo. Votantes con peso, poderes, preguntas, votos y resultados en vivo.

Operador (coordinador+), bajo /api/events/{id}/assembly:
  GET  …                              ajustes, quórum, preguntas con su resultado y conteos
  PUT  …/settings                     regla de quórum, tope de poderes por persona y área delimitada
  POST …/display-link                 enlace de la pantalla pública
  GET  …/voters                       votantes: unidad, peso, peso extra, presencia, poder y enlace personal
  POST …/voters/sync                  agrega como votantes a las personas del evento que falten (peso 1)
  POST …/voters/import                Excel con cédula, unidad y coeficiente
  PUT  …/voters/{vid}                 unidad, peso y peso extra · DELETE: quitar (si no ha votado)
  POST …/voters/{vid}/proxy           le da poder a otro votante (con soporte) · DELETE …/proxy: lo quita
  POST …/voters/send-links            manda a cada votante su enlace personal por correo (por la cola)
  POST …/questions                    crear · PUT …/questions/{qid} editar (solo en borrador) · DELETE · POST …/questions/reorder
  POST …/questions/{qid}/options      agregar una opción EN VIVO (también con la pregunta abierta)
  POST …/questions/{qid}/open|close   abrir / cerrar la votación (al cerrar el resultado queda congelado)
  POST …/questions/{qid}/vote         el operador vota por quien no tiene celular (queda marcado «por el operador»)
  GET  …/acta.pdf                     acta con quórum, resultados y votos nominales (los secretos, solo en totales)

Público, sin sesión:
  GET /asamblea/{token} · /asamblea/{token}/state        pantalla del proyector: quórum y resultados en vivo
  GET /asamblea/v/{token} · /asamblea/v/{token}/state    enlace personal del votante: preguntas abiertas y por quién vota
  POST /asamblea/v/{token}/vote                          votar (por sí mismo y por quienes le dieron poder)

Reglas: un voto por votante y pregunta; los votos solo se insertan. Presente = registrado en la puerta del evento (el registro de siempre); quien dio poder cuenta como presente «por poder»
si su apoderado está presente y él no. Si el titular está presente, vota él y el poder no se usa. Con el área delimitada ENCENDIDA, un voto por celular fuera del área o sin ubicación
queda ANULADO (sin revisión manual). Costo de nube: las pantallas públicas leen una copia en memoria del proceso (la base se lee máximo cada 2 s por instancia con una pregunta abierta
y cada 10 s sin ella). Nunca sale la cédula a una pantalla pública. La persona PRUEBA no vota."""
import io
import json
import logging
import os
import secrets
import time
import uuid
from decimal import Decimal, InvalidOperation
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import person_space
from app import assembly_core as core
from app import audit_actions, display_rest, event_archive, jobs, pay_core, publicurl, testperson
from app.auth import get_event_for_staff, require_role
from app.crm.pdfdoc import MARGIN, PAGE_W, Doc, text_width
from app.database import get_db
from app.models import AccessLog, AssemblyConfig, AssemblyQuestion, AssemblyVote, AssemblyVoter, Event, StaffUser, User
from app.routers import roulette
from app.storage import get_storage, key_of
from app.timeutil import to_local, utcnow

log = logging.getLogger("golden.assembly")

router = APIRouter()
public_router = APIRouter()
COORD = require_role("coordinador")
DEFAULT_SETTINGS = {"quorum_basis": "weight", "quorum_percent": 50, "max_proxies": 0, "geo": {"enabled": False, "lat": None, "lng": None, "radius_m": 150, "polygon": []}}
MAX_QUESTIONS, MAX_OPTIONS, MAX_VOTERS = 200, 30, 20000
MAJORITY_LABEL = {"simple": "Mayoría simple", "absolute": "Mayoría absoluta de los presentes", "qualified": "Mayoría calificada del total"}
KIND_LABEL = {"yes_no": "Sí / No / Abstención", "single": "Una opción", "multiple": "Varias opciones"}
VIA_LABEL = {"phone": "Celular", "operator": "Por el operador", "proxy": "Por poder"}
FILE_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".webp")


def _json(data, status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


def f(v) -> float:
    return float(v or 0)


# ------------------------------------------------------------------ ajustes y datos de base
def _cfg(db: Session, event: Event) -> AssemblyConfig:
    cfg = db.query(AssemblyConfig).filter_by(event_id=event.id).first()
    if cfg is None:
        cfg = AssemblyConfig(event_id=event.id, settings_json=json.dumps(DEFAULT_SETTINGS))
        db.add(cfg)
        db.flush()
    return cfg


def _settings(cfg: Optional[AssemblyConfig]) -> dict:
    raw = json.loads(cfg.settings_json) if cfg is not None and cfg.settings_json else {}
    geo = {**DEFAULT_SETTINGS["geo"], **(raw.get("geo") or {})}
    return {"quorum_basis": raw.get("quorum_basis") if raw.get("quorum_basis") in ("weight", "people") else "weight", "quorum_percent": float(raw.get("quorum_percent", 50)),
            "max_proxies": int(raw.get("max_proxies") or 0), "geo": {"enabled": bool(geo.get("enabled")), "lat": geo.get("lat"), "lng": geo.get("lng"), "radius_m": int(geo.get("radius_m") or 150), "polygon": core.clean_polygon(geo.get("polygon"))}}


def _voters(db: Session, event_id: int) -> list:
    return db.query(AssemblyVoter).filter(AssemblyVoter.event_id == event_id).order_by(AssemblyVoter.unit, AssemblyVoter.name, AssemblyVoter.id).all()


def _present_ids(db: Session, event: Event) -> set:
    return {r[0] for r in db.query(AccessLog.user_id).filter(AccessLog.event_id == event.id, AccessLog.record_type != "Actualizado", AccessLog.user_id != testperson.TEST_ID).distinct()}


def _own(v: AssemblyVoter) -> Decimal:
    return core.D(v.weight) + core.D(v.extra_weight)


def presence(voters: list, present_ids: set) -> dict:
    """{id de votante: 'present' | 'proxy' | 'absent'}: en la puerta, representado por un apoderado presente, o ausente."""
    here = {v.id for v in voters if v.user_id in present_ids}
    return {v.id: "present" if v.id in here else ("proxy" if v.proxy_voter_id in here else "absent") for v in voters}


def _quorum(voters: list, where: dict, settings: dict) -> dict:
    total = sum((_own(v) for v in voters), Decimal(0))
    inside = [v for v in voters if where[v.id] != "absent"]
    q = core.quorum(total_weight=total, present_weight=sum((_own(v) for v in inside), Decimal(0)), total_people=len(voters), present_people=len(inside), basis=settings["quorum_basis"],
                    percent=settings["quorum_percent"])
    q["by_proxy_weight"] = float(sum((_own(v) for v in voters if where[v.id] == "proxy"), Decimal(0)))
    q["by_proxy_people"] = sum(1 for v in voters if where[v.id] == "proxy")
    return q


def _options(q: AssemblyQuestion) -> list:
    return json.loads(q.options_json or "[]")


def _votes_for(db: Session, question_ids: list) -> dict:
    out: dict = {i: [] for i in question_ids}
    if question_ids:
        for v in db.query(AssemblyVote).filter(AssemblyVote.question_id.in_(question_ids)).order_by(AssemblyVote.id):
            out[v.question_id].append(v)
    return out


def _tally(q: AssemblyQuestion, votes: list, quorum: dict) -> dict:
    return core.tally(kind=q.kind, options=_options(q), votes=[{"options": json.loads(v.options_json), "weight": v.weight, "status": v.status} for v in votes], majority=q.majority,
                      majority_percent=q.majority_percent, total_weight=quorum["total_weight"], present_weight=quorum["present_weight"])


def question_json(q: AssemblyQuestion, votes: list, quorum: dict, public: bool = False) -> dict:
    """Con `public`: una votación SECRETA abierta no muestra cómo va, solo cuánta gente ha votado."""
    result = json.loads(q.result_json) if q.status == "closed" and q.result_json else _tally(q, votes, quorum)
    hide = public and q.secret and q.status == "open"
    out = {"id": q.id, "position": q.position, "text": q.text, "kind": q.kind, "kind_label": KIND_LABEL[q.kind], "majority": q.majority, "majority_label": MAJORITY_LABEL[q.majority],
           "majority_percent": f(q.majority_percent), "secret": bool(q.secret), "status": q.status, "options": [{"id": o["id"], "text": o["text"]} for o in _options(q)],
           "participation": {"votes": result["cast_votes"], "weight": result["cast_weight"], "weight_percent": core.pct(result["cast_weight"], quorum["total_weight"]), "annulled": result["annulled"]},
           "result": None if hide else result}
    if not public:
        out["by_proxy"] = sum(1 for v in votes if v.via == "proxy")
        out["by_operator"] = sum(1 for v in votes if v.via == "operator")
    return out


def _overview(db: Session, event: Event, request: Request) -> dict:
    cfg = _cfg(db, event)
    settings = _settings(cfg)
    voters = _voters(db, event.id)
    where = presence(voters, _present_ids(db, event))
    quorum = _quorum(voters, where, settings)
    questions = db.query(AssemblyQuestion).filter(AssemblyQuestion.event_id == event.id).order_by(AssemblyQuestion.position, AssemblyQuestion.id).all()
    votes = _votes_for(db, [q.id for q in questions])
    base = publicurl.base(str(request.base_url))
    return {"settings": settings, "display_url": f"{base}/asamblea/{cfg.display_token}" if cfg.display_token else None, "quorum": quorum, "voters": len(voters),
            "questions": [question_json(q, votes[q.id], quorum) for q in questions],
            "kinds": [{"key": k, "label": KIND_LABEL[k]} for k in core.KINDS], "majorities": [{"key": k, "label": MAJORITY_LABEL[k]} for k in core.MAJORITIES]}


def _event(event_id: int, db: Session, staff: StaffUser, write: bool = True) -> Event:
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    return event


# ------------------------------------------------------------------ operador: ajustes
@router.get("/events/{event_id}/assembly")
def get_assembly(event_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    data = _overview(db, event, request)
    db.commit()
    return _json(data)


class SettingsIn(BaseModel):
    quorum_basis: Optional[str] = None
    quorum_percent: Optional[float] = Field(None, ge=0, le=100)
    max_proxies: Optional[int] = Field(None, ge=0, le=500)
    geo_enabled: Optional[bool] = None
    geo_lat: Optional[float] = Field(None, ge=-90, le=90)
    geo_lng: Optional[float] = Field(None, ge=-180, le=180)
    geo_radius_m: Optional[int] = Field(None, ge=20, le=5000)
    geo_polygon: Optional[List[List[float]]] = Field(None, max_length=core.MAX_POLYGON)          # el área dibujada en el mapa; [] la borra (vuelve a valer el círculo); None no la toca


@router.put("/events/{event_id}/assembly/settings")
def save_settings(event_id: int, body: SettingsIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    cfg = _cfg(db, event)
    s = _settings(cfg)
    if body.quorum_basis is not None:
        if body.quorum_basis not in ("weight", "people"):
            raise HTTPException(status_code=400, detail="El quórum se mide por coeficientes o por número de personas")
        s["quorum_basis"] = body.quorum_basis
    if body.quorum_percent is not None:
        s["quorum_percent"] = float(body.quorum_percent)
    if body.max_proxies is not None:
        s["max_proxies"] = int(body.max_proxies)
    if body.geo_radius_m is not None:
        s["geo"]["radius_m"] = int(body.geo_radius_m)
    if body.geo_lat is not None and body.geo_lng is not None:
        s["geo"]["lat"], s["geo"]["lng"] = float(body.geo_lat), float(body.geo_lng)
    if body.geo_polygon is not None:
        poly = core.clean_polygon(body.geo_polygon)
        if body.geo_polygon and not poly:
            raise HTTPException(status_code=400, detail="El área dibujada necesita al menos 3 puntos")
        s["geo"]["polygon"] = poly
    if body.geo_enabled is not None:
        if body.geo_enabled and not s["geo"]["polygon"] and (s["geo"]["lat"] is None or s["geo"]["lng"] is None):
            raise HTTPException(status_code=400, detail="Para encender el área delimitada primero dibújala en el mapa o marca el centro (usa «Tomar mi ubicación» estando en el salón)")
        s["geo"]["enabled"] = bool(body.geo_enabled)
    cfg.settings_json, cfg.updated_at = json.dumps(s), utcnow()
    audit_actions.record(db, staff, "update", "assembly_settings", event.id, None, f"evento {event.id}: área {'encendida' if s['geo']['enabled'] else 'apagada'}, tope de poderes {s['max_proxies']}")
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


@router.post("/events/{event_id}/assembly/display-link")
def display_link(event_id: int, request: Request, regenerate: bool = False, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    cfg = _cfg(db, event)
    if regenerate or not cfg.display_token:
        cfg.display_token = secrets.token_urlsafe(18)
    db.commit()
    return _json({"url": f"{publicurl.base(str(request.base_url))}/asamblea/{cfg.display_token}"})


# ------------------------------------------------------------------ operador: votantes y poderes
def _weight(raw, label: str, allow_zero: bool = True) -> Decimal:
    try:
        v = pay_core.parse_money(raw) if not isinstance(raw, (int, float)) else Decimal(str(raw))
        if not v.is_finite() or v < 0 or v > Decimal("9999999") or (not allow_zero and v == 0):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise HTTPException(status_code=400, detail=f"{label}: escribe un número {'mayor que 0' if not allow_zero else 'mayor o igual a 0'}") from None
    return v.quantize(Decimal("0.0001"))


def _voter_json(v: AssemblyVoter, where: dict, by_id: dict, holds: dict, base: str) -> dict:
    holder = by_id.get(v.proxy_voter_id)
    return {"id": v.id, "name": v.name or "", "unit": v.unit or "", "weight": f(v.weight), "extra_weight": f(v.extra_weight), "extra_note": v.extra_note or "", "total_weight": f(_own(v)),
            "presence": where.get(v.id, "absent"), "proxy_to": {"id": holder.id, "name": holder.name or "", "unit": holder.unit or ""} if holder is not None else None,
            "proxy_has_file": bool(v.proxy_file_key), "represents": holds.get(v.id, 0), "url": f"{base}/asamblea/v/{v.token}" if base else None}


def _voters_payload(db: Session, event: Event, request: Request, q: str = "") -> dict:
    voters = _voters(db, event.id)
    where = presence(voters, _present_ids(db, event))
    by_id = {v.id: v for v in voters}
    holds: dict = {}
    for v in voters:
        if v.proxy_voter_id:
            holds[v.proxy_voter_id] = holds.get(v.proxy_voter_id, 0) + 1
    base = publicurl.base(str(request.base_url))
    term = roulette._norm(q)
    rows = [v for v in voters if not term or term in roulette._norm(v.name) or term in roulette._norm(v.unit)]
    return {"total": len(voters), "shown": min(len(rows), 500), "voters": [_voter_json(v, where, by_id, holds, base) for v in rows[:500]], "quorum": _quorum(voters, where, _settings(_cfg(db, event)))}


@router.get("/events/{event_id}/assembly/voters")
def list_voters(event_id: int, request: Request, q: str = "", db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    data = _voters_payload(db, event, request, q)
    db.commit()
    return _json(data)


def _add_voters(db: Session, event: Event, people: list) -> int:
    """`people` = [(user_id, nombre, unidad, peso)]. Crea los que falten; a los que ya están les actualiza unidad y peso si vienen."""
    have = {v.user_id: v for v in db.query(AssemblyVoter).filter(AssemblyVoter.event_id == event.id)}
    if len(have) + len(people) > MAX_VOTERS:
        raise HTTPException(status_code=400, detail=f"Una asamblea admite máximo {MAX_VOTERS} votantes")
    made = 0
    for uid, name, unit, weight in people:
        v = have.get(uid)
        if v is None:
            db.add(AssemblyVoter(event_id=event.id, user_id=uid, name=name or None, unit=unit or None, weight=weight if weight is not None else Decimal(1), token=secrets.token_urlsafe(16), created_at=utcnow()))
            made += 1
        else:
            if unit:
                v.unit = unit
            if weight is not None:
                v.weight = weight
    return made


@router.post("/events/{event_id}/assembly/voters/sync")
def sync_voters(event_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    have = {r[0] for r in db.query(AssemblyVoter.user_id).filter(AssemblyVoter.event_id == event.id)}
    made = _add_voters(db, event, [(p["id"], p["name"], "", None) for p in roulette.candidates(db, event) if p["id"] not in have])
    audit_actions.record(db, staff, "create", "assembly_voters", event.id, None, f"evento {event.id}: {made} votante(s) agregados")
    db.commit()
    _forget(event.id)
    return _json({**_voters_payload(db, event, request), "created": made})


@router.post("/events/{event_id}/assembly/voters/import")
def import_voters(event_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """Excel (.xlsx) con tres columnas en la primera hoja: cédula, unidad (apto, local, empresa…) y coeficiente. La primera fila son los títulos. Solo entran personas que ya están en el evento."""
    event = _event(event_id, db, staff)
    from openpyxl import load_workbook
    content = file.file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="El archivo pesa más de 5 MB")
    try:
        ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
        rows = list(ws.iter_rows(min_row=2, max_col=3, values_only=True))
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="No se pudo leer el archivo. Debe ser un Excel (.xlsx) con las columnas: cédula, unidad y coeficiente.") from None
    names = {p["id"]: p["name"] for p in roulette.candidates(db, event)}
    people, missing, bad = [], 0, 0
    for row in rows[:MAX_VOTERS]:
        uid = str(row[0]).strip() if row and row[0] is not None else ""
        if uid.endswith(".0") and uid[:-2].isdigit():
            uid = uid[:-2]                              # Excel guarda la cédula como número
        if not uid:
            continue
        if uid not in names:
            missing += 1
            continue
        try:
            weight = _weight(row[2], "Coeficiente") if len(row) > 2 and row[2] not in (None, "") else None
        except HTTPException:
            bad += 1
            continue
        people.append((uid, names[uid], " ".join(str(row[1] or "").split())[:80] if len(row) > 1 else "", weight))
    before = db.query(AssemblyVoter).filter(AssemblyVoter.event_id == event.id).count()
    made = _add_voters(db, event, people)
    audit_actions.record(db, staff, "import", "assembly_voters", event.id, None, f"evento {event.id}: {len(people)} fila(s), {made} nuevo(s), {missing} sin persona en el evento")
    db.commit()
    _forget(event.id)
    return _json({**_voters_payload(db, event, request), "created": made, "updated": len(people) - made if before else 0, "not_in_event": missing, "bad_weight": bad})


class VoterIn(BaseModel):
    unit: Optional[str] = Field(None, max_length=80)
    weight: Optional[str] = None
    extra_weight: Optional[str] = None
    extra_note: Optional[str] = Field(None, max_length=200)


def _voter(db: Session, event: Event, voter_id: int, lock: bool = False) -> AssemblyVoter:
    q = db.query(AssemblyVoter).filter(AssemblyVoter.id == voter_id, AssemblyVoter.event_id == event.id)
    v = (q.with_for_update() if lock else q).first()
    if v is None:
        raise HTTPException(status_code=404, detail="Ese votante no existe en esta asamblea")
    return v


@router.put("/events/{event_id}/assembly/voters/{voter_id}")
def edit_voter(event_id: int, voter_id: int, body: VoterIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    v = _voter(db, event, voter_id, lock=True)
    sent = body.model_dump(exclude_unset=True)
    if "unit" in sent:
        v.unit = " ".join((body.unit or "").split()) or None
    if "weight" in sent:
        v.weight = _weight(body.weight, "Peso")
    if "extra_weight" in sent:
        v.extra_weight = _weight(body.extra_weight or 0, "Peso extra")
    if "extra_note" in sent:
        v.extra_note = " ".join((body.extra_note or "").split()) or None
    audit_actions.record(db, staff, "update", "assembly_voter", v.id, None, f"evento {event.id}: peso {v.weight} + extra {v.extra_weight}")          # sin nombre ni cédula
    db.commit()
    _forget(event.id)
    return _json(_voters_payload(db, event, request))


@router.delete("/events/{event_id}/assembly/voters/{voter_id}")
def delete_voter(event_id: int, voter_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    v = _voter(db, event, voter_id, lock=True)
    if db.query(AssemblyVote.id).filter(AssemblyVote.voter_id == v.id).first():
        raise HTTPException(status_code=400, detail="Esa persona ya votó: no se puede quitar de la asamblea")
    db.query(AssemblyVoter).filter(AssemblyVoter.proxy_voter_id == v.id).update({"proxy_voter_id": None})
    db.delete(v)
    audit_actions.record(db, staff, "delete", "assembly_voter", voter_id, None, f"evento {event.id}")
    db.commit()
    _forget(event.id)
    return _json(_voters_payload(db, event, request))


@router.post("/events/{event_id}/assembly/voters/{voter_id}/proxy")
def give_proxy(event_id: int, voter_id: int, request: Request, holder_id: int = Form(...), file: UploadFile = File(None), db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """`voter_id` le da poder a `holder_id`. Sin cadenas (quien dio poder no puede recibir) y con el tope de poderes por persona de los ajustes."""
    event = _event(event_id, db, staff)
    v = _voter(db, event, voter_id, lock=True)
    holder = _voter(db, event, holder_id)
    if holder.id == v.id:
        raise HTTPException(status_code=400, detail="Una persona no se da poder a sí misma")
    if holder.proxy_voter_id is not None:
        raise HTTPException(status_code=400, detail="Esa persona ya le dio su poder a otra: no puede recibir poderes")
    if db.query(AssemblyVoter.id).filter(AssemblyVoter.proxy_voter_id == v.id).first():
        raise HTTPException(status_code=400, detail="Esta persona tiene poderes de otros: primero quítalos para que pueda dar el suyo")
    cap = _settings(_cfg(db, event))["max_proxies"]
    held = db.query(AssemblyVoter).filter(AssemblyVoter.proxy_voter_id == holder.id, AssemblyVoter.id != v.id).count()
    if cap and held >= cap:
        raise HTTPException(status_code=400, detail=f"Esa persona ya tiene {held} poder(es): el tope de esta asamblea es {cap}")
    if file is not None and file.filename:
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in FILE_EXT:
            raise HTTPException(status_code=400, detail="El soporte del poder debe ser un PDF o una imagen")
        content = file.file.read(10 * 1024 * 1024 + 1)
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="El archivo pesa más de 10 MB")
        v.proxy_file_key = get_storage().put(key_of(event.tenant_id, "asamblea", event.id, f"{uuid.uuid4().hex}{ext}"), content)
        v.proxy_file_name = os.path.basename(file.filename)[:150]
    v.proxy_voter_id = holder.id
    audit_actions.record(db, staff, "create", "assembly_proxy", v.id, None, f"evento {event.id}: poder al votante {holder.id}")
    db.commit()
    _forget(event.id)
    return _json(_voters_payload(db, event, request))


@router.delete("/events/{event_id}/assembly/voters/{voter_id}/proxy")
def remove_proxy(event_id: int, voter_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    v = _voter(db, event, voter_id, lock=True)
    v.proxy_voter_id = None
    audit_actions.record(db, staff, "delete", "assembly_proxy", v.id, None, f"evento {event.id}")
    db.commit()
    _forget(event.id)
    return _json(_voters_payload(db, event, request))


@router.get("/events/{event_id}/assembly/voters/{voter_id}/proxy-file")
def proxy_file(event_id: int, voter_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    v = _voter(db, event, voter_id)
    if not v.proxy_file_key:
        raise HTTPException(status_code=404, detail="Ese poder no tiene soporte")
    return get_storage().response(v.proxy_file_key, filename=v.proxy_file_name or "poder", headers={"Cache-Control": "no-store"})


@router.post("/events/{event_id}/assembly/voters/send-links")
def send_links(event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """Manda a cada votante con correo su enlace personal para votar. Va por la cola (un trabajo por persona, sin repetir el mismo día)."""
    event = _event(event_id, db, staff)
    if not publicurl.configured() and publicurl._production():
        raise HTTPException(status_code=400, detail="Falta la dirección pública del sistema: no se pueden armar los enlaces")
    voters = _voters(db, event.id)
    mails = {u.id: (u.email or "").strip() for u in person_space.users_q(db, event).filter(User.id.in_([v.user_id for v in voters]))} if voters else {}
    day, sent = utcnow().date().isoformat(), 0
    for v in voters:
        if "@" in mails.get(v.user_id, ""):
            jobs.enqueue(db, "assembly_link_mail", {"voter_id": v.id}, dedupe_key=f"asm-link:{v.id}:{day}", max_attempts=3)
            sent += 1
    audit_actions.record(db, staff, "send", "assembly_links", event.id, None, f"evento {event.id}: {sent} enlace(s) por correo")
    db.commit()
    jobs.kick()
    return _json({"queued": sent, "without_email": len(voters) - sent})


# ------------------------------------------------------------------ operador: preguntas
class QuestionIn(BaseModel):
    text: Optional[str] = Field(None, max_length=500)
    kind: Optional[str] = None
    options: Optional[List[str]] = Field(None, max_length=MAX_OPTIONS)
    majority: Optional[str] = None
    majority_percent: Optional[float] = Field(None, gt=0, le=100)
    secret: Optional[bool] = None


def _clean_options(kind: str, raw: Optional[list]) -> list:
    if kind == "yes_no":
        return [{"id": k, "text": t} for k, t in core.YES_NO]
    texts = list(dict.fromkeys(" ".join(str(t or "").split())[:200] for t in (raw or [])))
    texts = [t for t in texts if t]
    if len(texts) < 2:
        raise HTTPException(status_code=400, detail="Escribe al menos dos opciones")
    return [{"id": f"o{i + 1}", "text": t} for i, t in enumerate(texts)]


def _question(db: Session, event: Event, qid: int, lock: bool = False) -> AssemblyQuestion:
    query = db.query(AssemblyQuestion).filter(AssemblyQuestion.id == qid, AssemblyQuestion.event_id == event.id)
    q = (query.with_for_update() if lock else query).first()
    if q is None:
        raise HTTPException(status_code=404, detail="Esa pregunta no existe")
    return q


def _apply_question(q: AssemblyQuestion, body: QuestionIn, creating: bool) -> None:
    sent = body.model_dump(exclude_unset=True)
    if creating or "text" in sent:
        text = " ".join((body.text or "").split())
        if not text:
            raise HTTPException(status_code=400, detail="Escribe la pregunta")
        q.text = text
    kind = body.kind if "kind" in sent and body.kind else (q.kind or "yes_no")
    if kind not in core.KINDS:
        raise HTTPException(status_code=400, detail="Tipo de pregunta desconocido")
    if creating or "kind" in sent or "options" in sent:
        q.kind, q.options_json = kind, json.dumps(_clean_options(kind, body.options if "options" in sent else [o["text"] for o in json.loads(q.options_json or "[]")]))
    if "majority" in sent and body.majority:
        if body.majority not in core.MAJORITIES:
            raise HTTPException(status_code=400, detail="Mayoría desconocida")
        q.majority = body.majority
    if "majority_percent" in sent and body.majority_percent is not None:
        q.majority_percent = Decimal(str(body.majority_percent))
    if "secret" in sent and body.secret is not None:
        q.secret = bool(body.secret)


@router.post("/events/{event_id}/assembly/questions")
def add_question(event_id: int, body: QuestionIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    n = db.query(AssemblyQuestion).filter(AssemblyQuestion.event_id == event.id).count()
    if n >= MAX_QUESTIONS:
        raise HTTPException(status_code=400, detail=f"Una asamblea admite máximo {MAX_QUESTIONS} preguntas")
    q = AssemblyQuestion(event_id=event.id, position=n, kind="yes_no", options_json="[]", majority="simple", majority_percent=50, status="draft", created_at=utcnow())
    _apply_question(q, body, creating=True)
    db.add(q)
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


@router.put("/events/{event_id}/assembly/questions/{qid}")
def edit_question(event_id: int, qid: int, body: QuestionIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    q = _question(db, event, qid, lock=True)
    if q.status != "draft":
        raise HTTPException(status_code=400, detail="La pregunta ya se abrió: solo se le pueden agregar opciones")
    _apply_question(q, body, creating=False)
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


class OptionIn(BaseModel):
    text: str = Field(..., max_length=200)


@router.post("/events/{event_id}/assembly/questions/{qid}/options")
def add_option(event_id: int, qid: int, body: OptionIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """Agregar una opción EN VIVO: vale en borrador y con la pregunta abierta (quien ya votó conserva su voto)."""
    event = _event(event_id, db, staff)
    q = _question(db, event, qid, lock=True)
    if q.kind == "yes_no":
        raise HTTPException(status_code=400, detail="Una pregunta de sí o no no admite más opciones")
    if q.status == "closed":
        raise HTTPException(status_code=400, detail="La pregunta ya se cerró")
    opts, text = _options(q), " ".join(body.text.split())
    if not text:
        raise HTTPException(status_code=400, detail="Escribe la opción")
    if any(roulette._norm(o["text"]) == roulette._norm(text) for o in opts):
        raise HTTPException(status_code=409, detail="Esa opción ya está")
    if len(opts) >= MAX_OPTIONS:
        raise HTTPException(status_code=400, detail=f"Una pregunta admite máximo {MAX_OPTIONS} opciones")
    nxt = max((int(o["id"][1:]) for o in opts if o["id"][1:].isdigit()), default=0) + 1
    q.options_json = json.dumps(opts + [{"id": f"o{nxt}", "text": text}])
    audit_actions.record(db, staff, "update", "assembly_question", q.id, None, f"evento {event.id}: opción agregada ({q.status})")
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


class ReorderIn(BaseModel):
    ids: List[int] = Field(..., max_length=MAX_QUESTIONS)


@router.post("/events/{event_id}/assembly/questions/reorder")
def reorder(event_id: int, body: ReorderIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    rows = {q.id: q for q in db.query(AssemblyQuestion).filter(AssemblyQuestion.event_id == event.id)}
    order = [i for i in dict.fromkeys(body.ids) if i in rows] + [i for i in rows if i not in body.ids]
    for pos, qid in enumerate(order):
        rows[qid].position = pos
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


@router.delete("/events/{event_id}/assembly/questions/{qid}")
def delete_question(event_id: int, qid: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    q = _question(db, event, qid, lock=True)
    if db.query(AssemblyVote.id).filter(AssemblyVote.question_id == q.id).first():
        raise HTTPException(status_code=400, detail="Esa pregunta ya tiene votos: no se puede borrar")
    db.delete(q)
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


def _live_quorum(db: Session, event: Event) -> tuple:
    voters = _voters(db, event.id)
    where = presence(voters, _present_ids(db, event))
    return voters, where, _quorum(voters, where, _settings(_cfg(db, event)))


@router.post("/events/{event_id}/assembly/questions/{qid}/open")
def open_question(event_id: int, qid: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    q = _question(db, event, qid, lock=True)
    if q.status != "draft":
        raise HTTPException(status_code=400, detail="Esa pregunta ya se abrió")
    q.status, q.opened_at = "open", utcnow()
    audit_actions.record(db, staff, "open", "assembly_question", q.id, None, f"evento {event.id}")
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


@router.post("/events/{event_id}/assembly/questions/{qid}/close")
def close_question(event_id: int, qid: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    q = _question(db, event, qid, lock=True)
    if q.status != "open":
        raise HTTPException(status_code=400, detail="Esa pregunta no está abierta")
    _voters_, _where, quorum = _live_quorum(db, event)
    votes = db.query(AssemblyVote).filter(AssemblyVote.question_id == q.id).all()
    result = _tally(q, votes, quorum)
    result["quorum"] = {k: quorum[k] for k in ("weight_percent", "people_percent", "present_weight", "total_weight", "present_people", "total_people", "reached")}
    q.status, q.closed_at, q.result_json = "closed", utcnow(), json.dumps(result)
    audit_actions.record(db, staff, "close", "assembly_question", q.id, None, f"evento {event.id}: {result['cast_votes']} voto(s), {result['annulled']} anulado(s)")
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


# ------------------------------------------------------------------ votar
def _check_choice(q: AssemblyQuestion, options: list) -> list:
    valid = {o["id"] for o in _options(q)}
    chosen = [o for o in dict.fromkeys(str(x) for x in (options or [])) if o in valid]
    if not chosen or len(chosen) != len(set(str(x) for x in (options or []))):
        raise HTTPException(status_code=400, detail="Elige una opción de la lista")
    if q.kind != "multiple" and len(chosen) != 1:
        raise HTTPException(status_code=400, detail="En esta pregunta se elige una sola opción")
    return chosen


def cast(db: Session, event: Event, q: AssemblyQuestion, caster: AssemblyVoter, options: list, *, via: str, include_proxies: bool = True, geo_ok: bool = True, geo_reason: str = "",
         lat=None, lng=None, operator_id: Optional[int] = None) -> dict:
    """Registra el voto de `caster` y, si lleva poderes, el de sus representados que no estén presentes y no hayan votado. Devuelve {own, proxies, skipped, annulled}."""
    if q.status != "open":
        raise HTTPException(status_code=400, detail="Esa votación no está abierta")
    chosen = _check_choice(q, options)
    voters = _voters(db, event.id)
    where = presence(voters, _present_ids(db, event))
    targets = [caster]
    if caster.proxy_voter_id is not None and where.get(caster.id) != "present" and via != "operator":
        holder_here = where.get(caster.id) == "proxy"
        if holder_here:
            raise HTTPException(status_code=400, detail="Le diste poder a otra persona que ya está en la asamblea: ella vota por ti. Si vas a votar tú, pide en la mesa que quiten el poder.")
    if include_proxies:
        targets += [v for v in voters if v.proxy_voter_id == caster.id and where.get(v.id) != "present"]
    done = {r[0] for r in db.query(AssemblyVote.voter_id).filter(AssemblyVote.question_id == q.id, AssemblyVote.voter_id.in_([t.id for t in targets]))}
    if caster.id in done and all(t.id in done for t in targets):
        raise HTTPException(status_code=409, detail="Ya votaste en esta pregunta")
    made = {"own": False, "proxies": 0, "annulled": not geo_ok}
    try:
        for t in targets:
            if t.id in done:
                continue
            mine = t.id == caster.id
            db.add(AssemblyVote(question_id=q.id, voter_id=t.id, cast_by_voter_id=caster.id, options_json=json.dumps(chosen), weight=_own(t), via=via if mine else "proxy",
                                status="valid" if geo_ok else "annulled", annul_reason=None if geo_ok else geo_reason[:120], lat=lat, lng=lng, operator_id=operator_id, created_at=utcnow()))
            if mine:
                made["own"] = True
            else:
                made["proxies"] += 1
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya votaste en esta pregunta") from None
    _forget(event.id)
    _MINE.pop(caster.token, None)
    return made


class OperatorVoteIn(BaseModel):
    voter_id: int
    options: List[str] = Field(..., max_length=MAX_OPTIONS)


@router.post("/events/{event_id}/assembly/questions/{qid}/vote")
def operator_vote(event_id: int, qid: int, body: OperatorVoteIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """Voto de quien no tiene celular, digitado por el operador. No aplica el área delimitada (la persona está en la mesa)."""
    event = _event(event_id, db, staff)
    q = _question(db, event, qid)
    voter = _voter(db, event, body.voter_id)
    made = cast(db, event, q, voter, body.options, via="operator", operator_id=staff.id)
    audit_actions.record(db, staff, "vote", "assembly_question", q.id, None, f"evento {event.id}: voto por el operador (+{made['proxies']} por poder)")
    db.commit()
    return _json({**_overview(db, event, request), "cast": made})


# ------------------------------------------------------------------ acta
def acta_pdf(event_name: str, when: str, quorum: dict, questions: list, nominal: dict) -> bytes:
    doc = Doc(f"Acta de votaciones - {event_name}")
    title = "ACTA DE VOTACIONES"
    doc.text((PAGE_W - text_width(title, 15, True)) / 2, doc.y - 16, title, 15, bold=True)
    doc.y -= 34
    doc.paragraph(event_name, 12, bold=True, gap=2)
    doc.paragraph(f"Generada el {when}", 9, gray=0.35, gap=10)
    doc.paragraph("Quórum", 11, bold=True, gap=2)
    doc.paragraph(f"Presentes y representados: {quorum['present_people']} de {quorum['total_people']} personas ({quorum['people_percent']:g} %), que suman {quorum['present_weight']:g} de "
                  f"{quorum['total_weight']:g} en coeficientes ({quorum['weight_percent']:g} %). Por poder: {quorum['by_proxy_people']} persona(s). "
                  f"Quórum {'ALCANZADO' if quorum['reached'] else 'NO alcanzado'} (se exige más del {quorum['required']:g} % por {'coeficientes' if quorum['basis'] == 'weight' else 'personas'}).", 10, gap=12)
    for i, q in enumerate(questions, start=1):
        r = q["result"] or {}
        doc.need(90)
        doc.paragraph(f"{i}. {q['text']}", 11, bold=True, gap=2)
        state = {"draft": "No se abrió", "open": "ABIERTA (resultado parcial)", "closed": "Cerrada"}[q["status"]]
        doc.paragraph(f"{q['kind_label']} · {q['majority_label']}{' (' + format(q['majority_percent'], 'g') + ' %)' if q['majority'] == 'qualified' else ''} · {'voto secreto' if q['secret'] else 'voto nominal'} · {state}", 9, gray=0.35, gap=4)
        if q["status"] == "draft":
            doc.y -= 6
            continue
        widths, aligns = [251, 90, 80, 90], ["l", "r", "r", "r"]
        doc.table_row(["Opción", "Votos", "Coeficiente", "% de lo votado"], widths, aligns, bold=True, shade=True)
        for o in r.get("options", []):
            doc.table_row([o["text"], str(o["votes"]), f"{o['weight']:g}", f"{o['percent']:g} %"], widths, aligns)
        doc.y -= 4
        doc.paragraph(f"Votos válidos: {r.get('cast_votes', 0)} (coeficiente {r.get('cast_weight', 0):g}). Anulados: {r.get('annulled', 0)}. Resultado: {r.get('decision', '')}.", 10, bold=True, gap=4)
        rows = nominal.get(q["id"])
        if rows:
            doc.paragraph("Votos nominales", 9, bold=True, gap=1)
            w2, a2 = [90, 181, 110, 60, 70], ["l", "l", "l", "r", "l"]
            doc.table_row(["Unidad", "Nombre", "Voto", "Coef.", "Vía"], w2, a2, size=8, bold=True, shade=True)
            for unit, name, choice, weight, via in rows:
                doc.table_row([unit, name, choice, f"{weight:g}", via], w2, a2, size=8)
        doc.y -= 12
    return doc.render()


def _acta_designed(db: Session, event: Event, when: str, data: dict, nominal: dict) -> Optional[bytes]:
    """El acta con la plantilla «Acta de asamblea» del diseñador de PDF del CRM (la predeterminada, o la primera). None = no hay plantilla con diseño (o no se pudo armar): sale el acta sencilla."""
    try:
        from app.crm import quote_layout
        from app.crm import quotes as crm_quotes
        from app.models import Tenant
        default = crm_quotes.default_template(db, "act")
        tpl = crm_quotes.serialize_template(default) if default else next(iter(crm_quotes.list_templates(db, "act")), None)
        if not tpl or not tpl.get("layout"):
            return None
        q = data["quorum"]
        tenant = db.get(Tenant, event.tenant_id)
        act = {"event_name": event.name, "client": tenant.name if tenant else "", "when": when, "body": core.acta_body(q, data["questions"], nominal),
               "quorum_text": ("Alcanzado" if q["reached"] else "No alcanzado") + f" ({format(q['weight_percent'] if q['basis'] == 'weight' else q['people_percent'], 'g')} %)",
               "present_text": f"{q['present_people']} de {q['total_people']} personas"}
        today = utcnow().date().isoformat()
        return quote_layout.render(tpl["layout"], quote_layout.act_doc(act), get_storage().get, {}, today, quote_layout.act_context(act, today))
    except Exception:  # noqa: BLE001 — una plantilla dañada no deja a la asamblea sin acta
        log.error("acta con plantilla: no se pudo armar; sale la sencilla (evento %s)", event.id, exc_info=True)
        return None


@router.get("/events/{event_id}/assembly/acta.pdf")
def acta(event_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = _event(event_id, db, staff)
    data = _overview(db, event, request)
    voters = {v.id: v for v in _voters(db, event.id)}
    nominal: dict = {}
    qs = {q.id: q for q in db.query(AssemblyQuestion).filter(AssemblyQuestion.event_id == event.id)}
    for qid, votes in _votes_for(db, [i for i, q in qs.items() if not q.secret and q.status != "draft"]).items():
        texts = {o["id"]: o["text"] for o in _options(qs[qid])}
        nominal[qid] = [((voters[v.voter_id].unit or "") if v.voter_id in voters else "", (voters[v.voter_id].name or "") if v.voter_id in voters else "",
                         ("ANULADO: " + (v.annul_reason or "")) if v.status == "annulled" else ", ".join(texts.get(o, o) for o in json.loads(v.options_json)), f(v.weight), VIA_LABEL.get(v.via, v.via))
                        for v in votes]
    when = to_local(utcnow()).strftime("%d/%m/%Y %H:%M")
    pdf = _acta_designed(db, event, when, data, nominal) or acta_pdf(event.name, when, data["quorum"], data["questions"], nominal)
    audit_actions.record(db, staff, "export", "assembly_acta", event.id, None, f"evento {event.id}")
    db.commit()
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="acta-asamblea-{event.id}.pdf"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ pantallas públicas (copia en memoria del proceso)
_IDLE = display_rest.IdleClock(time.monotonic)          # por evento: hace cuánto no hay una votación abierta (para el reposo de las pantallas)
_FRESH: dict = {}         # event_id -> último «consulta ya» atendido (tope: uno cada 5 s por evento)
_SNAP: dict = {}          # event_id -> (vence, datos compartidos)
_TOKENS: dict = {}        # (tipo, token) -> (vence, datos)
_MINE: dict = {}          # token de votante -> (vence, {pregunta: ya votó})
SNAP_LIVE, SNAP_IDLE, TOKEN_TTL, MINE_TTL = 2.0, 10.0, 300.0, 20.0


def _forget(event_id: int) -> None:
    _SNAP.pop(event_id, None)


def _snapshot(db: Session, event_id: int, fresh: bool = False) -> Optional[dict]:
    now = time.monotonic()
    if fresh and now - _FRESH.get(event_id, 0.0) > 5.0:          # alguien tocó una pantalla en reposo: se lee la base ya (como mucho una vez cada 5 s por evento)
        _FRESH[event_id] = now
        _SNAP.pop(event_id, None)
    hit = _SNAP.get(event_id)
    if hit and hit[0] > now:
        return hit[1]
    event = db.get(Event, event_id)
    if event is None or event.archived_at is not None or event.data_archived_at is not None:
        _SNAP[event_id] = (now + SNAP_IDLE, None)
        return None
    settings = _settings(db.query(AssemblyConfig).filter_by(event_id=event_id).first())
    voters = _voters(db, event_id)
    where = presence(voters, _present_ids(db, event))
    quorum = _quorum(voters, where, settings)
    questions = db.query(AssemblyQuestion).filter(AssemblyQuestion.event_id == event_id, AssemblyQuestion.status != "draft").order_by(AssemblyQuestion.position, AssemblyQuestion.id).all()
    votes = _votes_for(db, [q.id for q in questions])
    shown = [question_json(q, votes[q.id], quorum, public=True) for q in questions]
    live = any(q["status"] == "open" for q in shown)
    data = {"event_name": event.name, "quorum": {k: quorum[k] for k in ("weight_percent", "people_percent", "present_people", "total_people", "reached", "required", "basis")},
            "questions": shown, "geo": settings["geo"]["enabled"], "holders": {v.id: where[v.id] for v in voters}, "live": live, "event_status": event.status}
    rest = display_rest.cadence(live=live, event_status=event.status, idle_seconds=_IDLE.seconds_idle(event_id, live))["rest"]
    _SNAP[event_id] = (now + (SNAP_LIVE if live else (display_rest.REST if rest else SNAP_IDLE)), data)
    if len(_SNAP) > 500:
        for k in [k for k, v in _SNAP.items() if v[0] <= now]:
            _SNAP.pop(k, None)
    return data


def _token(db: Session, token: str, kind: str) -> dict:
    now = time.monotonic()
    hit = _TOKENS.get((kind, token))
    if hit and hit[0] > now:
        if hit[1] is None:
            raise HTTPException(status_code=404, detail="No disponible")
        return hit[1]
    data = None
    if kind == "display":
        cfg = db.query(AssemblyConfig).filter(AssemblyConfig.display_token == token).first()
        data = {"event_id": cfg.event_id} if cfg is not None else None
    else:
        v = db.query(AssemblyVoter).filter(AssemblyVoter.token == token).first()
        data = {"event_id": v.event_id, "voter_id": v.id} if v is not None else None
    if len(_TOKENS) > 30000:
        _TOKENS.clear()
    _TOKENS[(kind, token)] = (now + (TOKEN_TTL if data else 20.0), data)
    if data is None:
        raise HTTPException(status_code=404, detail="No disponible")
    return data


def _public(snap: dict, event_id: int) -> dict:
    pace = display_rest.cadence(live=snap["live"], event_status=snap["event_status"], idle_seconds=_IDLE.seconds_idle(event_id, snap["live"]))
    return {**{k: v for k, v in snap.items() if k not in ("holders", "live", "event_status")}, "poll": pace["poll"], "rest": pace["rest"]}


def _page(request: Request, name: str, context: dict) -> HTMLResponse:
    from app.main import templates          # import tardío: main.py importa este módulo
    return templates.TemplateResponse(request=request, name=name, context=context)


_GONE = "<h3 style='font-family:sans-serif;text-align:center;margin-top:20vh'>Pantalla no disponible</h3>"


def _voter_view(db: Session, token: str, fresh: bool = False) -> tuple:
    info = _token(db, token, "voter")
    snap = _snapshot(db, info["event_id"], fresh)
    if snap is None:
        raise HTTPException(status_code=404, detail="No disponible")
    now = time.monotonic()
    hit = _MINE.get(token)
    open_ids = [q["id"] for q in snap["questions"] if q["status"] == "open"]
    if hit is None or hit[0] <= now or hit[1]["open"] != open_ids:
        me = db.get(AssemblyVoter, info["voter_id"])
        if me is None:
            raise HTTPException(status_code=404, detail="No disponible")
        reps = db.query(AssemblyVoter).filter(AssemblyVoter.proxy_voter_id == me.id).all()
        voted = {r[0] for r in db.query(AssemblyVote.question_id).filter(AssemblyVote.voter_id == me.id, AssemblyVote.question_id.in_(open_ids))} if open_ids else set()
        holder = db.get(AssemblyVoter, me.proxy_voter_id) if me.proxy_voter_id else None
        mine = {"open": open_ids, "voted": sorted(voted), "name": me.name or "", "unit": me.unit or "", "weight": f(_own(me)),
                "represents": [{"unit": r.unit or "", "name": r.name or "", "weight": f(_own(r)), "present": snap["holders"].get(r.id) == "present"} for r in reps],
                "gave_proxy_to": (holder.name or holder.unit or "otra persona") if holder is not None else None}
        if len(_MINE) > 30000:
            _MINE.clear()
        _MINE[token] = (now + MINE_TTL, mine)
        hit = _MINE[token]
    return info, snap, hit[1]


@public_router.get("/asamblea/v/{token}", response_class=HTMLResponse)
def voter_page(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        _info, snap, _mine = _voter_view(db, token)
    except HTTPException:
        return HTMLResponse(_GONE, status_code=404)
    return _page(request, "asamblea_voto.html", {"token": token, "event_name": snap["event_name"]})


@public_router.get("/asamblea/v/{token}/state")
def voter_state(token: str, fresh: bool = False, db: Session = Depends(get_db)):
    info, snap, mine = _voter_view(db, token, fresh)
    return JSONResponse({**_public(snap, info["event_id"]), "me": {k: v for k, v in mine.items() if k != "open"}}, headers={"Cache-Control": "no-store"})


class VoteIn(BaseModel):
    question_id: int
    options: List[str] = Field(..., max_length=MAX_OPTIONS)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    accuracy: Optional[float] = Field(None, ge=0)


@public_router.post("/asamblea/v/{token}/vote")
def voter_vote(token: str, body: VoteIn, db: Session = Depends(get_db)):
    info = _token(db, token, "voter")
    event = db.get(Event, info["event_id"])
    if event is None or event.archived_at is not None or event.data_archived_at is not None:
        raise HTTPException(status_code=404, detail="No disponible")
    me = db.get(AssemblyVoter, info["voter_id"])
    q = db.query(AssemblyQuestion).filter(AssemblyQuestion.id == body.question_id, AssemblyQuestion.event_id == event.id).first()
    if me is None or q is None:
        raise HTTPException(status_code=404, detail="Esa votación no existe")
    geo = _settings(db.query(AssemblyConfig).filter_by(event_id=event.id).first())["geo"]
    ok, reason = core.inside_area(geo, body.lat, body.lng, body.accuracy)
    made = cast(db, event, q, me, body.options, via="phone", geo_ok=ok, geo_reason=reason, lat=body.lat if geo["enabled"] else None, lng=body.lng if geo["enabled"] else None)
    info, snap, mine = _voter_view(db, token)
    msg = ("Tu voto quedó ANULADO: " + ("no pudimos saber dónde estás." if reason == "sin ubicación" else "estás fuera del área de la asamblea.")) if not ok else \
        ("Voto registrado" + (f" (y {made['proxies']} por poder)" if made["proxies"] else "") + ".")
    return JSONResponse({**_public(snap, info["event_id"]), "me": {k: v for k, v in mine.items() if k != "open"}, "cast": made, "message": msg}, headers={"Cache-Control": "no-store"})


@public_router.get("/asamblea/{token}", response_class=HTMLResponse)
def display_page(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        snap = _snapshot(db, _token(db, token, "display")["event_id"])
    except HTTPException:
        snap = None
    if snap is None:
        return HTMLResponse(_GONE, status_code=404)
    return _page(request, "asamblea_display.html", {"token": token, "event_name": snap["event_name"]})


@public_router.get("/asamblea/{token}/state")
def display_state(token: str, fresh: bool = False, db: Session = Depends(get_db)):
    event_id = _token(db, token, "display")["event_id"]
    snap = _snapshot(db, event_id, fresh)
    if snap is None:
        raise HTTPException(status_code=404, detail="Pantalla no disponible")
    return JSONResponse(_public(snap, event_id), headers={"Cache-Control": "no-store"})
