# 32 — Revisión de uso y estética de lo nuevo (3-dic-2026)

Pedido de Juan David: que lo desarrollado en diciembre (Contabilidad, Jornadas, Bingo, Asamblea, Pollas) se vea y se use **igual que el resto de Orum**, con el guardado unificado por pantalla,
fácil y configurable; conectar lo nuevo al cuestionario de configuración; y revisar en general lo redundante o difícil de encontrar.
Se hizo leyendo plantillas, JS y estilos contra `docs/ux/ESTANDARES_VISUALES.md`. **No se vio en pantalla:** la comprobación visual es en staging.

## Lo que se cambió
| Qué estaba distinto | Cómo quedó |
|---|---|
| Bingo, Asamblea, Pollas y Contabilidad tenían pestañas propias (no recordaban la última, otro manejo de teclado) | Usan el motor común (`static/js/params-save.js`, `id="paramsRoot"` + `data-tabs-key`): recuerdan la última pestaña por dispositivo, igual que Parámetros, Ruleta y Usuarios |
| Bingo, Asamblea y Pollas tenían su propio botón «Guardar ajustes» | Una sola barra «Guardar cambios» por pantalla (`_gw_savebar.html`): dice «Cambios sin guardar», guarda con Ctrl/Cmd + S y avisa al salir. Lo inmediato (agregar una pregunta, generar cartones, marcar una jornada) sigue siendo inmediato, como en el resto |
| En Asamblea, dibujar el área o «Tomar mi ubicación» no dejaba claro que faltaba guardar | Ahora marca «Cambios sin guardar» |
| En Pollas, salir de una polla con ajustes a medias los perdía sin avisar | Pregunta antes de salir |
| En Pollas el evento ligado se escribía con su NÚMERO | Se elige de una lista con el nombre del evento (solo los eventos de esa persona; `GET /api/pools/event-options`). Además un evento ajeno ya no se puede ligar |
| El cuestionario de configuración no conocía Bingo ni Asamblea | Sección nueva «Bingo y asamblea»: 4 preguntas y sus pendientes «Requiere acción» con enlace (generar cartones, traer votantes, escribir preguntas, delimitar el área). En Parámetros › Registro hay un bloque con los enlaces a Ruleta, Bingo y Asamblea |

## Lo que se revisó y ya estaba igual al resto (no se tocó)
- Encabezado de página (`.gw-page-head`), tarjetas, tablas, insignias, estados vacío/cargando/error con esqueleto, ventanas (`.gw-modal`) y avisos (`showToast`/`showConfirm`): las cinco pantallas nuevas usan solo clases `.gw-*` y tokens `--gw-*`.
- En toda la app no queda ningún `alert`/`confirm`/`prompt` del navegador.
- Formas de entrar: Contabilidad y Pollas están en el menú lateral y en el portal de inicio con su tarjeta animada; Bingo y Asamblea, en el menú del evento junto a la Ruleta; Jornadas, como pestaña de «Usuarios del evento».

## Lo que queda distinto en el RESTO de la app (no lo toqué: necesita tu decisión)
Son pantallas en producción y con eventos en curso; cambiarlas sin verlas es más riesgo que beneficio. Lista corta, de mayor a menor provecho:
1. **Pestañas con motor propio:** `inventario.html` (almacén) y `kiosk_formulario_editor.html`. Funcionan, pero no recuerdan la última pestaña.
2. **«Guardar» propio fuera de la barra única:** `calendario.html` (2), `kiosk_actas.html`, `plantilla_evento.html`, `plataforma.html`, `almacen_etiquetas.html`. Los diseñadores (`badge_editor`, editor de formularios) y las ventanas emergentes tienen su propio «Guardar» a propósito.
3. **Sin encabezado estándar:** `kiosk_roster.html` (Adjuntar base de datos) y `portal.html` (el portal tiene diseño propio a propósito).
4. **Menú del evento:** ya son 20 mosaicos. Propuesta: agrupar «Sorteos y votaciones» (Ruleta, Bingo, Asamblea) como grupo propio. No lo moví porque cambia de sitio botones que la gente ya conoce.
5. **Asamblea › Votantes:** unidad y peso se guardan al salir de la casilla (inmediato). Es cómodo para muchas filas, pero distinto de «todo queda pendiente». Dejarlo así o pasarlo a la barra única es decisión tuya.

## Regla que queda
Una pantalla nueva con pestañas o con ajustes: `id="paramsRoot"` + `data-tabs-key`, `params-save.js` antes del JS de la pantalla, `{% include "_gw_savebar.html" %}`, ajustes dentro de `[data-psave]` y `GWParams.register`. Nunca un botón «Guardar ajustes» propio (lo fija `tests/test_cierre_plan_dic.py`).
