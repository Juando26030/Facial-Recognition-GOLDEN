"""Reglas de la asamblea (docs/30, fase 6). Módulo PURO (sin base de datos): quórum, conteo ponderado de una pregunta y distancia al área delimitada.

Cada votante tiene un PESO (coeficiente) = el propio más el «peso extra» que la asamblea le haya dado. Quien lleva un poder vota también por su representado: son votos separados, cada uno con
el peso de su dueño, así el resultado distingue lo propio de lo que llega por poder.
Mayorías (sobre PESO):
  simple      gana la opción con más peso entre los votos válidos emitidos (en sí/no: «sí» > «no»; las abstenciones no cuentan)
  absolute    la opción necesita más de la mitad del peso PRESENTE (presentes + representados por poder)
  qualified   la opción necesita al menos X % del peso TOTAL de la asamblea (todos los coeficientes, estén o no)
Un voto anulado (fuera del área delimitada o sin ubicación) no cuenta para ninguna opción, pero sí queda registrado."""
import math
from decimal import Decimal
from typing import Optional

KINDS = ("yes_no", "single", "multiple")
MAJORITIES = ("simple", "absolute", "qualified")
YES_NO = (("yes", "Sí"), ("no", "No"), ("abstain", "Abstención"))
HUNDRED = Decimal(100)


def D(v) -> Decimal:
    if v is None or v == "":
        return Decimal(0)
    return v if isinstance(v, Decimal) else Decimal(str(v))


def pct(part, whole) -> float:
    whole = D(whole)
    return float((D(part) / whole * HUNDRED).quantize(Decimal("0.01"))) if whole > 0 else 0.0


def quorum(*, total_weight, present_weight, total_people: int, present_people: int, basis: str = "weight", percent=50) -> dict:
    """¿Hay quórum? `basis` weight = por coeficientes · people = por número de personas. Se cumple con MÁS del `percent` % (50 = la mitad más algo)."""
    value = pct(present_weight, total_weight) if basis == "weight" else pct(present_people, total_people)
    return {"basis": basis, "required": float(percent), "weight_percent": pct(present_weight, total_weight), "people_percent": pct(present_people, total_people),
            "present_weight": float(D(present_weight)), "total_weight": float(D(total_weight)), "present_people": present_people, "total_people": total_people,
            "reached": value > float(percent) or (float(percent) >= 100 and value >= 100)}


def tally(*, kind: str, options: list, votes: list, majority: str = "simple", majority_percent=50, total_weight=0, present_weight=0) -> dict:
    """Resultado de una pregunta. `options` = [{id, text}] · `votes` = [{options: [ids], weight, status}] (status valid | annulled).
    Devuelve por opción su peso y número de votos, los porcentajes sobre lo emitido, y la decisión según la mayoría pedida."""
    by = {o["id"]: {"id": o["id"], "text": o["text"], "weight": Decimal(0), "votes": 0} for o in options}
    cast_w, cast_n, annulled = Decimal(0), 0, 0
    for v in votes:
        if v.get("status") == "annulled":
            annulled += 1
            continue
        w = D(v.get("weight"))
        cast_w += w
        cast_n += 1
        for oid in dict.fromkeys(v.get("options") or []):
            if oid in by:
                by[oid]["weight"] += w
                by[oid]["votes"] += 1
    counted = cast_w if kind != "yes_no" else sum((by[k]["weight"] for k in ("yes", "no") if k in by), Decimal(0))      # en sí/no la abstención no entra a la base de la mayoría simple
    rows = [{"id": o["id"], "text": o["text"], "weight": float(o["weight"]), "votes": o["votes"], "percent": pct(o["weight"], cast_w)} for o in by.values()]
    contenders = [o for o in by.values() if not (kind == "yes_no" and o["id"] == "abstain")]
    top = max(contenders, key=lambda o: o["weight"], default=None)
    tie = bool(top) and sum(1 for o in contenders if o["weight"] == top["weight"]) > 1
    if majority == "absolute":
        base, need = D(present_weight), Decimal(50)
        ok = lambda o: base > 0 and o["weight"] * 2 > base  # noqa: E731
    elif majority == "qualified":
        base, need = D(total_weight), D(majority_percent)
        ok = lambda o: base > 0 and o["weight"] * HUNDRED >= base * need  # noqa: E731
    else:
        base, need = counted, Decimal(50)
        ok = lambda o: o["weight"] > 0 and not tie  # noqa: E731
    winner = top if top is not None and top["weight"] > 0 and not tie and ok(top) else None
    if kind == "yes_no":
        yes = by.get("yes")
        approved: Optional[bool] = bool(yes and winner is yes)
        decision = "Aprobada" if approved else ("Empate" if tie and majority == "simple" else "No aprobada")
    else:
        approved = None
        decision = f"Gana: {winner['text']}" if winner else ("Empate" if tie else "Ninguna opción alcanza la mayoría")
    return {"options": rows, "cast_weight": float(cast_w), "cast_votes": cast_n, "annulled": annulled, "base_weight": float(base), "needed_percent": float(need), "majority": majority,
            "winner": winner["id"] if winner else None, "approved": approved, "decision": decision if cast_n else "Sin votos"}


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Metros entre dos puntos (fórmula del semiverseno)."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


MAX_POLYGON = 40


def clean_polygon(points) -> list:
    """El área dibujada en el mapa: lista de [lat, lng] (3 a 40 vértices). Lo que no sirva se descarta; con menos de 3 puntos válidos no hay polígono ([])."""
    out = []
    for p in points or []:
        try:
            lat, lng = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180 and (not out or out[-1] != [round(lat, 6), round(lng, 6)]):
            out.append([round(lat, 6), round(lng, 6)])
    out = out[:MAX_POLYGON]
    return out if len(out) >= 3 else []


def in_polygon(poly: list, lat: float, lng: float) -> bool:
    """¿El punto cae dentro del polígono? (trazado de rayos; a la escala de un salón o un conjunto la tierra se toma plana)."""
    inside, n = False, len(poly)
    for i in range(n):
        y1, x1 = poly[i]
        y2, x2 = poly[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def polygon_distance_m(poly: list, lat: float, lng: float) -> float:
    """Metros del punto al borde más cercano del polígono (plano local: un grado de longitud se encoge con el coseno de la latitud)."""
    kx, ky = 111320.0 * math.cos(math.radians(lat)), 110540.0
    best = float("inf")
    for i in range(len(poly)):
        ay, ax = (poly[i][0] - lat) * ky, (poly[i][1] - lng) * kx
        by, bx = (poly[(i + 1) % len(poly)][0] - lat) * ky, (poly[(i + 1) % len(poly)][1] - lng) * kx
        dx, dy = bx - ax, by - ay
        t = 0.0 if not (dx or dy) else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def inside_area(geo: Optional[dict], lat, lng, accuracy=None) -> tuple:
    """(¿vale el voto?, motivo si no). Sin área encendida siempre vale. Con área: sin ubicación o fuera → no vale. El área es el polígono dibujado en el mapa (`polygon`) o, si no se
    dibujó, el círculo de centro y radio. La imprecisión que reporta el celular se le concede hasta un tope de 100 m (un GPS bajo techo puede errar varias decenas de metros)."""
    if not geo or not geo.get("enabled"):
        return True, ""
    if lat is None or lng is None:
        return False, "sin ubicación"
    try:
        lat, lng = float(lat), float(lng)
        slack = min(max(float(accuracy or 0), 0.0), 100.0)
        poly = clean_polygon(geo.get("polygon"))
        if poly:
            if in_polygon(poly, lat, lng):
                return True, ""
            d = polygon_distance_m(poly, lat, lng)
            return (True, "") if d <= slack else (False, f"fuera del área ({int(d)} m)")
        d = distance_m(float(geo["lat"]), float(geo["lng"]), lat, lng)
        return (True, "") if d <= float(geo.get("radius_m") or 0) + slack else (False, f"fuera del área ({int(d)} m)")
    except (TypeError, ValueError, KeyError):
        return False, "sin ubicación"


# ------------------------------------------------------------------ acta (3-dic-2026): el contenido, sin formato
def _g(n) -> str:
    return format(float(n or 0), "g").replace(".", ",")


def quorum_sentence(q: dict) -> str:
    return (f"Presentes y representados: {q['present_people']} de {q['total_people']} personas ({_g(q['people_percent'])} %), que suman {_g(q['present_weight'])} de "
            f"{_g(q['total_weight'])} en coeficientes ({_g(q['weight_percent'])} %). Por poder: {q['by_proxy_people']} persona(s). "
            f"Quórum {'ALCANZADO' if q['reached'] else 'NO alcanzado'} (se exige más del {_g(q['required'])} % por {'coeficientes' if q['basis'] == 'weight' else 'personas'}).")


def acta_body(quorum: dict, questions: list, nominal: dict) -> list:
    """El cuerpo del acta como piezas simples ({"t": "h" | "p" | "table"}), que dibuja el diseñador de PDF del CRM (bloque «Cuerpo del acta», app/crm/quote_layout._body).
    `nominal`: {id de pregunta: [(unidad, nombre, voto, coeficiente, vía)]} solo de las preguntas de voto nominal."""
    out: list = [{"t": "h", "text": "Quórum"}, {"t": "p", "text": quorum_sentence(quorum), "gap": 10}]
    states = {"draft": "No se abrió", "open": "ABIERTA (resultado parcial)", "closed": "Cerrada"}
    for i, q in enumerate(questions, start=1):
        r = q.get("result") or {}
        out.append({"t": "h", "text": f"{i}. {q['text']}", "gap": 2})
        qualified = f" ({_g(q.get('majority_percent'))} %)" if q.get("majority") == "qualified" else ""
        out.append({"t": "p", "text": f"{q['kind_label']} · {q['majority_label']}{qualified} · {'voto secreto' if q['secret'] else 'voto nominal'} · {states.get(q['status'], q['status'])}", "size": 9, "gray": 35})
        if q["status"] == "draft":
            out.append({"t": "gap", "height": 6})
            continue
        out.append({"t": "table", "head": ["Opción", "Votos", "Coeficiente", "% de lo votado"], "widths": [5, 2, 2, 2], "aligns": ["left", "right", "right", "right"],
                    "rows": [[o["text"], str(o["votes"]), _g(o["weight"]), _g(o["percent"]) + " %"] for o in r.get("options", [])]})
        out.append({"t": "p", "text": f"Votos válidos: {r.get('cast_votes', 0)} (coeficiente {_g(r.get('cast_weight', 0))}). Anulados: {r.get('annulled', 0)}. Resultado: {r.get('decision', '')}.", "bold": True})
        rows = nominal.get(q["id"])
        if rows:
            out.append({"t": "p", "text": "Votos nominales", "size": 9, "bold": True, "gap": 1})
            out.append({"t": "table", "size": 8, "head": ["Unidad", "Nombre", "Voto", "Coef.", "Vía"], "widths": [3, 6, 4, 2, 2.5], "aligns": ["left", "left", "left", "right", "left"],
                        "rows": [[unit, name, choice, _g(weight), via] for unit, name, choice, weight, via in rows]})
        out.append({"t": "gap", "height": 10})
    return out
