"""Progreso EN VIVO del sorteo para la pantalla del operador (17-dic-2026, pedido de Juan David: «si puse 20 personas por ejecución tengo que saber en cuál voy»).

Reglas puras (sin base ni reloj propio: todo entra por parámetro) para poder probarlas solas.

De dónde sale cada dato:
  · la autorización vigente y la fila de sorteos los tiene el servidor (roulette_configs.authorized_json / behavior_json.queue);
  · el ganador que se está revelando lo sabe SOLO la pantalla del proyector (la animación corre allá, uno por uno): la pantalla que giró lo informa con
    POST /r/<token>/progress al empezar y tras cada ganador, y queda en behavior_json["live"] = {"draw_id", "shown", "total", "at", "queue_step", "queue_total"}.

Estados (`state`):
  girando                   hay un sorteo revelándose en la pantalla (ganador `step` de `total`)
  listo                     el operador autorizó y la pantalla aún no gira (en una fila: el paso siguiente ya está habilitado)
  terminado                 el último sorteo terminó y no hay autorización vigente
  interrumpido              la pantalla dejó de informar a mitad del sorteo (se cerró, se fue la red…)
  esperando_autorizacion    no hay nada en curso ni autorizado
"""
from datetime import datetime
from typing import Optional

STALE_SECONDS = 600          # sin noticias de la pantalla en 10 min con el sorteo a medias → «interrumpido»
START_GRACE_SECONDS = 150    # un sorteo recién creado sin ningún informe aún (giro libre: hasta 2 min girando) se cuenta como «girando»


def _age(now: datetime, iso: Optional[str]) -> float:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds()
    except (TypeError, ValueError):
        return float("inf")


def clean_report(data: dict, latest_id: Optional[int], latest_total: int) -> Optional[dict]:
    """Lo que manda la pantalla, validado: solo del ÚLTIMO sorteo del evento y con números dentro de rango. None si no sirve."""
    try:
        draw_id = int(data.get("draw_id"))
        shown = int(data.get("shown"))
        qs = int(data.get("queue_step") or 0)
        qt = int(data.get("queue_total") or 0)
    except (TypeError, ValueError, AttributeError):
        return None
    if not latest_id or draw_id != latest_id:
        return None
    return {"draw_id": draw_id, "shown": max(0, min(shown, latest_total)), "total": latest_total,
            "queue_step": max(0, min(qs, 99)), "queue_total": max(0, min(qt, 99))}


def progress(auth: Optional[dict], queue_total: int, latest: Optional[dict], live: Optional[dict], now: datetime) -> dict:
    """`latest` = {"id", "total", "created_at" (iso)} del último sorteo del evento (o None); `live` = lo último que informó la pantalla."""
    out = {"state": "esperando_autorizacion", "title": "Esperando autorización", "detail": "No hay ningún sorteo en curso.",
           "step": 0, "total": 0, "shown": 0, "remaining": 0, "queue_step": 0, "queue_total": 0, "draw_id": None}
    if auth and auth.get("queue"):
        out["queue_step"], out["queue_total"] = int(auth.get("step", 0)) + 1, int(queue_total or 0)

    running = None
    if latest:
        total = int(latest.get("total") or 0)
        mine = live if (live and live.get("draw_id") == latest.get("id")) else None
        if mine is not None:
            shown = max(0, min(int(mine.get("shown") or 0), total))
            if shown < total:
                running = "interrumpido" if _age(now, mine.get("at")) > STALE_SECONDS else "girando"
            else:
                running = "terminado"
            if mine.get("queue_total"):
                out["queue_step"], out["queue_total"] = int(mine.get("queue_step") or 0), int(mine["queue_total"])
        else:
            shown = 0
            running = "girando" if total and _age(now, latest.get("created_at")) < START_GRACE_SECONDS else "terminado"
            if running == "terminado":
                shown = total
        out.update(draw_id=latest.get("id"), total=total, shown=shown, remaining=total - shown)
        out["step"] = min(shown + 1, total) if running in ("girando", "interrumpido") else shown

    queue_txt = f" · sorteo {out['queue_step']} de {out['queue_total']} de la fila" if out["queue_total"] > 1 else ""
    if running == "girando":
        out["state"] = "girando"
        out["title"] = f"Ejecución {out['step']} de {out['total']}"
        out["detail"] = f"Girando{queue_txt}. Ganadores ya sacados: {out['shown']} · faltan {out['remaining']}."
    elif running == "interrumpido":
        out["state"] = "interrumpido"
        out["title"] = f"Ejecución {out['step']} de {out['total']}"
        out["detail"] = f"La pantalla del sorteo dejó de informar. Ganadores ya sacados: {out['shown']} · faltan {out['remaining']}."
    elif auth:
        out["state"] = "listo"
        out["title"] = "Autorizado: esperando el giro"
        last = f" El sorteo anterior terminó con {out['shown']} de {out['total']} ganadores." if latest and out["total"] else ""
        out["detail"] = f"El botón «Girar» ya está activo en la pantalla{queue_txt}.{last}"
    elif running == "terminado":
        out["state"] = "terminado"
        out["title"] = f"Terminado · {out['shown']} de {out['total']}"
        out["detail"] = "El último sorteo terminó. Para otro giro, autorízalo." if out["total"] else "El último sorteo terminó."
    return out
