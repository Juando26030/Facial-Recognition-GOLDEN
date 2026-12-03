# 31 — Revisión de costos de Neon y Cloud (fase 8 del bloque de diciembre, 3-dic-2026)

Pedido de Juan David: revisar toda la aplicación para bajar el gasto de Neon y de Google Cloud como máxima prioridad, **sin dañar nada de lo que ya funciona**.
Esta revisión se hizo leyendo el código y la configuración de despliegue del repositorio. **No se midió la factura real ni la consola de Neon o de Google**: lo que aquí dice «ahorra» es
el efecto esperado por cómo funciona cada cosa, no una cifra medida. Las cifras reales salen de «Gastos › Infraestructura» después de un mes con estos cambios.

## Cómo se gasta (para leer el resto)
- **Neon** cobra sobre todo por el tiempo que la base está **despierta** (y por cuánta capacidad usa mientras lo está). Se apaga sola a los 5 minutos sin consultas. Por eso lo que más cuesta
  no es una consulta pesada: es cualquier cosa que pregunte «¿hay algo nuevo?» cada pocos segundos **cuando nadie está trabajando**, porque no la deja dormir nunca.
- **Cloud Run** cobra por el tiempo en que atiende peticiones (y por las instancias mínimas que se dejen encendidas). Sin peticiones baja a cero.
- Durante un evento en proceso la base está despierta de todos modos por el registro en la puerta: ahí un sondeo no agrega costo de base.

## Lo que ya estaba bien (no se tocó)
| Qué | Dónde | Por qué está bien |
|---|---|---|
| Tarea de operaciones «económica» | `app/ops_runner.py › economic` | Cada paso decide por su última ejecución (guardada en el almacenamiento, sin abrir la base); sin actividad solo sondea cada 4 h y respalda cada 8 h |
| Instancias mínimas y capacidad de Neon según haya eventos cerca | `app/warmup.py` | Sin eventos cercanos baja las instancias a cero y deja a Neon en su apagado normal de 5 min |
| Puerta de inactividad de las pantallas del personal | `static/js/toast.js › GW.poll` | Una pestaña sin uso 60 s deja de consultar; `tests/js/gw_idle_gate_check.js` audita cada `setInterval` |
| Sondas de vida | `/health` | No toca la base; `/ready` solo al arrancar |
| Formulario público | `forms_public` | Página, estado y cotización salen de una copia en memoria |
| Pantalla de turnos (TV) | `queue_svc.snapshot` | Una consulta cada 3 s por proceso como máximo, y se pausa con la pestaña oculta |
| Notificaciones (fase 1) | `app/notifications.py` | Por empuje: nada consulta; los recordatorios son una tarea programada a su hora |

## Lo que se cambió en esta fase
| # | Problema encontrado | Cambio | Efecto esperado |
|---|---|---|---|
| 1 | **Pantalla del sorteo de la ruleta** (`/r/<código>`): consultaba la base cada 1,5 s **siempre**, también con la pestaña oculta y días después del evento. Una pestaña de proyector olvidada mantenía a Neon despierto las 24 horas | Ya no consulta con la pestaña oculta; con un giro autorizado o reciente sigue a 1,5 s y sin nada pasa a 4 s; si el evento **no** está en proceso y lleva 30 min sin sorteos entra en **reposo** (consulta cada 15 min) hasta que alguien toque la pantalla | El mayor de la revisión: una pestaña olvidada deja dormir la base. Durante un evento en proceso el comportamiento es el de siempre |
| 2 | Las pantallas nuevas (bingo, cartón virtual, asamblea, enlace del votante) habrían tenido el mismo problema al quedar abiertas | Regla única en `app/display_rest.py`: 2 s con algo en vivo, 10 s durante el evento, 15 s fuera del evento y **reposo** (15 min) tras 30 min sin nada en vivo; tocar la pantalla consulta al instante. Todas leen una copia en memoria: mil celulares cuestan lo mismo que uno | Las pantallas nuevas nacen sin ese costo |
| 3 | Zonas e Inventario del kiosco refrescaban la lista de personas cada 60 s aunque la pestaña no se usara (desde el 28-nov) | Pasan por la puerta de inactividad (se hizo en la fase 1) | Una pestaña del kiosco olvidada ya no despierta la base cada minuto |
| 4 | La escarapela digital pedía códigos QR nuevos aunque el celular tuviera la pantalla apagada o la pestaña oculta | Solo los pide con la página a la vista | Menos peticiones sueltas fuera del evento |
| 5 | Los avisos de la campana y los trabajos de avisos ya enviados no se borraban nunca | La purga diaria borra los avisos **leídos** de más de 180 días y los trabajos **terminados** de avisos y recordatorios de más de 45 días | La base no crece sin límite por las notificaciones |
| 6 | Los módulos nuevos podían traer sondeos | Polla: ninguna página sondea y la tabla está guardada. Bingo automático: nadie «avanza» el juego, las balotas se calculan con el reloj | Nada nuevo consulta por su cuenta |

## Lo que recomiendo y NO hice (necesita tu decisión o tu consola)
1. **Staging:** la tarea horaria de operaciones también corre en staging. Si no se está probando, dejarla en pausa evita que su base despierte cada pocas horas:
   `bash deploy/gcp/scheduler.sh staging check` muestra el estado. Yo no toco la nube.
2. **Revisar en la consola de Neon** que los dos proyectos tengan el apagado automático en 5 minutos y el mínimo de capacidad en 0,25 (es lo que el código pide; conviene confirmarlo una vez).
3. **Impresión compartida** (`static/js/shared-print.js`): el equipo anfitrión consulta cada 1,5 s mientras atiende a otros. Solo pasa durante el evento, así que no lo toqué; si un anfitrión
   queda abierto después del evento sí mantiene despierta la base. Se le puede aplicar la misma regla de reposo, pero toca la impresión compartida y prefiero que lo decidas tú.
4. **Bandeja de reimpresiones** (cada 10 s) y **estado de ingreso de digitadores** (cada 10 s): ya se pausan sin uso. Podrían pasar a empuje con las notificaciones de la fase 1; es un cambio
   mediano y sin urgencia.
5. **Medir**: después de un mes, comparar en «Gastos › Infraestructura» el costo de Neon del mes contra el anterior. Si la base sigue despierta fuera de eventos, el siguiente paso es mirar en
   Neon a qué horas hubo actividad y cruzarlo con los registros de Cloud Run.

## Reglas que quedan para lo que se construya después
- Una pantalla pública nueva usa `display_rest.cadence` y una copia en memoria; nunca `setInterval` y nunca consulta con la pestaña oculta.
- Una pantalla del personal que refresque sola usa `GW.poll`.
- Lo que deba pasar «a una hora» es UNA tarea de la cola con su hora (`notifications.kick_later`), no una revisión periódica.
- Los totales que se muestran mucho (tabla de la polla, resultados cerrados de la asamblea) se guardan cuando cambia el dato, no se recalculan al mostrarlos.


## Añadido al cerrar el bloque (3-dic-2026): medidor de consumo por evento
`app/usage_meter.py` mide cuánto servidor gasta cada evento para repartir la factura. Su propio costo se cuidó con la misma regla de este documento:
- contar es sumar en memoria; no hay consulta ni escritura por petición;
- se guarda como mucho cada 5 minutos, y solo al terminar una petición de un evento (esa petición ya tenía la base despierta): una sentencia por evento con tráfico;
- sin tráfico no se guarda nada, así que nunca despierta a Neon; las pantallas públicas por código (bingo, asamblea, escarapela) no se miden;
- se apaga con `USAGE_METER=0` si algún día se quiere descartar.
