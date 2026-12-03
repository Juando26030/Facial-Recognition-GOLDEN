"""Polla de pronósticos (docs/30, fase 7): servicio del menú para cualquier deporte o concurso (fútbol, baloncesto, realities, votaciones internas…). Solo en la nube.

Personal (coordinador en adelante, personal de la empresa), bajo /api/pools:
  GET /api/pools · POST /api/pools                         lista y crear
  GET /api/pools/{id} · PUT /api/pools/{id}                detalle (fases, enfrentamientos, participantes, tabla, ajustes) y editar nombre, estado y reglas
  POST /api/pools/{id}/phases · PUT/DELETE …/phases/{pid}  fases con su bono
  POST /api/pools/{id}/matches · PUT/DELETE …/matches/{mid}   enfrentamientos (A contra B, o lista de opciones para preguntas especiales y trivia)
  PUT  /api/pools/{id}/matches/{mid}/result               cargar o corregir el resultado: recalcula los puntos y la tabla EN ESE MOMENTO (no en cada vista)
  POST /api/pools/{id}/groups · DELETE …/groups/{gid}      subgrupos privados con su código
  POST /api/pools/{id}/participants/from-event             inscribe a los asistentes del evento ligado (sin la persona de prueba)
  PUT  /api/pools/{id}/participants/{pid}                  marcar pagó / no pagó (pago en efectivo) · DELETE: quitar
  POST /api/pools/{id}/participants/send-links             manda a cada uno su enlace personal por correo (por la cola)

Público, sin sesión:
  GET  /polla/{token} · /polla/{token}/info                página de la polla: reglas, tabla e inscripción
  POST /polla/{token}/join                                 inscribirse (nombre, documento, correo y código de subgrupo opcional) → enlace personal
  POST /polla/{token}/recover                              «perdí mi enlace»: se reenvía al correo inscrito
  GET  /polla/p/{ptoken} · /polla/p/{ptoken}/state         mis pronósticos, la tabla y, si hay cobro, cómo pagar
  POST /polla/p/{ptoken}/predict                           guardar un pronóstico (hasta X minutos antes de la hora); con `joker` pone ahí el comodín de la fase
  POST /polla/p/{ptoken}/check-payment                     consulta en Wompi si la inscripción ya quedó paga

Cobro: sin cobro, o inscripción por Wompi con la cuenta de cobro elegida (o la de Golden). El pago se confirma consultando la referencia en Wompi cuando la persona vuelve o pulsa
«Ya pagué» (nada consulta por su cuenta). Sin pagar no se puede pronosticar. Los pronósticos de los demás solo se ven cuando el enfrentamiento ya cerró.
Costo de nube: las páginas públicas no sondean; la tabla está guardada en `pool_participants` y la página de la polla sale de una copia en memoria de 30 s. El documento va cifrado."""
import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import audit_actions, jobs, payment_accounts, pool_core as core, pool_mail, publicurl, secretkey, security, testperson, wompi
from app.auth import require_platform_role, scope_events_query
from app.database import get_db
from app.models import Event, EventAttendee, PaymentAccount, Pool, PoolGroup, PoolMatch, PoolParticipant, PoolPhase, PoolPrediction, StaffUser, User
from app.timeutil import local_to_utc, to_local, utcnow

router = APIRouter()
public_router = APIRouter()
STAFF = require_platform_role("coordinador")
STATUSES = ("draft", "open", "closed")
STATUS_LABEL = {"draft": "Borrador", "open": "Abierta", "closed": "Cerrada"}
KIND_LABEL = {"versus": "A contra B (marcador)", "options": "Pregunta especial (una opción correcta)", "trivia": "Trivia"}
MAX_MATCHES, MAX_PARTICIPANTS, MAX_OPTIONS = 600, 20000, 40
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _json(data, status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


def _clean(v, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit]


# ------------------------------------------------------------------ ajustes
def settings_of(pool: Pool) -> dict:
    raw = json.loads(pool.settings_json) if pool.settings_json else {}
    pts = {**core.DEFAULT_POINTS, **(raw.get("points") or {})}
    fee = raw.get("fee") or {}
    tb = [t for t in (raw.get("tiebreak") or core.DEFAULT_TIEBREAK) if t in core.TIEBREAKS] or list(core.DEFAULT_TIEBREAK)
    return {"points": {"exact": int(pts["exact"]), "diff": int(pts["diff"]), "winner": int(pts["winner"]), "joker": bool(pts["joker"])}, "close_minutes": int(raw.get("close_minutes", 10)),
            "tiebreak": tb + [t for t in core.TIEBREAKS if t not in tb], "fee": {"enabled": bool(fee.get("enabled")), "amount": int(fee.get("amount") or 0), "account_id": fee.get("account_id")},
            "public_join": bool(raw.get("public_join", True)), "prize": _clean(raw.get("prize"), 300)}


def _doc_hash(pool_id: int, doc: str) -> str:
    clean = "".join(ch for ch in str(doc or "").upper() if ch.isalnum())
    return hmac.new(secretkey.secret_key().encode(), f"pool:{pool_id}:{clean}".encode(), hashlib.sha256).hexdigest()


def _opts(m: PoolMatch) -> list:
    return json.loads(m.options_json or "[]")


def _result(m: PoolMatch) -> Optional[dict]:
    return json.loads(m.result_json) if m.result_json else None


def match_json(m: PoolMatch, s: dict, now: Optional[datetime] = None) -> dict:
    res = _result(m)
    return {"id": m.id, "phase_id": m.phase_id, "kind": m.kind, "title": m.title or (f"{m.home} vs {m.away}" if m.kind == "versus" else ""), "home": m.home or "", "away": m.away or "",
            "options": _opts(m), "points": m.points, "starts_at": to_local(m.starts_at).strftime("%Y-%m-%dT%H:%M") if m.starts_at else None,
            "starts_text": to_local(m.starts_at).strftime("%d/%m/%Y %H:%M") if m.starts_at else "", "result": res,
            "open": core.is_open(m.starts_at, s["close_minutes"], now or utcnow(), res is not None)}


# ------------------------------------------------------------------ puntos y tabla (se recalcula al cargar un resultado)
def recompute(db: Session, pool: Pool) -> None:
    """Vuelve a calcular los puntos de TODOS los pronósticos de la polla y los totales de cada participante. Se llama al guardar un resultado o al cambiar las reglas de puntos."""
    s = settings_of(pool)
    matches = {m.id: m for m in db.query(PoolMatch).filter(PoolMatch.pool_id == pool.id)}
    phases = {p.id: p for p in db.query(PoolPhase).filter(PoolPhase.pool_id == pool.id)}
    people = {p.id: p for p in db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id)}
    totals = {pid: {"points": 0, "exact": 0, "hits": 0, "phase": {}} for pid in people}
    played = {}                                           # fase -> versus ya jugados
    for m in matches.values():
        if m.kind == "versus" and m.result_json and m.phase_id:
            played.setdefault(m.phase_id, set()).add(m.id)
    preds = db.query(PoolPrediction).filter(PoolPrediction.match_id.in_(list(matches))).all() if matches else []
    for p in preds:
        m = matches[p.match_id]
        sc = core.score(kind=m.kind, result=_result(m), guess=json.loads(p.guess_json), points=s["points"], match_points=m.points, joker=bool(p.joker))
        p.points, p.hit = sc["points"], sc["hit"] or None
        t = totals.get(p.participant_id)
        if t is None:
            continue
        t["points"] += sc["points"]
        t["exact"] += 1 if sc["hit"] == "exact" else 0
        t["hits"] += 1 if sc["hit"] else 0
        if m.kind == "versus" and m.result_json and m.phase_id and sc["hit"]:
            t["phase"].setdefault(m.phase_id, set()).add(m.id)
    for pid, t in totals.items():
        bonus = sum(core.phase_bonus([mid in t["phase"].get(ph, set()) for mid in mids], phases[ph].bonus_points) for ph, mids in played.items() if ph in phases)
        person = people[pid]
        person.points, person.exact_count, person.hit_count = t["points"] + bonus, t["exact"], t["hits"]
    _forget(pool.id)


def table(db: Session, pool: Pool, group_id: Optional[int] = None, limit: int = 500) -> list:
    q = db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id)
    if settings_of(pool)["fee"]["enabled"]:
        q = q.filter(PoolParticipant.paid.is_(True))
    if group_id:
        q = q.filter(PoolParticipant.group_id == group_id)
    rows = [{"id": p.id, "name": p.name, "points": p.points, "exact": p.exact_count, "hits": p.hit_count, "joined": p.id} for p in q.all()]
    return [{k: r[k] for k in ("id", "name", "points", "exact", "hits", "place")} for r in core.rank(rows, settings_of(pool)["tiebreak"])[:limit]]


# ------------------------------------------------------------------ personal
def _pool(db: Session, pool_id: int, lock: bool = False) -> Pool:
    q = db.query(Pool).filter(Pool.id == pool_id, Pool.archived_at.is_(None))
    pool = (q.with_for_update() if lock else q).first()
    if pool is None:
        raise HTTPException(status_code=404, detail="Esa polla no existe")
    return pool


def _detail(db: Session, pool: Pool, request: Request) -> dict:
    s = settings_of(pool)
    base = publicurl.base(str(request.base_url))
    phases = db.query(PoolPhase).filter(PoolPhase.pool_id == pool.id).order_by(PoolPhase.position, PoolPhase.id).all()
    matches = db.query(PoolMatch).filter(PoolMatch.pool_id == pool.id).order_by(PoolMatch.starts_at.is_(None), PoolMatch.starts_at, PoolMatch.position, PoolMatch.id).all()
    groups = db.query(PoolGroup).filter(PoolGroup.pool_id == pool.id).order_by(PoolGroup.name).all()
    people = db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id).order_by(PoolParticipant.name).limit(2000).all()
    counts = dict(db.query(PoolPrediction.participant_id, func.count(PoolPrediction.id)).join(PoolMatch, PoolMatch.id == PoolPrediction.match_id).filter(PoolMatch.pool_id == pool.id)
                  .group_by(PoolPrediction.participant_id).all())
    gname = {g.id: g.name for g in groups}
    event = db.get(Event, pool.event_id) if pool.event_id else None
    accounts = db.query(PaymentAccount).filter(PaymentAccount.active.is_(True)).order_by(PaymentAccount.id).all()
    return {"id": pool.id, "name": pool.name, "description": pool.description or "", "status": pool.status, "status_label": STATUS_LABEL[pool.status], "url": f"{base}/polla/{pool.token}" if base else None,
            "event": {"id": event.id, "name": event.name} if event else None, "settings": s,
            "phases": [{"id": p.id, "name": p.name, "bonus_points": p.bonus_points} for p in phases], "matches": [match_json(m, s) for m in matches],
            "groups": [{"id": g.id, "name": g.name, "code": g.code} for g in groups],
            "participants": [{"id": p.id, "name": p.name, "email": p.email or "", "group": gname.get(p.group_id, ""), "paid": bool(p.paid), "points": p.points, "predictions": int(counts.get(p.id, 0)),
                              "url": f"{base}/polla/p/{p.token}" if base else None} for p in people],
            "participants_total": db.query(func.count(PoolParticipant.id)).filter(PoolParticipant.pool_id == pool.id).scalar() or 0,
            "table": table(db, pool, limit=100), "kinds": [{"key": k, "label": KIND_LABEL[k]} for k in core.KINDS],
            "accounts": [{"id": a.id, "name": getattr(a, "name", None) or f"Cuenta {a.id}"} for a in accounts]}


@router.get("/pools")
def list_pools(db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pools = db.query(Pool).filter(Pool.archived_at.is_(None)).order_by(Pool.id.desc()).limit(200).all()
    counts = dict(db.query(PoolParticipant.pool_id, func.count(PoolParticipant.id)).group_by(PoolParticipant.pool_id).all()) if pools else {}
    return _json({"pools": [{"id": p.id, "name": p.name, "status": p.status, "status_label": STATUS_LABEL[p.status], "participants": int(counts.get(p.id, 0)),
                             "created": to_local(p.created_at).strftime("%d/%m/%Y")} for p in pools]})


class PoolIn(BaseModel):
    name: Optional[str] = Field(None, max_length=160)
    description: Optional[str] = Field(None, max_length=600)
    status: Optional[str] = None
    event_id: Optional[int] = None
    points_exact: Optional[int] = Field(None, ge=0, le=1000)
    points_diff: Optional[int] = Field(None, ge=0, le=1000)
    points_winner: Optional[int] = Field(None, ge=0, le=1000)
    joker: Optional[bool] = None
    close_minutes: Optional[int] = Field(None, ge=0, le=10080)
    tiebreak: Optional[List[str]] = Field(None, max_length=3)
    fee_enabled: Optional[bool] = None
    fee_amount: Optional[int] = Field(None, ge=0, le=100000000)
    fee_account_id: Optional[int] = None
    public_join: Optional[bool] = None
    prize: Optional[str] = Field(None, max_length=300)


def _apply_pool(db: Session, pool: Pool, body: PoolIn) -> bool:
    """Aplica lo enviado. Devuelve True si cambiaron las reglas de puntos (hay que recalcular)."""
    sent = body.model_dump(exclude_unset=True)
    s = settings_of(pool)
    before = dict(s["points"])
    if "name" in sent:
        name = _clean(body.name, 160)
        if not name:
            raise HTTPException(status_code=400, detail="Escribe el nombre de la polla")
        pool.name = name
    if "description" in sent:
        pool.description = _clean(body.description, 600) or None
    if "status" in sent and body.status:
        if body.status not in STATUSES:
            raise HTTPException(status_code=400, detail="Estado desconocido")
        pool.status = body.status
    if "event_id" in sent:
        if body.event_id and db.get(Event, body.event_id) is None:
            raise HTTPException(status_code=404, detail="Ese evento no existe")
        pool.event_id = body.event_id or None
    for key, field in (("exact", "points_exact"), ("diff", "points_diff"), ("winner", "points_winner")):
        if field in sent and getattr(body, field) is not None:
            s["points"][key] = int(getattr(body, field))
    if "joker" in sent and body.joker is not None:
        s["points"]["joker"] = bool(body.joker)
    if "close_minutes" in sent and body.close_minutes is not None:
        s["close_minutes"] = int(body.close_minutes)
    if "tiebreak" in sent and body.tiebreak:
        if any(t not in core.TIEBREAKS for t in body.tiebreak):
            raise HTTPException(status_code=400, detail="Criterio de desempate desconocido")
        s["tiebreak"] = list(dict.fromkeys(body.tiebreak))
    if "fee_enabled" in sent and body.fee_enabled is not None:
        s["fee"]["enabled"] = bool(body.fee_enabled)
    if "fee_amount" in sent and body.fee_amount is not None:
        s["fee"]["amount"] = int(body.fee_amount)
    if "fee_account_id" in sent:
        if body.fee_account_id and db.get(PaymentAccount, body.fee_account_id) is None:
            raise HTTPException(status_code=404, detail="Esa cuenta de cobro no existe")
        s["fee"]["account_id"] = body.fee_account_id or None
    if s["fee"]["enabled"] and s["fee"]["amount"] < 1500:
        raise HTTPException(status_code=400, detail="Con cobro, el valor de la inscripción debe ser de al menos $ 1.500")
    if "public_join" in sent and body.public_join is not None:
        s["public_join"] = bool(body.public_join)
    if "prize" in sent:
        s["prize"] = _clean(body.prize, 300)
    pool.settings_json = json.dumps(s)
    return before != s["points"]


@router.post("/pools")
def create_pool(body: PoolIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = Pool(name="", token=secrets.token_urlsafe(12), status="draft", created_by_id=staff.id, created_at=utcnow(), settings_json=None)
    if not _clean(body.name, 160):
        raise HTTPException(status_code=400, detail="Escribe el nombre de la polla")
    _apply_pool(db, pool, body)
    db.add(pool)
    db.flush()
    audit_actions.record(db, staff, "create", "pool", pool.id, pool.name, None)
    db.commit()
    return _json(_detail(db, pool, request))


@router.get("/pools/event-options")
def event_options(db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    """Los eventos que esta persona puede ligar a una polla (para elegirlo de una lista en vez de escribir su número): los suyos según `scope_events_query`, sin archivados, los más recientes primero."""
    rows = scope_events_query(db.query(Event.id, Event.name).filter(Event.archived_at.is_(None)), staff).order_by(Event.id.desc()).limit(200).all()
    return _json({"events": [{"id": i, "name": n} for i, n in rows]})


@router.get("/pools/{pool_id}")
def get_pool(pool_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    return _json(_detail(db, _pool(db, pool_id), request))


@router.put("/pools/{pool_id}")
def edit_pool(pool_id: int, body: PoolIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    if body.event_id and body.event_id != pool.event_id and scope_events_query(db.query(Event.id).filter(Event.id == body.event_id), staff).first() is None:
        raise HTTPException(status_code=404, detail="Ese evento no existe")          # un evento que no es suyo no se liga (ni se confirma que existe)
    if _apply_pool(db, pool, body):
        recompute(db, pool)
    audit_actions.record(db, staff, "update", "pool", pool.id, pool.name, f"estado {pool.status}")
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.delete("/pools/{pool_id}")
def archive_pool(pool_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    pool.archived_at, pool.status = utcnow(), "closed"
    audit_actions.record(db, staff, "archive", "pool", pool.id, pool.name, None)
    db.commit()
    _forget(pool.id)
    return _json({"result": "OK"})


class PhaseIn(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    bonus_points: Optional[int] = Field(None, ge=0, le=1000)


@router.post("/pools/{pool_id}/phases")
def add_phase(pool_id: int, body: PhaseIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    name = _clean(body.name, 120)
    if not name:
        raise HTTPException(status_code=400, detail="Escribe el nombre de la fase")
    n = db.query(PoolPhase).filter(PoolPhase.pool_id == pool.id).count()
    db.add(PoolPhase(pool_id=pool.id, name=name, position=n, bonus_points=int(body.bonus_points or 0)))
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.put("/pools/{pool_id}/phases/{phase_id}")
def edit_phase(pool_id: int, phase_id: int, body: PhaseIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    ph = db.query(PoolPhase).filter_by(id=phase_id, pool_id=pool.id).first()
    if ph is None:
        raise HTTPException(status_code=404, detail="Esa fase no existe")
    if body.name is not None and _clean(body.name, 120):
        ph.name = _clean(body.name, 120)
    if body.bonus_points is not None and body.bonus_points != ph.bonus_points:
        ph.bonus_points = int(body.bonus_points)
        db.flush()
        recompute(db, pool)
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.delete("/pools/{pool_id}/phases/{phase_id}")
def delete_phase(pool_id: int, phase_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    ph = db.query(PoolPhase).filter_by(id=phase_id, pool_id=pool.id).first()
    if ph is None:
        raise HTTPException(status_code=404, detail="Esa fase no existe")
    db.query(PoolMatch).filter(PoolMatch.phase_id == ph.id).update({"phase_id": None})
    db.delete(ph)
    db.flush()
    recompute(db, pool)
    db.commit()
    return _json(_detail(db, pool, request))


class MatchIn(BaseModel):
    kind: Optional[str] = None
    phase_id: Optional[int] = None
    title: Optional[str] = Field(None, max_length=300)
    home: Optional[str] = Field(None, max_length=120)
    away: Optional[str] = Field(None, max_length=120)
    options: Optional[List[str]] = Field(None, max_length=MAX_OPTIONS)
    points: Optional[int] = Field(None, ge=0, le=1000)
    starts_at: Optional[str] = None          # hora local «AAAA-MM-DDTHH:MM»; vacío = sin hora (cierra al cargar el resultado)


def _starts(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        return local_to_utc(datetime.fromisoformat(str(raw)[:16])).replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=400, detail="La fecha y hora no son válidas") from None


def _apply_match(db: Session, pool: Pool, m: PoolMatch, body: MatchIn, creating: bool) -> None:
    sent = body.model_dump(exclude_unset=True)
    if creating:
        m.kind = body.kind if body.kind in core.KINDS else "versus"
    if "phase_id" in sent:
        if body.phase_id and db.query(PoolPhase.id).filter_by(id=body.phase_id, pool_id=pool.id).first() is None:
            raise HTTPException(status_code=404, detail="Esa fase no existe")
        m.phase_id = body.phase_id or None
    if "starts_at" in sent:
        m.starts_at = _starts(body.starts_at)
    if m.kind == "versus":
        if creating or "home" in sent:
            m.home = _clean(body.home, 120)
        if creating or "away" in sent:
            m.away = _clean(body.away, 120)
        if not m.home or not m.away:
            raise HTTPException(status_code=400, detail="Escribe los dos nombres del enfrentamiento")
        m.title = _clean(body.title, 300) or None if (creating or "title" in sent) else m.title
    else:
        if creating or "title" in sent:
            m.title = _clean(body.title, 300)
        if not m.title:
            raise HTTPException(status_code=400, detail="Escribe la pregunta")
        if creating or "options" in sent:
            if m.result_json and not creating:
                raise HTTPException(status_code=400, detail="Ya tiene resultado: quítalo antes de cambiar las opciones")
            texts = [t for t in dict.fromkeys(_clean(t, 160) for t in (body.options or [])) if t]
            if len(texts) < 2:
                raise HTTPException(status_code=400, detail="Escribe al menos dos opciones")
            old = {o["text"]: o["id"] for o in json.loads(m.options_json or "[]")}
            nxt = max([int(i[1:]) for i in old.values() if i[1:].isdigit()] + [0])
            out = []
            for t in texts:
                if t in old:
                    out.append({"id": old[t], "text": t})
                else:
                    nxt += 1
                    out.append({"id": f"o{nxt}", "text": t})
            m.options_json = json.dumps(out)
        if creating or "points" in sent:
            m.points = int(body.points if body.points is not None else 3)


def _match(db: Session, pool: Pool, match_id: int, lock: bool = False) -> PoolMatch:
    q = db.query(PoolMatch).filter(PoolMatch.id == match_id, PoolMatch.pool_id == pool.id)
    m = (q.with_for_update() if lock else q).first()
    if m is None:
        raise HTTPException(status_code=404, detail="Ese enfrentamiento no existe")
    return m


@router.post("/pools/{pool_id}/matches")
def add_match(pool_id: int, body: MatchIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    n = db.query(PoolMatch).filter(PoolMatch.pool_id == pool.id).count()
    if n >= MAX_MATCHES:
        raise HTTPException(status_code=400, detail=f"Una polla admite máximo {MAX_MATCHES} enfrentamientos")
    m = PoolMatch(pool_id=pool.id, position=n, points=0, created_at=utcnow())
    _apply_match(db, pool, m, body, creating=True)
    db.add(m)
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.put("/pools/{pool_id}/matches/{match_id}")
def edit_match(pool_id: int, match_id: int, body: MatchIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    m = _match(db, pool, match_id, lock=True)
    old_points, old_phase = m.points, m.phase_id
    _apply_match(db, pool, m, body, creating=False)
    if m.result_json and (m.points != old_points or m.phase_id != old_phase):
        db.flush()
        recompute(db, pool)
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.delete("/pools/{pool_id}/matches/{match_id}")
def delete_match(pool_id: int, match_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    m = _match(db, pool, match_id, lock=True)
    had = bool(m.result_json)
    db.delete(m)
    db.flush()
    if had:
        recompute(db, pool)
    audit_actions.record(db, staff, "delete", "pool_match", match_id, None, f"polla {pool.id}")
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


class ResultIn(BaseModel):
    home: Optional[int] = Field(None, ge=0, le=999)
    away: Optional[int] = Field(None, ge=0, le=999)
    option: Optional[str] = Field(None, max_length=12)
    clear: bool = False


@router.put("/pools/{pool_id}/matches/{match_id}/result")
def set_result(pool_id: int, match_id: int, body: ResultIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id, lock=True)
    m = _match(db, pool, match_id, lock=True)
    if body.clear:
        m.result_json = None
    elif m.kind == "versus":
        if body.home is None or body.away is None:
            raise HTTPException(status_code=400, detail="Escribe el marcador de los dos")
        m.result_json = json.dumps({"home": int(body.home), "away": int(body.away)})
    else:
        if body.option not in {o["id"] for o in _opts(m)}:
            raise HTTPException(status_code=400, detail="Elige la opción correcta de la lista")
        m.result_json = json.dumps({"option": body.option})
    db.flush()
    recompute(db, pool)
    audit_actions.record(db, staff, "update", "pool_result", m.id, None, f"polla {pool.id}: resultado {'quitado' if body.clear else 'cargado'}")
    db.commit()
    return _json(_detail(db, pool, request))


class GroupIn(BaseModel):
    name: str = Field(..., max_length=120)


@router.post("/pools/{pool_id}/groups")
def add_group(pool_id: int, body: GroupIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    name = _clean(body.name, 120)
    if not name:
        raise HTTPException(status_code=400, detail="Escribe el nombre del subgrupo")
    db.add(PoolGroup(pool_id=pool.id, name=name, code=secrets.token_hex(3).upper()))
    db.commit()
    return _json(_detail(db, pool, request))


@router.delete("/pools/{pool_id}/groups/{group_id}")
def delete_group(pool_id: int, group_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    g = db.query(PoolGroup).filter_by(id=group_id, pool_id=pool.id).first()
    if g is None:
        raise HTTPException(status_code=404, detail="Ese subgrupo no existe")
    db.delete(g)
    db.commit()
    return _json(_detail(db, pool, request))


def _new_participant(db: Session, pool: Pool, name: str, doc: str, email: str, group_id: Optional[int] = None) -> PoolParticipant:
    p = PoolParticipant(pool_id=pool.id, name=name, email=email or None, doc_enc=doc or None, doc_hash=_doc_hash(pool.id, doc) if doc else None, token=secrets.token_urlsafe(16), group_id=group_id,
                        joined_at=utcnow())
    db.add(p)
    return p


@router.post("/pools/{pool_id}/participants/from-event")
def from_event(pool_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    """Inscribe a los asistentes del evento ligado a la polla (los que falten). El documento es su cédula del evento; no se inscribe la persona de prueba."""
    pool = _pool(db, pool_id, lock=True)
    event = db.get(Event, pool.event_id) if pool.event_id else None
    if event is None:
        raise HTTPException(status_code=400, detail="Esta polla no está ligada a ningún evento: elígelo en los ajustes")
    have = {r[0] for r in db.query(PoolParticipant.doc_hash).filter(PoolParticipant.pool_id == pool.id)}
    users = (db.query(User).join(EventAttendee, (EventAttendee.user_id == User.id) & (EventAttendee.tenant_id == User.tenant_id))
             .filter(EventAttendee.event_id == event.id, User.id != testperson.TEST_ID).order_by(User.last_name, User.first_name).limit(MAX_PARTICIPANTS).all())
    made = 0
    for u in users:
        if _doc_hash(pool.id, u.id) in have:
            continue
        _new_participant(db, pool, f"{u.first_name or ''} {u.last_name or ''}".strip() or "Participante", u.id, (u.email or "").strip() if _EMAIL.match((u.email or "").strip()) else "")
        made += 1
    audit_actions.record(db, staff, "create", "pool_participants", pool.id, None, f"polla {pool.id}: {made} inscrito(s) desde el evento {event.id}")
    db.commit()
    _forget(pool.id)
    return _json({**_detail(db, pool, request), "created": made})


class ParticipantIn(BaseModel):
    paid: Optional[bool] = None


@router.put("/pools/{pool_id}/participants/{participant_id}")
def edit_participant(pool_id: int, participant_id: int, body: ParticipantIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    p = db.query(PoolParticipant).filter_by(id=participant_id, pool_id=pool.id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="Ese participante no existe")
    if body.paid is not None:
        p.paid, p.paid_at = bool(body.paid), (utcnow() if body.paid else None)
        audit_actions.record(db, staff, "update", "pool_participant", p.id, None, f"polla {pool.id}: {'pagó' if body.paid else 'no ha pagado'} (marcado a mano)")
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.delete("/pools/{pool_id}/participants/{participant_id}")
def delete_participant(pool_id: int, participant_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    p = db.query(PoolParticipant).filter_by(id=participant_id, pool_id=pool.id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="Ese participante no existe")
    db.delete(p)
    audit_actions.record(db, staff, "delete", "pool_participant", participant_id, None, f"polla {pool.id}")
    db.commit()
    _forget(pool.id)
    return _json(_detail(db, pool, request))


@router.post("/pools/{pool_id}/participants/send-links")
def send_links(pool_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(STAFF)):
    pool = _pool(db, pool_id)
    day, sent, total = utcnow().date().isoformat(), 0, 0
    for p in db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id).all():
        total += 1
        if p.email and _EMAIL.match(p.email):
            jobs.enqueue(db, "pool_link_mail", {"participant_id": p.id}, dedupe_key=f"pool-link:{p.id}:{day}", max_attempts=3)
            sent += 1
    audit_actions.record(db, staff, "send", "pool_links", pool.id, None, f"polla {pool.id}: {sent} enlace(s) por correo")
    db.commit()
    jobs.kick()
    return _json({"queued": sent, "without_email": total - sent})


# ------------------------------------------------------------------ público
_INFO: dict = {}          # pool_id -> (vence, datos de la página de la polla)
_TOK: dict = {}           # token de polla -> (vence, pool_id | None)
INFO_TTL = 30.0


def _forget(pool_id: int) -> None:
    _INFO.pop(pool_id, None)


def _pool_by_token(db: Session, token: str) -> Pool:
    now = time.monotonic()
    hit = _TOK.get(token)
    pid = hit[1] if hit and hit[0] > now else None
    if hit is None or hit[0] <= now:
        row = db.query(Pool.id).filter(Pool.token == token, Pool.archived_at.is_(None)).first()
        pid = row[0] if row else None
        if len(_TOK) > 5000:
            _TOK.clear()
        _TOK[token] = (now + (300.0 if pid else 20.0), pid)
    pool = db.get(Pool, pid) if pid else None
    if pool is None or pool.archived_at is not None or pool.status == "draft":
        raise HTTPException(status_code=404, detail="Esa polla no está disponible")
    return pool


def _info(db: Session, pool: Pool) -> dict:
    now = time.monotonic()
    hit = _INFO.get(pool.id)
    if hit and hit[0] > now:
        return hit[1]
    s = settings_of(pool)
    phases = db.query(PoolPhase).filter(PoolPhase.pool_id == pool.id).order_by(PoolPhase.position, PoolPhase.id).all()
    matches = db.query(PoolMatch).filter(PoolMatch.pool_id == pool.id).order_by(PoolMatch.starts_at.is_(None), PoolMatch.starts_at, PoolMatch.position, PoolMatch.id).all()
    data = {"name": pool.name, "description": pool.description or "", "status": pool.status, "status_label": STATUS_LABEL[pool.status], "prize": s["prize"],
            "rules": {"points": s["points"], "close_minutes": s["close_minutes"]}, "fee": {"enabled": s["fee"]["enabled"], "amount": s["fee"]["amount"]}, "public_join": s["public_join"],
            "phases": [{"id": p.id, "name": p.name, "bonus_points": p.bonus_points} for p in phases], "matches": [match_json(m, s) for m in matches], "table": table(db, pool, limit=100),
            "participants": db.query(func.count(PoolParticipant.id)).filter(PoolParticipant.pool_id == pool.id).scalar() or 0, "has_groups": db.query(PoolGroup.id).filter(PoolGroup.pool_id == pool.id).first() is not None}
    if len(_INFO) > 500:
        _INFO.clear()
    _INFO[pool.id] = (now + INFO_TTL, data)
    return data


def _fresh_matches(info: dict, s: dict) -> list:
    """La copia en memoria dura 30 s: si «abierto» cambió por la hora, se corrige al vuelo (sin tocar la base)."""
    now = utcnow()
    out = []
    for m in info["matches"]:
        starts = local_to_utc(datetime.fromisoformat(m["starts_at"])).replace(tzinfo=None) if m["starts_at"] else None
        out.append({**m, "open": core.is_open(starts, s["close_minutes"], now, m["result"] is not None)})
    return out


def _page(request: Request, name: str, context: dict) -> HTMLResponse:
    from app.main import templates          # import tardío: main.py importa este módulo
    return templates.TemplateResponse(request=request, name=name, context=context)


_GONE = "<h3 style='font-family:sans-serif;text-align:center;margin-top:20vh'>Esta polla no está disponible</h3>"


def _participant(db: Session, ptoken: str) -> tuple:
    p = db.query(PoolParticipant).filter(PoolParticipant.token == ptoken).first()
    pool = db.get(Pool, p.pool_id) if p is not None else None
    if p is None or pool is None or pool.archived_at is not None or pool.status == "draft":
        raise HTTPException(status_code=404, detail="Este enlace ya no está disponible")
    return p, pool


def _checkout(db: Session, request: Request, pool: Pool, p: PoolParticipant, s: dict) -> Optional[dict]:
    """Datos para pagar la inscripción en Wompi (pago web con firma de integridad). None si no hay cobro, ya pagó o no hay llaves."""
    if not s["fee"]["enabled"] or p.paid:
        return None
    cfg = payment_accounts.cfg_for(db, s["fee"]["account_id"], False) or payment_accounts.cfg_for(db, s["fee"]["account_id"], True)
    if not cfg:
        return {"available": False}
    if not p.pay_ref:
        p.pay_ref = f"POLLA{pool.id}P{p.id}X{secrets.token_hex(4)}"
        db.commit()
    cents = int(s["fee"]["amount"]) * 100
    base = publicurl.base(str(request.base_url))
    query = urllib.parse.urlencode({"public-key": cfg["public_key"], "currency": "COP", "amount-in-cents": cents, "reference": p.pay_ref,
                                    "signature:integrity": wompi.integrity_signature(p.pay_ref, cents, "COP", cfg["integrity_secret"]), "redirect-url": f"{base}/polla/p/{p.token}?pago=1"})
    return {"available": True, "amount": s["fee"]["amount"], "url": f"https://checkout.wompi.co/p/?{query}", "test": bool(cfg.get("test"))}


def _refresh_payment(db: Session, pool: Pool, p: PoolParticipant, s: dict) -> str:
    """Pregunta a Wompi por la referencia de la inscripción. Devuelve el estado y, si quedó aprobada, la marca paga."""
    if p.paid or not p.pay_ref:
        return "approved" if p.paid else "none"
    cfg = payment_accounts.cfg_for(db, s["fee"]["account_id"], False) or payment_accounts.cfg_for(db, s["fee"]["account_id"], True)
    if not cfg:
        return "unknown"
    state = wompi.reference_state(cfg, p.pay_ref)
    if state == "approved":
        p.paid, p.paid_at = True, utcnow()
        db.commit()
        _forget(pool.id)
    return state


def apply_wompi_event(db: Session, txn: dict, account_id: Optional[int], env: str) -> dict:
    """Aviso de Wompi (`transaction.updated`, ya con la firma comprobada en app/routers/form_payments.py) de la inscripción de una polla: si quedó APROBADA y coincide TODO (cuenta de cobro,
    ambiente, valor y moneda), el participante queda pago sin que tenga que volver a la página. Siempre responde ok para que Wompi no reintente; lo que no coincide se ignora.
    El botón «Ya pagué» (consulta por referencia) sigue existiendo por si el aviso no llega."""
    p = db.query(PoolParticipant).filter(PoolParticipant.pay_ref == str(txn.get("reference") or "")).first()
    pool = db.get(Pool, p.pool_id) if p is not None else None
    if p is None or pool is None:
        return {"ok": True, "ignored": "referencia desconocida"}
    s = settings_of(pool)
    if not s["fee"]["enabled"] or (s["fee"]["account_id"] or None) != (account_id or None):
        return {"ok": True, "ignored": "cuenta distinta a la del pago"}
    cfg = payment_accounts.cfg_for(db, s["fee"]["account_id"], False) or payment_accounts.cfg_for(db, s["fee"]["account_id"], True)          # las mismas llaves con las que se armó el pago (`_checkout`)
    if not cfg or (env == "test") != bool(cfg.get("test")):
        return {"ok": True, "ignored": "ambiente distinto al del pago"}          # un aviso de pruebas no aprueba un pago real (ni al revés)
    if int(txn.get("amount_in_cents") or -1) != int(s["fee"]["amount"]) * 100 or txn.get("currency") != "COP":
        return {"ok": True, "ignored": "monto distinto al esperado"}
    if str(txn.get("status") or "").upper() == "APPROVED" and not p.paid:
        p.paid, p.paid_at = True, utcnow()
        db.commit()
        _forget(pool.id)
    return {"ok": True}


def _state(db: Session, request: Request, pool: Pool, p: PoolParticipant) -> dict:
    s = settings_of(pool)
    info = _info(db, pool)
    matches = _fresh_matches(info, s)
    mine = {r.match_id: r for r in db.query(PoolPrediction).filter(PoolPrediction.participant_id == p.id)}
    closed = [m["id"] for m in matches if not m["open"]]
    others: dict = {}
    if closed:                                            # los pronósticos de los demás solo se ven cuando ya cerró
        names = dict(db.query(PoolParticipant.id, PoolParticipant.name).filter(PoolParticipant.pool_id == pool.id).limit(3000).all())
        for r in db.query(PoolPrediction).filter(PoolPrediction.match_id.in_(closed[-40:]), PoolPrediction.participant_id != p.id).limit(6000):
            others.setdefault(r.match_id, []).append({"name": names.get(r.participant_id, ""), "guess": json.loads(r.guess_json), "joker": bool(r.joker), "points": r.points})
    group = db.get(PoolGroup, p.group_id) if p.group_id else None
    place = next((r for r in table(db, pool, limit=MAX_PARTICIPANTS) if r["id"] == p.id), None)
    return {**{k: v for k, v in info.items() if k != "matches"}, "matches": [{**m, "mine": ({"guess": json.loads(mine[m["id"]].guess_json), "joker": bool(mine[m["id"]].joker), "points": mine[m["id"]].points,
                                                                                        "hit": mine[m["id"]].hit or ""} if m["id"] in mine else None), "others": others.get(m["id"], [])} for m in matches],
            "me": {"name": p.name, "paid": bool(p.paid) or not s["fee"]["enabled"], "points": p.points, "place": place["place"] if place else None, "group": group.name if group else ""},
            "group_table": table(db, pool, group_id=p.group_id, limit=100) if p.group_id else [], "checkout": _checkout(db, request, pool, p, s), "can_predict": pool.status == "open"}


@public_router.get("/polla/p/{ptoken}", response_class=HTMLResponse)
def participant_page(ptoken: str, request: Request, db: Session = Depends(get_db)):
    try:
        _p, pool = _participant(db, ptoken)
    except HTTPException:
        return HTMLResponse(_GONE, status_code=404)
    return _page(request, "polla_participante.html", {"token": ptoken, "pool_name": pool.name})


@public_router.get("/polla/p/{ptoken}/state")
def participant_state(ptoken: str, request: Request, db: Session = Depends(get_db)):
    p, pool = _participant(db, ptoken)
    return _json(_state(db, request, pool, p))


class PredictIn(BaseModel):
    match_id: int
    home: Optional[int] = Field(None, ge=0, le=999)
    away: Optional[int] = Field(None, ge=0, le=999)
    option: Optional[str] = Field(None, max_length=12)
    joker: bool = False


@public_router.post("/polla/p/{ptoken}/predict")
def predict(ptoken: str, body: PredictIn, request: Request, db: Session = Depends(get_db)):
    p, pool = _participant(db, ptoken)
    s = settings_of(pool)
    if pool.status != "open":
        raise HTTPException(status_code=400, detail="Esta polla ya no recibe pronósticos")
    if s["fee"]["enabled"] and not p.paid:
        raise HTTPException(status_code=402, detail="Primero paga tu inscripción para poder pronosticar")
    m = db.query(PoolMatch).filter(PoolMatch.id == body.match_id, PoolMatch.pool_id == pool.id).first()
    if m is None:
        raise HTTPException(status_code=404, detail="Ese enfrentamiento no existe")
    if not core.is_open(m.starts_at, s["close_minutes"], utcnow(), m.result_json is not None):
        raise HTTPException(status_code=400, detail="Ese enfrentamiento ya cerró: no se puede cambiar el pronóstico")
    if m.kind == "versus":
        if body.home is None or body.away is None:
            raise HTTPException(status_code=400, detail="Escribe el marcador de los dos")
        guess = {"home": int(body.home), "away": int(body.away)}
    else:
        if body.option not in {o["id"] for o in _opts(m)}:
            raise HTTPException(status_code=400, detail="Elige una opción de la lista")
        guess = {"option": body.option}
    joker = bool(body.joker) and s["points"]["joker"]
    try:
        if joker:                                          # un comodín por fase: se quita de donde estuviera (si ese otro sigue abierto)
            in_phase = PoolMatch.phase_id == m.phase_id if m.phase_id is not None else PoolMatch.phase_id.is_(None)
            same = [r[0] for r in db.query(PoolMatch.id).filter(PoolMatch.pool_id == pool.id, in_phase, PoolMatch.id != m.id)]
            used = db.query(PoolPrediction).filter(PoolPrediction.participant_id == p.id, PoolPrediction.joker.is_(True), PoolPrediction.match_id.in_(same)).all() if same else []
            for other in used:
                om = db.get(PoolMatch, other.match_id)
                if om is not None and not core.is_open(om.starts_at, s["close_minutes"], utcnow(), om.result_json is not None):
                    raise HTTPException(status_code=400, detail="Tu comodín de esta fase ya quedó en un enfrentamiento que cerró")
                other.joker = False
        row = db.query(PoolPrediction).filter_by(match_id=m.id, participant_id=p.id).first()
        if row is None:
            db.add(PoolPrediction(match_id=m.id, participant_id=p.id, guess_json=json.dumps(guess), joker=joker, updated_at=utcnow()))
        else:
            row.guess_json, row.joker, row.updated_at = json.dumps(guess), joker, utcnow()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="No se pudo guardar: inténtalo de nuevo") from None
    return _json(_state(db, request, pool, p))


@public_router.post("/polla/p/{ptoken}/check-payment")
def check_payment(ptoken: str, request: Request, db: Session = Depends(get_db)):
    p, pool = _participant(db, ptoken)
    security.enforce_public_limit(db, request, "pool_pay_check", str(p.id), 20, timedelta(minutes=10))
    state = _refresh_payment(db, pool, p, settings_of(pool))
    msg = {"approved": "Pago recibido. Ya puedes pronosticar.", "pending": "Tu pago está en proceso. Vuelve a consultar en unos minutos.", "declined": "El pago no fue aprobado. Puedes intentarlo otra vez.",
           "none": "Todavía no vemos ningún pago tuyo.", "unknown": "No pudimos consultar el pago en este momento. Inténtalo en unos minutos."}[state]
    db.commit()
    return _json({**_state(db, request, pool, p), "payment_state": state, "message": msg})


class JoinIn(BaseModel):
    name: str = Field(..., max_length=160)
    doc: str = Field(..., max_length=40)
    email: str = Field(..., max_length=200)
    group_code: Optional[str] = Field(None, max_length=24)
    accept: bool = False


@public_router.post("/polla/{token}/join")
def join(token: str, body: JoinIn, request: Request, db: Session = Depends(get_db)):
    pool = _pool_by_token(db, token)
    security.enforce_public_limit(db, request, "pool_join", str(pool.id), 12, timedelta(minutes=10))
    s = settings_of(pool)
    if pool.status != "open" or not s["public_join"]:
        raise HTTPException(status_code=400, detail="Esta polla no tiene inscripciones abiertas")
    name, email = _clean(body.name, 160), _clean(body.email, 200).lower()
    doc = "".join(ch for ch in body.doc if ch.isalnum())
    if len(name) < 3 or len(doc) < 5 or not _EMAIL.match(email):
        raise HTTPException(status_code=400, detail="Revisa tu nombre, tu documento y tu correo")
    if not body.accept:
        raise HTTPException(status_code=400, detail="Para inscribirte debes aceptar el tratamiento de tus datos")
    group = None
    if (body.group_code or "").strip():
        group = db.query(PoolGroup).filter(PoolGroup.pool_id == pool.id, PoolGroup.code == body.group_code.strip().upper()).first()
        if group is None:
            raise HTTPException(status_code=400, detail="Ese código de grupo no existe en esta polla")
    if db.query(func.count(PoolParticipant.id)).filter(PoolParticipant.pool_id == pool.id).scalar() >= MAX_PARTICIPANTS:
        raise HTTPException(status_code=400, detail="Esta polla ya llegó a su cupo")
    existing = db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id, PoolParticipant.doc_hash == _doc_hash(pool.id, doc)).first()
    if existing is not None:
        if existing.email and existing.email == email:      # la misma persona volvió: se le reenvía su enlace (no se muestra aquí: quien sepa el documento no entra por otro)
            jobs.enqueue(db, "pool_link_mail", {"participant_id": existing.id}, dedupe_key=f"pool-link:{existing.id}:{utcnow().strftime('%Y%m%d%H')}", max_attempts=3)
            db.commit()
            jobs.kick()
        raise HTTPException(status_code=409, detail="Ese documento ya está inscrito. Si eres tú, te reenviamos tu enlace al correo con el que te inscribiste.")
    p = _new_participant(db, pool, name, doc, email, group.id if group else None)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ese documento ya está inscrito.") from None
    jobs.enqueue(db, "pool_link_mail", {"participant_id": p.id}, dedupe_key=f"pool-link:{p.id}:join", max_attempts=3)
    db.commit()
    jobs.kick()
    _forget(pool.id)
    base = publicurl.base(str(request.base_url))
    return _json({"url": f"{base}/polla/p/{p.token}", "name": p.name})


class RecoverIn(BaseModel):
    email: str = Field(..., max_length=200)


@public_router.post("/polla/{token}/recover")
def recover(token: str, body: RecoverIn, request: Request, db: Session = Depends(get_db)):
    """«Perdí mi enlace»: se reenvía al correo. La respuesta es la misma exista o no la inscripción (no revela quién participa)."""
    pool = _pool_by_token(db, token)
    security.enforce_public_limit(db, request, "pool_recover", str(pool.id), 6, timedelta(minutes=10))
    email = _clean(body.email, 200).lower()
    if _EMAIL.match(email):
        for p in db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id, PoolParticipant.email == email).limit(5):
            jobs.enqueue(db, "pool_link_mail", {"participant_id": p.id}, dedupe_key=f"pool-link:{p.id}:{utcnow().strftime('%Y%m%d%H')}", max_attempts=3)
    db.commit()
    jobs.kick()
    return _json({"message": "Si ese correo está inscrito, en unos minutos le llega su enlace."})


class CodeIn(BaseModel):
    email: str = Field(..., max_length=200)
    code: Optional[str] = Field(None, max_length=12)


@public_router.post("/polla/{token}/login-code")
def login_code(token: str, body: CodeIn, request: Request, db: Session = Depends(get_db)):
    """«Ya estoy inscrito»: manda al correo un código de 6 dígitos para entrar. La respuesta es la misma exista o no la inscripción (no revela quién participa)."""
    pool = _pool_by_token(db, token)
    security.enforce_public_limit(db, request, "pool_code", str(pool.id), 6, timedelta(minutes=10))
    email = _clean(body.email, 200).lower()
    if _EMAIL.match(email):
        window = core.code_window(time.time())
        for p in db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id, PoolParticipant.email == email).limit(5):
            jobs.enqueue(db, "pool_code_mail", {"participant_id": p.id, "window": window}, dedupe_key=f"pool-code:{p.id}:{window}", max_attempts=3)
    db.commit()
    jobs.kick()
    return _json({"message": "Si ese correo está inscrito, en un momento le llega un código de 6 números. Escríbelo aquí para entrar."})


LOGIN_TRIES = 8          # intentos de código por correo y polla cada 15 minutos, vengan de la red que vengan (un código de 6 dígitos no se puede adivinar probando)


@public_router.post("/polla/{token}/login")
def login(token: str, body: CodeIn, request: Request, db: Session = Depends(get_db)):
    """Entra con el código que llegó al correo: devuelve el enlace personal del participante."""
    from app.models import RateLimitEvent
    pool = _pool_by_token(db, token)
    email = _clean(body.email, 200).lower()
    key = f"{pool.id}:{email}"[:120]
    tries = db.query(func.count(RateLimitEvent.id)).filter(RateLimitEvent.kind == "pool_login", RateLimitEvent.key == key, RateLimitEvent.created_at > utcnow() - timedelta(minutes=15)).scalar() or 0
    if tries >= LOGIN_TRIES:
        raise HTTPException(status_code=429, detail="Demasiados intentos. Espera unos minutos y pide un código nuevo.")
    security.enforce_public_limit(db, request, "pool_login", key, LOGIN_TRIES, timedelta(minutes=15))
    db.commit()
    found = None
    if _EMAIL.match(email):
        for p in db.query(PoolParticipant).filter(PoolParticipant.pool_id == pool.id, PoolParticipant.email == email).limit(5):
            if core.code_matches(pool_mail.secret(), p.token, body.code or "", time.time()):
                found = p
                break
    if found is None:
        raise HTTPException(status_code=400, detail="Ese código no es válido o ya venció. Revísalo o pide uno nuevo.")
    return _json({"url": f"{publicurl.base(str(request.base_url))}/polla/p/{found.token}", "name": found.name})


@public_router.get("/polla/{token}", response_class=HTMLResponse)
def pool_page(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        pool = _pool_by_token(db, token)
    except HTTPException:
        return HTMLResponse(_GONE, status_code=404)
    return _page(request, "polla_publica.html", {"token": token, "pool_name": pool.name})


@public_router.get("/polla/{token}/info")
def pool_info(token: str, db: Session = Depends(get_db)):
    pool = _pool_by_token(db, token)
    info = _info(db, pool)
    return JSONResponse({**{k: v for k, v in info.items() if k != "matches"}, "matches": _fresh_matches(info, settings_of(pool))}, headers={"Cache-Control": "public, max-age=20"})
