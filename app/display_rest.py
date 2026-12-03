"""Cada cuánto consulta una pantalla pública de exhibición (bingo, asamblea, ruleta) y cuándo entra en REPOSO (docs/30, fase 8: costo de nube).

Por qué: una pestaña de proyector olvidada abierta, consultando cada pocos segundos, mantiene despierta la base de Neon día y noche aunque no haya nadie trabajando. Regla (pura, sin base):
  · hay algo en vivo (juego en curso, votación abierta, giro autorizado)  → cada 2 s
  · el evento está «en proceso» y no hay nada en vivo                      → cada 10 s (durante el evento la base ya está despierta por el registro en la puerta)
  · el evento NO está en proceso y hubo algo en vivo hace menos de 30 min  → cada 15 s
  · el evento NO está en proceso y lleva más de 30 min sin nada en vivo    → REPOSO: cada 15 min; la pantalla lo dice y, al tocarla o pulsar una tecla, consulta al instante y vuelve a su ritmo
Nunca entra en reposo durante un evento en proceso (ahí una pantalla que tarda en reaccionar sí sería un problema)."""
LIVE, EVENT, IDLE, REST = 2, 10, 15, 900
REST_AFTER = 1800.0


def cadence(*, live: bool, event_status: str, idle_seconds: float) -> dict:
    if live:
        return {"poll": LIVE, "rest": False}
    if event_status == "en_proceso":
        return {"poll": EVENT, "rest": False}
    if idle_seconds < REST_AFTER:
        return {"poll": IDLE, "rest": False}
    return {"poll": REST, "rest": True}


class IdleClock:
    """Por proceso: cuándo fue la última vez que se vio algo en vivo en cada evento (reloj monótono inyectable para las pruebas)."""

    def __init__(self, now):
        self._now, self._last = now, {}

    def seconds_idle(self, key, live: bool) -> float:
        t = self._now()
        if live or key not in self._last:
            self._last[key] = t
            if len(self._last) > 2000:
                for k in sorted(self._last, key=self._last.get)[:1000]:
                    self._last.pop(k, None)
        return t - self._last[key]

    def clear(self) -> None:
        self._last.clear()
