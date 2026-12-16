"""Bingo del evento (docs/30, fase 5): módulo del kiosco, igual que la ruleta. 75 balotas, figuras configurables y tres tipos de cartón.

Operador (coordinador+), bajo /api:
  GET  /events/{id}/bingo                        ajustes, resumen de cartones, juegos y el estado del juego en curso
  PUT  /events/{id}/bingo/settings               voz, tipos de cartón habilitados
  POST /events/{id}/bingo/display-link           enlace de la pantalla pública (proyector)
  POST /events/{id}/bingo/cards/generate         crea cartones virtuales o impresos: uno por persona del evento que aún no tenga, o N sueltos
  POST /events/{id}/bingo/cards/external         registra un cartón comprado digitando sus números (para poder verificarlo o elegirlo como ganador)
  GET  /events/{id}/bingo/cards                  lista (número, tipo, a quién pertenece, enlace del virtual)
  GET  /events/{id}/bingo/cards.pdf              PDF de los cartones impresos (4 por hoja, numerados)
  DELETE /events/{id}/bingo/cards/{number}       quita un cartón (si no hay un juego en curso)
  POST /events/{id}/bingo/games                  prepara uno o varios juegos (figura, modo, ganador o filtro, ritmo)
  POST /events/{id}/bingo/games/{gid}/{acción}   start | pause | resume | next (ritmo manual) | finish | cancel
  POST /events/{id}/bingo/games/{gid}/verify     ¿este cartón ya completó la figura? (queda registrado)

Público, sin sesión:
  GET /bingo/{token} · /bingo/{token}/state      pantalla del proyector: balotas que ya salieron y, al terminar, el ganador (nombre y número de cartón; nunca la cédula)
  GET /bingo/c/{token} · /bingo/c/{token}/state  cartón virtual de una persona: se marca solo

Costo de nube: con ritmo automático NADIE avanza el juego; las balotas que ya salieron se calculan con el reloj. El estado público sale de una copia en memoria del proceso (la base se lee
como máximo cada 2 s por instancia con un juego en curso y cada 10 s sin él), sin importar cuántos celulares miren. El orden de las balotas nunca sale a ninguna pantalla.
Modos (los de la ruleta): all = azar real · single_fixed = gana el cartón elegido · ordered / shuffled = varios juegos, un ganador por juego, en el orden dado o al azar ·
filter_manual = el operador filtra y elige · filter_random = azar real entre quienes cumplen el filtro. Auditoría: `bingo_games.is_random` y `audit_actions`. La persona PRUEBA nunca juega."""
import json
import secrets
import time
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import person_space
from app import audit_actions, bingo_core as core, display_rest, event_archive, publicurl, testperson
from app.auth import get_event_for_staff, require_role
from app.crm.pdfdoc import PAGE_H, PAGE_W, Doc, text_width
from app.database import get_db
from app.models import BingoCard, BingoClaim, BingoConfig, BingoGame, Event, StaffUser, User
from app.routers import roulette
from app.timeutil import utcnow

router = APIRouter()
public_router = APIRouter()
COORD = require_role("coordinador")
_RNG = secrets.SystemRandom()
KINDS = ("virtual", "printed", "external")
KIND_LABEL = {"virtual": "Virtual", "printed": "Impreso", "external": "Externo"}
MODES = ("all", "single_fixed", "ordered", "shuffled", "filter_manual", "filter_random")
MODE_LABEL = {"all": "Azar real entre todos", "single_fixed": "Gana un cartón elegido", "ordered": "Varios, en orden fijo", "shuffled": "Varios, en orden aleatorio",
              "filter_manual": "Filtro y elijo yo", "filter_random": "Filtro y azar real"}
DEFAULT_SETTINGS = {"voice": False, "kinds": {"virtual": True, "printed": True, "external": False}}
MAX_CARDS = 20000
MAX_LOOSE = 2000
LIVE = ("running", "paused")


def _json(data, status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ ajustes y cartones
def _cfg(db: Session, event: Event) -> BingoConfig:
    cfg = db.query(BingoConfig).filter_by(event_id=event.id).first()
    if cfg is None:
        cfg = BingoConfig(event_id=event.id, settings_json=json.dumps(DEFAULT_SETTINGS))
        db.add(cfg)
        db.flush()
    return cfg


def _settings(cfg: Optional[BingoConfig]) -> dict:
    raw = json.loads(cfg.settings_json) if cfg is not None and cfg.settings_json else {}
    return {"voice": bool(raw.get("voice", False)), "kinds": {k: bool((raw.get("kinds") or {}).get(k, DEFAULT_SETTINGS["kinds"][k])) for k in KINDS}}


def _cells(card: BingoCard) -> list:
    return [int(v) for v in card.cells_json.split(",")]


def _cards(db: Session, event_id: int) -> list:
    return db.query(BingoCard).filter(BingoCard.event_id == event_id).order_by(BingoCard.number).all()


def _card_json(c: BingoCard, base: str = "") -> dict:
    return {"number": c.number, "kind": c.kind, "kind_label": KIND_LABEL.get(c.kind, c.kind), "holder": c.holder_name or "", "assigned": bool(c.user_id),
            "url": f"{base}/bingo/c/{c.token}" if c.token and base else None}


def _people(db: Session, event: Event) -> list:
    """Personas del evento (sin la de prueba) con lo necesario para filtrar: la misma lista de la ruleta."""
    return roulette.candidates(db, event)


# ------------------------------------------------------------------ estado de un juego (se calcula con el reloj)
def _order(g: BingoGame) -> list:
    return json.loads(g.order_json or "[]")


def _masks(g: BingoGame) -> list:
    return core.pattern_masks(g.pattern, [int(x) for x in (g.pattern_cells or "").split(",") if x != ""])


def _pattern_label(g: BingoGame) -> str:
    return "Figura propia" if g.pattern == "custom" else core.PATTERNS[g.pattern]["label"]


def _preview_cells(g: BingoGame) -> list:
    """Casillas de ejemplo de la figura para dibujarla (de «línea» se muestra la del medio)."""
    masks = _masks(g)
    pick = masks[2] if g.pattern in ("line", "row") else masks[0]
    return sorted(pick)


def progress(g: BingoGame, now: Optional[datetime] = None) -> dict:
    """{count, finished, next_in}: cuántas balotas han salido AHORA. Con ritmo automático sale del reloj (nadie escribe en la base para avanzar)."""
    order = _order(g)
    cap = min(g.stop_at or core.BALLS, len(order)) if order else 0
    if g.status in ("ready", "cancelled") or not order:
        return {"count": 0, "finished": g.status == "cancelled", "next_in": None}
    if g.status == "finished":
        return {"count": int(g.final_count or 0), "finished": True, "next_in": None}
    if g.pace == "manual":
        n = min(int(g.manual_count or 0), cap)
        return {"count": n, "finished": bool(g.stop_at) and n >= cap, "next_in": None}
    offsets = json.loads(g.offsets_json or "[]")
    elapsed = (((g.paused_at or now or utcnow()) - g.started_at).total_seconds() - int(g.paused_seconds or 0)) if g.started_at else 0
    n = 0
    while n < cap and n < len(offsets) and offsets[n] <= elapsed:
        n += 1
    finished = n >= cap and (bool(g.stop_at) or cap >= core.BALLS)
    nxt = None if finished or g.status == "paused" or n >= len(offsets) else max(0.0, round(offsets[n] - elapsed, 1))
    return {"count": n, "finished": finished, "next_in": nxt}


def _winners(db: Session, g: BingoGame, at: int) -> list:
    """Quiénes completan la figura exactamente en la balota `at` con el orden del juego: [{card, name}] (sin cédulas)."""
    pos = core.positions(_order(g)[:at])
    masks, out = _masks(g), []
    for c in _cards(db, g.event_id):
        if core.completion_index(core.card_needs(_cells(c), masks), pos) == at:
            out.append({"card": c.number, "name": c.holder_name or ""})
    return out


def settle(db: Session, g: BingoGame) -> bool:
    """Si el reloj ya llevó el juego a su final, lo deja escrito (estado, balotas y ganadores). Devuelve True si cambió algo."""
    if g.status not in LIVE:
        return False
    p = progress(g)
    if not p["finished"]:
        return False
    g.status, g.final_count, g.finished_at, g.paused_at = "finished", p["count"], utcnow(), None
    if not g.winners_json:
        g.winners_json = json.dumps(_winners(db, g, p["count"]))
    return True


def game_json(g: BingoGame, staff_view: bool = False) -> dict:
    p = progress(g)
    order = _order(g)
    done = g.status == "finished" or p["finished"]
    out = {"id": g.id, "label": g.label or f"Juego {g.id}", "pattern": g.pattern, "pattern_label": _pattern_label(g), "pattern_cells": _preview_cells(g), "status": "finished" if done and g.status in LIVE else g.status,
           "pace": g.pace, "count": p["count"], "balls": order[:p["count"]], "next_in": p["next_in"], "cards": g.cards_count,
           "winners": json.loads(g.winners_json or "[]") if done else []}
    if staff_view:
        out.update({"mode": g.mode, "mode_label": MODE_LABEL.get(g.mode, g.mode), "is_random": bool(g.is_random), "interval_min": g.interval_min, "interval_max": g.interval_max,
                    "stop_at": g.stop_at if (g.status != "ready") else None, "planned": bool(g.planned_card_id)})
    return out


def _current(db: Session, event_id: int) -> Optional[BingoGame]:
    """El juego que debe verse: el que está en curso; si no, el último terminado o el próximo listo."""
    q = db.query(BingoGame).filter(BingoGame.event_id == event_id, BingoGame.status != "cancelled")
    live = q.filter(BingoGame.status.in_(LIVE)).order_by(BingoGame.id.desc()).first()
    if live is not None:
        return live
    ready = q.filter(BingoGame.status == "ready").order_by(BingoGame.id).first()
    last = q.filter(BingoGame.status == "finished").order_by(BingoGame.finished_at.desc(), BingoGame.id.desc()).first()
    if last is not None and ready is not None:
        return last if (utcnow() - (last.finished_at or utcnow())).total_seconds() < 120 else ready      # el ganador se queda dos minutos en pantalla antes de anunciar el siguiente juego
    return last or ready


# ------------------------------------------------------------------ operador
def _overview(db: Session, event: Event, request: Request) -> dict:
    cfg = _cfg(db, event)
    games = db.query(BingoGame).filter(BingoGame.event_id == event.id).order_by(BingoGame.id.desc()).limit(60).all()
    changed = False
    for g in games:
        changed = settle(db, g) or changed
    if changed:
        db.commit()
        _forget(event.id)
    counts = dict(db.query(BingoCard.kind, func.count(BingoCard.id)).filter(BingoCard.event_id == event.id).group_by(BingoCard.kind).all())
    assigned = db.query(func.count(BingoCard.id)).filter(BingoCard.event_id == event.id, BingoCard.user_id.isnot(None)).scalar() or 0
    base = publicurl.base(str(request.base_url))
    cur = _current(db, event.id)
    return {"settings": _settings(cfg), "display_url": f"{base}/bingo/{cfg.display_token}" if cfg.display_token else None,
            "cards": {"total": sum(counts.values()), "assigned": int(assigned), **{k: int(counts.get(k, 0)) for k in KINDS}},
            "patterns": [{"key": k, "label": v["label"], "cells": sorted(v["masks"][2] if k in ("line", "row") else v["masks"][0])} for k, v in core.PATTERNS.items()],
            "modes": [{"key": m, "label": MODE_LABEL[m]} for m in MODES],
            "current": game_json(cur, staff_view=True) if cur is not None else None,
            "games": [game_json(g, staff_view=True) for g in games]}


@router.get("/events/{event_id}/bingo")
def get_bingo(event_id: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)          # los juegos terminados traen el nombre del ganador
    data = _overview(db, event, request)
    db.commit()
    return _json(data)


class SettingsIn(BaseModel):
    voice: Optional[bool] = None
    kinds: Optional[dict] = None


@router.put("/events/{event_id}/bingo/settings")
def save_settings(event_id: int, body: SettingsIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    cfg = _cfg(db, event)
    cur = _settings(cfg)
    if body.voice is not None:
        cur["voice"] = bool(body.voice)
    if body.kinds is not None:
        cur["kinds"] = {k: bool(body.kinds.get(k, cur["kinds"][k])) for k in KINDS}
    cfg.settings_json, cfg.updated_at = json.dumps(cur), utcnow()
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


@router.post("/events/{event_id}/bingo/display-link")
def display_link(event_id: int, request: Request, regenerate: bool = False, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    cfg = _cfg(db, event)
    if regenerate or not cfg.display_token:
        cfg.display_token = secrets.token_urlsafe(18)
    db.commit()
    _forget(event.id)
    return _json({"url": f"{publicurl.base(str(request.base_url))}/bingo/{cfg.display_token}"})


class GenerateIn(BaseModel):
    kind: str = "virtual"
    target: str = "people"          # people = uno por persona del evento que aún no tenga de este tipo · loose = `count` cartones sueltos
    count: int = Field(0, ge=0, le=MAX_LOOSE)
    only_registered: bool = False


def _new_cards(db: Session, event: Event, kind: str, holders: list) -> int:
    """Crea un cartón por cada (user_id, nombre) de `holders` (user_id None = suelto). Ningún cartón repite los números de otro del evento."""
    existing = _cards(db, event.id)
    if len(existing) + len(holders) > MAX_CARDS:
        raise HTTPException(status_code=400, detail=f"Un evento admite máximo {MAX_CARDS} cartones")
    seen = {c.cells_json for c in existing}
    number = max((c.number for c in existing), default=0)
    for user_id, name in holders:
        for _ in range(50):
            cells = core.card_key(core.generate_card(_RNG))
            if cells not in seen:
                break
        seen.add(cells)
        number += 1
        db.add(BingoCard(event_id=event.id, number=number, kind=kind, cells_json=cells, user_id=user_id, holder_name=(name or None), token=secrets.token_urlsafe(16) if kind == "virtual" else None,
                         created_at=utcnow()))
    return len(holders)


@router.post("/events/{event_id}/bingo/cards/generate")
def generate_cards(event_id: int, body: GenerateIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    if body.kind not in ("virtual", "printed"):
        raise HTTPException(status_code=400, detail="Solo se generan cartones virtuales o impresos; los externos se digitan")
    if not _settings(_cfg(db, event))["kinds"][body.kind]:
        raise HTTPException(status_code=400, detail="Ese tipo de cartón está apagado en los ajustes del bingo")
    if body.target == "loose":
        if body.count < 1:
            raise HTTPException(status_code=400, detail="Escribe cuántos cartones sueltos quieres")
        holders = [(None, None)] * body.count
    else:
        have = {c.user_id for c in db.query(BingoCard.user_id).filter(BingoCard.event_id == event.id, BingoCard.kind == body.kind, BingoCard.user_id.isnot(None))}
        people = [p for p in _people(db, event) if p["id"] not in have and (not body.only_registered or p["status"] == "registrado")]
        holders = [(p["id"], p["name"]) for p in people]
    made = _new_cards(db, event, body.kind, holders)
    audit_actions.record(db, staff, "create", "bingo_cards", event.id, None, f"evento {event.id}: {made} cartón(es) {body.kind}")
    db.commit()
    return _json({**_overview(db, event, request), "created": made})


class ExternalIn(BaseModel):
    cells: List[int] = Field(..., min_length=25, max_length=25)
    holder_name: Optional[str] = Field(None, max_length=200)
    user_id: Optional[str] = Field(None, max_length=60)


@router.post("/events/{event_id}/bingo/cards/external")
def add_external(event_id: int, body: ExternalIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    cells = list(body.cells)
    cells[core.FREE] = 0
    if not core.valid_card(cells):
        raise HTTPException(status_code=400, detail="Ese cartón no es válido: cada columna lleva sus números (B 1-15, I 16-30, N 31-45, G 46-60, O 61-75) y ninguno se repite")
    key = core.card_key(cells)
    if db.query(BingoCard.id).filter(BingoCard.event_id == event.id, BingoCard.cells_json == key).first():
        raise HTTPException(status_code=409, detail="Ya hay un cartón con esos mismos números en este evento")
    name, uid = " ".join((body.holder_name or "").split()) or None, (body.user_id or "").strip() or None
    if uid:
        if uid.upper() == testperson.TEST_ID:
            raise HTTPException(status_code=400, detail="La persona de prueba no juega")
        u = person_space.users_q(db, event).filter(User.id == uid).first()
        if u is None:
            raise HTTPException(status_code=404, detail="Esa persona no está en el evento")
        name = name or f"{u.first_name or ''} {u.last_name or ''}".strip()
    number = (db.query(func.max(BingoCard.number)).filter(BingoCard.event_id == event.id).scalar() or 0) + 1
    db.add(BingoCard(event_id=event.id, number=number, kind="external", cells_json=key, user_id=uid, holder_name=name, created_at=utcnow()))
    audit_actions.record(db, staff, "create", "bingo_cards", event.id, None, f"evento {event.id}: cartón externo {number}")
    db.commit()
    return _json({**_overview(db, event, request), "number": number})


@router.get("/events/{event_id}/bingo/cards")
def list_cards(event_id: int, request: Request, q: str = "", kind: str = "", limit: int = 200, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)          # trae nombres de personas
    query = db.query(BingoCard).filter(BingoCard.event_id == event.id)
    if kind in KINDS:
        query = query.filter(BingoCard.kind == kind)
    term = q.strip()
    if term.isdigit():
        query = query.filter(BingoCard.number == int(term))
    elif term:
        query = query.filter(BingoCard.holder_name.ilike(f"%{term}%"))
    total = query.count()
    base = publicurl.base(str(request.base_url))
    return _json({"total": total, "cards": [_card_json(c, base) for c in query.order_by(BingoCard.number).limit(max(1, min(limit, 500))).all()]})


@router.delete("/events/{event_id}/bingo/cards/{number}")
def delete_card(event_id: int, number: int, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    if db.query(BingoGame.id).filter(BingoGame.event_id == event.id, BingoGame.status.in_(LIVE)).first():
        raise HTTPException(status_code=400, detail="Hay un juego en curso: termina el juego antes de quitar cartones")
    card = db.query(BingoCard).filter_by(event_id=event.id, number=number).first()
    if card is None:
        raise HTTPException(status_code=404, detail="Ese cartón no existe")
    db.delete(card)
    audit_actions.record(db, staff, "delete", "bingo_cards", event.id, None, f"evento {event.id}: cartón {number}")
    db.commit()
    return _json(_overview(db, event, request))


def cards_pdf(event_name: str, cards: list) -> bytes:
    """Cartones para imprimir: 4 por hoja carta/A4, cada uno con su número y a quién pertenece. `cards` = [(número, nombre, [25 casillas])]."""
    doc = Doc(f"Cartones de bingo - {event_name}")
    cell, gap_x, gap_y = 46.0, 28.0, 40.0
    w = cell * 5
    left = (PAGE_W - (2 * w + gap_x)) / 2
    block_h = 26 + 22 + cell * 5 + 30
    top0 = PAGE_H - 46
    for i, (number, name, cells) in enumerate(cards):
        slot = i % 4
        if i and slot == 0:
            doc.new_page()
        x0 = left + (slot % 2) * (w + gap_x)
        top = top0 - (slot // 2) * (block_h + gap_y)
        title = event_name[:44]
        doc.text(x0, top - 10, title, 9, bold=True, gray=0.25)
        tag = f"Cartón {number}"
        doc.text(x0 + w - text_width(tag, 9, True), top - 10, tag, 9, bold=True)
        head_y = top - 26 - 22
        doc.rect(x0, head_y, w, 22, 0.15)
        for c, letter in enumerate(core.LETTERS):
            doc.pages[-1].append(b"BT /F2 15.0 Tf 1.00 g %.1f %.1f Td (%s) Tj ET" % (x0 + c * cell + (cell - text_width(letter, 15, True)) / 2, head_y + 5.5, letter.encode("ascii")))
        grid_top = head_y
        for r in range(5):
            for c in range(5):
                v = cells[r * 5 + c]
                cx, cy = x0 + c * cell, grid_top - (r + 1) * cell
                if r * 5 + c == core.FREE:
                    doc.rect(cx, cy, cell, cell, 0.88)
                    doc.text(cx + (cell - text_width("LIBRE", 8, True)) / 2, cy + cell / 2 - 3, "LIBRE", 8, bold=True, gray=0.3)
                else:
                    s = str(v)
                    doc.text(cx + (cell - text_width(s, 18, True)) / 2, cy + cell / 2 - 6.5, s, 18, bold=True)
        for k in range(6):
            doc.line(x0 + k * cell, grid_top, x0 + k * cell, grid_top - 5 * cell, 1.0, 0.2)
            doc.line(x0, grid_top - k * cell, x0 + w, grid_top - k * cell, 1.0, 0.2)
        if name:
            doc.text(x0, grid_top - 5 * cell - 14, name[:46], 9, gray=0.2)
    return doc.render()


@router.get("/events/{event_id}/bingo/cards.pdf")
def cards_pdf_file(event_id: int, desde: int = 1, hasta: int = 0, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    q = db.query(BingoCard).filter(BingoCard.event_id == event.id, BingoCard.kind == "printed", BingoCard.number >= max(1, desde))
    if hasta:
        q = q.filter(BingoCard.number <= hasta)
    cards = q.order_by(BingoCard.number).limit(2000).all()
    if not cards:
        raise HTTPException(status_code=404, detail="No hay cartones impresos para descargar. Genéralos primero.")
    pdf = cards_pdf(event.name, [(c.number, c.holder_name or "", _cells(c)) for c in cards])
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="cartones-bingo-{event.id}.pdf"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ juegos
class GameIn(BaseModel):
    label: Optional[str] = Field(None, max_length=120)
    pattern: str = "line"
    pattern_cells: List[int] = Field(default_factory=list, max_length=25)
    mode: str = "all"
    winner_cards: List[int] = Field(default_factory=list, max_length=30)
    filter: Optional[dict] = None
    pace: str = "auto"
    interval_min: int = Field(6, ge=2, le=120)
    interval_max: int = Field(9, ge=2, le=180)


def _card_of_person(cards: list, user_id: str) -> Optional[BingoCard]:
    return next((c for c in cards if c.user_id == user_id), None)


@router.post("/events/{event_id}/bingo/games")
def create_games(event_id: int, body: GameIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    if body.mode not in MODES:
        raise HTTPException(status_code=400, detail="Modo de juego desconocido")
    if body.pace not in ("auto", "manual"):
        raise HTTPException(status_code=400, detail="El ritmo debe ser automático o manual")
    if body.interval_max < body.interval_min:
        raise HTTPException(status_code=400, detail="El tiempo máximo entre balotas no puede ser menor que el mínimo")
    try:
        core.pattern_masks(body.pattern, body.pattern_cells)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    cards = _cards(db, event.id)
    by_number = {c.number: c for c in cards}
    planned: list = [None]
    is_random = True
    if body.mode in ("single_fixed", "filter_manual", "ordered", "shuffled"):
        chosen = [by_number.get(n) for n in dict.fromkeys(body.winner_cards)]
        if not chosen or any(c is None for c in chosen):
            raise HTTPException(status_code=400, detail="Elige el cartón ganador (por su número) entre los cartones del evento")
        if body.mode in ("single_fixed", "filter_manual"):
            chosen = chosen[:1]
        elif body.mode == "shuffled":
            _RNG.shuffle(chosen)
        planned, is_random = [c.id for c in chosen], False
    elif body.mode == "filter_random":
        ids = {p["id"] for p in roulette.apply_filter(_people(db, event), body.filter)}
        pool = [c for c in cards if c.user_id in ids]
        if not pool:
            raise HTTPException(status_code=400, detail="Nadie que cumpla ese filtro tiene cartón")
        planned = [_RNG.choice(pool).id]
    made = []
    for i, card_id in enumerate(planned):
        label = " ".join((body.label or "").split()) or None
        if label and len(planned) > 1:
            label = f"{label} {i + 1}"
        g = BingoGame(event_id=event.id, label=label, pattern=body.pattern, pattern_cells=",".join(str(int(x)) for x in body.pattern_cells) if body.pattern == "custom" else None, mode=body.mode,
                      is_random=is_random, planned_card_id=card_id, order_json="[]", pace=body.pace, interval_min=body.interval_min, interval_max=body.interval_max, status="ready",
                      cards_count=len(cards), created_by_id=staff.id, created_at=utcnow())
        db.add(g)
        made.append(g)
    db.flush()
    audit_actions.record(db, staff, "create", "bingo_game", made[0].id, None, f"evento {event.id}: {len(made)} juego(s), modo {body.mode}, {'azar real' if is_random else 'ganador elegido'}")
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


def _game(db: Session, event: Event, game_id: int) -> BingoGame:
    g = db.query(BingoGame).filter(BingoGame.id == game_id, BingoGame.event_id == event.id).with_for_update().first()
    if g is None:
        raise HTTPException(status_code=404, detail="Ese juego no existe")
    return g


def _start(db: Session, g: BingoGame) -> None:
    """Arma el orden de las balotas con los cartones que hay AHORA (los que se creen después no entran a este juego) y lo pone a andar."""
    cards = _cards(db, g.event_id)
    table = {c.id: _cells(c) for c in cards}
    masks = _masks(g)
    if g.planned_card_id is not None:
        if g.planned_card_id not in table:
            raise HTTPException(status_code=400, detail="El cartón elegido como ganador ya no existe: cancela este juego y prepara otro")
        sims = max(20, min(160, 40000 // max(1, len(table))))
        try:
            window = core.natural_window(table, masks, _RNG, sims)
            order, stop = core.directed_order(table, masks, g.planned_card_id, _RNG, target=_RNG.randint(max(1, window[0]), max(window[0], window[2], 1)))
        except core.Impossible as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
    else:
        order = core.random_order(_RNG)
        stop, _who = core.first_winners(table, masks, order)
    offsets, t = [], 3.0
    for _ in range(core.BALLS):
        offsets.append(round(t, 1))
        t += _RNG.uniform(g.interval_min, max(g.interval_min, g.interval_max))
    g.order_json, g.offsets_json, g.stop_at, g.cards_count = json.dumps(order), json.dumps(offsets), stop, len(cards)
    g.status, g.started_at, g.paused_at, g.paused_seconds, g.manual_count, g.final_count, g.finished_at = "running", utcnow(), None, 0, 0, None, None
    g.winners_json = json.dumps(_winners(db, g, stop)) if stop else None


class VerifyIn(BaseModel):
    card_number: int


@router.post("/events/{event_id}/bingo/games/{game_id}/verify")
def verify(event_id: int, game_id: int, body: VerifyIn, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """«¡Bingo!»: ¿el cartón ya completó la figura con las balotas que han salido? Dice en cuál la completó y cuáles le faltan si no."""
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    g = _game(db, event, game_id)
    card = db.query(BingoCard).filter_by(event_id=event.id, number=body.card_number).first()
    if card is None:
        raise HTTPException(status_code=404, detail="Ese número de cartón no existe en este evento. Si es un cartón comprado, digita sus números primero.")
    p = progress(g)
    drawn = _order(g)[:p["count"]]
    needs = core.card_needs(_cells(card), _masks(g))
    at = core.completion_index(needs, core.positions(drawn))
    missing = sorted(min((n - set(drawn) for n in needs), key=len)) if at is None else []
    db.add(BingoClaim(game_id=g.id, card_number=card.number, valid=at is not None, at_ball=at, balls_drawn=p["count"], checked_by_id=staff.id, created_at=utcnow()))
    db.commit()
    return _json({"card": card.number, "holder": card.holder_name or "", "valid": at is not None, "at_ball": at, "balls_drawn": p["count"], "missing": [core.call_text(b) for b in missing]})


class FinishIn(BaseModel):
    winner_name: Optional[str] = Field(None, max_length=200)
    card_number: Optional[int] = None


@router.post("/events/{event_id}/bingo/games/{game_id}/{action}")
def game_action(event_id: int, game_id: int, action: str, request: Request, body: Optional[FinishIn] = None, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    if action not in ("start", "pause", "resume", "next", "finish", "cancel"):
        raise HTTPException(status_code=404, detail="No encontrado")
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    g = _game(db, event, game_id)
    settle(db, g)
    if action == "start":
        if g.status != "ready":
            raise HTTPException(status_code=400, detail="Ese juego ya empezó")
        for other in db.query(BingoGame).filter(BingoGame.event_id == event.id, BingoGame.status.in_(LIVE), BingoGame.id != g.id).all():
            settle(db, other)          # un juego que el reloj ya terminó no bloquea el siguiente
            if other.status in LIVE:
                raise HTTPException(status_code=400, detail="Ya hay un juego en curso: termínalo antes de empezar otro")
        _start(db, g)
        audit_actions.record(db, staff, "start", "bingo_game", g.id, None, f"evento {event.id}: {g.cards_count} cartón(es) en juego")
    elif action == "pause":
        if g.status != "running" or g.pace != "auto":
            raise HTTPException(status_code=400, detail="Solo se pausa un juego automático en curso")
        g.status, g.paused_at = "paused", utcnow()
    elif action == "resume":
        if g.status != "paused":
            raise HTTPException(status_code=400, detail="Ese juego no está en pausa")
        g.paused_seconds = int(g.paused_seconds or 0) + int((utcnow() - g.paused_at).total_seconds())
        g.status, g.paused_at = "running", None
    elif action == "next":
        if g.status != "running" or g.pace != "manual":
            raise HTTPException(status_code=400, detail="Solo se suelta la balota en un juego manual en curso")
        if g.manual_count < min(g.stop_at or core.BALLS, core.BALLS):
            g.manual_count += 1
        settle(db, g)
    elif action == "finish":
        if g.status not in LIVE:
            raise HTTPException(status_code=400, detail="Ese juego no está en curso")
        p = progress(g)
        winners = []
        if body is not None and body.card_number:
            card = db.query(BingoCard).filter_by(event_id=event.id, number=body.card_number).first()
            winners = [{"card": body.card_number, "name": (card.holder_name if card else None) or (body.winner_name or "")}]
        elif body is not None and (body.winner_name or "").strip():
            winners = [{"card": None, "name": " ".join(body.winner_name.split())}]
        g.status, g.final_count, g.finished_at, g.paused_at, g.winners_json = "finished", p["count"], utcnow(), None, json.dumps(winners)
        audit_actions.record(db, staff, "finish", "bingo_game", g.id, None, f"evento {event.id}: terminado a mano en la balota {p['count']}")
    else:
        if g.status == "finished":
            raise HTTPException(status_code=400, detail="Ese juego ya terminó")
        g.status = "cancelled"
        audit_actions.record(db, staff, "cancel", "bingo_game", g.id, None, f"evento {event.id}")
    db.commit()
    _forget(event.id)
    return _json(_overview(db, event, request))


# ------------------------------------------------------------------ pantallas públicas (copia en memoria: la base no se lee por cada celular)
_IDLE = display_rest.IdleClock(time.monotonic)          # por evento: hace cuánto no hay un juego en curso (para el reposo de las pantallas)
_FRESH: dict = {}         # event_id -> último «consulta ya» atendido (tope: uno cada 5 s por evento)
_SNAP: dict = {}          # event_id -> (vence, datos)
_TOKENS: dict = {}        # token de pantalla o de cartón -> (vence, datos)
SNAP_LIVE, SNAP_IDLE, TOKEN_TTL = 2.0, 10.0, 300.0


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
    cfg = db.query(BingoConfig).filter_by(event_id=event_id).first()
    g = _current(db, event_id)
    if g is not None:
        db.expunge(g)          # la copia vive fuera de la sesión: su avance se calcula con el reloj
    data = {"event_name": event.name, "voice": _settings(cfg)["voice"], "game": g, "event_status": event.status}
    live = g is not None and g.status in LIVE and not progress(g)["finished"]
    rest = display_rest.cadence(live=live, event_status=event.status, idle_seconds=_IDLE.seconds_idle(event_id, live))["rest"]
    _SNAP[event_id] = (now + (SNAP_LIVE if live else (display_rest.REST if rest else SNAP_IDLE)), data)
    if len(_SNAP) > 500:
        for k in [k for k, v in _SNAP.items() if v[0] <= now]:
            _SNAP.pop(k, None)
    return data


def _public_state(db: Session, event_id: int, fresh: bool = False) -> dict:
    snap = _snapshot(db, event_id, fresh)
    if snap is None:
        raise HTTPException(status_code=404, detail="Pantalla no disponible")
    g = snap["game"]
    game = game_json(g) if g is not None else None
    live = bool(game and game["status"] in LIVE)
    pace = display_rest.cadence(live=live, event_status=snap["event_status"], idle_seconds=_IDLE.seconds_idle(event_id, live))
    return {"event_name": snap["event_name"], "voice": snap["voice"], "game": game, "poll": pace["poll"], "rest": pace["rest"]}


def _token(db: Session, token: str, kind: str) -> dict:
    now = time.monotonic()
    hit = _TOKENS.get((kind, token))
    if hit and hit[0] > now:
        if hit[1] is None:
            raise HTTPException(status_code=404, detail="No disponible")
        return hit[1]
    data = None
    if kind == "display":
        cfg = db.query(BingoConfig).filter(BingoConfig.display_token == token).first()
        data = {"event_id": cfg.event_id} if cfg is not None else None
    else:
        card = db.query(BingoCard).filter(BingoCard.token == token).first()
        data = {"event_id": card.event_id, "number": card.number, "cells": _cells(card), "holder": card.holder_name or ""} if card is not None else None
    if len(_TOKENS) > 20000:
        _TOKENS.clear()
    _TOKENS[(kind, token)] = (now + (TOKEN_TTL if data else 20.0), data)
    if data is None:
        raise HTTPException(status_code=404, detail="No disponible")
    return data


def _page(request: Request, name: str, context: dict) -> HTMLResponse:
    from app.main import templates          # import tardío: main.py importa este módulo
    return templates.TemplateResponse(request=request, name=name, context=context)


_GONE = "<h3 style='font-family:sans-serif;text-align:center;margin-top:20vh'>Pantalla no disponible</h3>"


@public_router.get("/bingo/c/{token}", response_class=HTMLResponse)
def card_page(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        card = _token(db, token, "card")
        snap = _snapshot(db, card["event_id"])
    except HTTPException:
        snap = None
    if snap is None:
        return HTMLResponse(_GONE, status_code=404)
    return _page(request, "bingo_card.html", {"token": token, "event_name": snap["event_name"]})


@public_router.get("/bingo/c/{token}/state")
def card_state(token: str, fresh: bool = False, db: Session = Depends(get_db)):
    card = _token(db, token, "card")
    state = _public_state(db, card["event_id"], fresh)
    g, done_at = state["game"], None
    if g and g["balls"]:
        snap = _snapshot(db, card["event_id"])
        done_at = core.completion_index(core.card_needs(card["cells"], _masks(snap["game"])), core.positions(g["balls"]))
    return JSONResponse({**state, "card": {"number": card["number"], "cells": card["cells"], "holder": card["holder"], "complete_at": done_at}}, headers={"Cache-Control": "no-store"})


@public_router.get("/bingo/{token}", response_class=HTMLResponse)
def display_page(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        snap = _snapshot(db, _token(db, token, "display")["event_id"])
    except HTTPException:
        snap = None
    if snap is None:
        return HTMLResponse(_GONE, status_code=404)
    return _page(request, "bingo_display.html", {"token": token, "event_name": snap["event_name"]})


@public_router.get("/bingo/{token}/state")
def display_state(token: str, fresh: bool = False, db: Session = Depends(get_db)):
    return JSONResponse(_public_state(db, _token(db, token, "display")["event_id"], fresh), headers={"Cache-Control": "no-store"})
