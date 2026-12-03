"""Cuánto se le paga a un digitador por una jornada (docs/30, fase 3). Módulo PURO (sin base de datos): lo usan la liquidación, la cuenta de cobro y las pruebas.

Regla (decidida con Juan David el 3-dic-2026): manda lo más específico →
  1. valor ACORDADO para ese digitador en ese evento,
  2. tarifa PROPIA del digitador,
  3. valor del TIPO de jornada.
En 1 y 2 el valor es «por jornada completa» y se multiplica por el factor del tipo (media jornada = 0,5). A eso se suman las horas extra (valor de la hora extra del evento) y se resta el
descuento por llegar tarde SI el evento lo tiene encendido (valor fijo o porcentaje de la jornada, sin tocar las horas extra). «No llegó» = 0. Nunca da negativo. Todo en Decimal, a pesos con 2 decimales."""
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

CENT = Decimal("0.01")
LATE_MODES = ("none", "fixed", "percent")
STATUSES = ("on_time", "late", "absent")


def D(v) -> Decimal:
    if v is None or v == "":
        return Decimal(0)
    return v if isinstance(v, Decimal) else Decimal(str(v))


def money(v) -> Decimal:
    return D(v).quantize(CENT, rounding=ROUND_HALF_UP)


def base_value(type_amount, type_factor, own_rate=None, agreed=None) -> tuple:
    """(valor de la jornada, de dónde salió: 'agreed' | 'own' | 'type')."""
    factor = D(type_factor) if type_factor not in (None, "") else Decimal(1)
    if agreed is not None and D(agreed) > 0:
        return money(D(agreed) * factor), "agreed"
    if own_rate is not None and D(own_rate) > 0:
        return money(D(own_rate) * factor), "own"
    return money(type_amount), "type"


def shift_pay(*, status: str, type_amount=0, type_factor=1, own_rate=None, agreed=None, extra_hours=0, extra_hour_value=0, late_mode: str = "none", late_value=0) -> dict:
    """Desglose de una jornada: {base, source, extra, discount, total}."""
    if status == "absent":
        return {"base": Decimal(0), "source": "absent", "extra": Decimal(0), "discount": Decimal(0), "total": Decimal(0)}
    base, source = base_value(type_amount, type_factor, own_rate, agreed)
    extra = money(max(D(extra_hours), Decimal(0)) * max(D(extra_hour_value), Decimal(0)))
    discount = Decimal(0)
    if status == "late":
        if late_mode == "fixed":
            discount = money(D(late_value))
        elif late_mode == "percent":
            discount = money(base * min(max(D(late_value), Decimal(0)), Decimal(100)) / Decimal(100))
    discount = min(discount, base)
    return {"base": base, "source": source, "extra": extra, "discount": discount, "total": money(base + extra - discount)}


def invoice_state(amount, collected, due_on, today, voided: bool = False) -> str:
    """Estado de una factura: anulada | pagada | parcial | vencida | pendiente."""
    if voided:
        return "anulada"
    amount, collected = money(amount), money(collected)
    if collected >= amount and amount > 0:
        return "pagada"
    if due_on is not None and due_on < today:
        return "vencida"
    return "parcial" if collected > 0 else "pendiente"


def mask_account(number: Optional[str]) -> str:
    digits = "".join(ch for ch in str(number or "") if ch.isalnum())
    return digits[-4:] if digits else ""


def parse_money(raw) -> Decimal:
    """Texto escrito por una persona en Colombia → Decimal. «120.000», «120,000», «$ 1.250.000,50», «1250000.5» y «80000» se entienden; lo que no es un número lanza ValueError.
    Regla: con punto Y coma, el último de los dos es el decimal; con uno solo repetido o seguido de exactamente 3 cifras, es separador de miles."""
    if isinstance(raw, (int, float, Decimal)) and not isinstance(raw, bool):
        return Decimal(str(raw))
    s = str(raw or "").replace("$", "").replace(" ", "").replace(" ", "").strip()
    if not s:
        raise ValueError("vacío")
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        s = s.replace("," if dec == "." else ".", "").replace(dec, ".")
    else:
        for sep in (".", ","):
            if sep in s:
                head, _, tail = s.rpartition(sep)
                if s.count(sep) > 1 or (len(tail) == 3 and head.lstrip("-").isdigit() and len(head.lstrip("-")) <= 3 and head.lstrip("-") != "0"):
                    s = s.replace(sep, "")
                else:
                    s = s.replace(sep, ".")
    try:
        return Decimal(s)
    except Exception:  # noqa: BLE001
        raise ValueError("no es un número") from None
