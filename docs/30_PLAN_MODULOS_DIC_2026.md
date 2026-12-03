# 30 — Plan de módulos nuevos (diciembre 2026): guía de qué y cómo hacer

Definido con Juan David el 3-dic-2026. **Es la guía de trabajo de este bloque:** antes de empezar cada pieza se lee lo de su fase, y al terminarla se marca en «Estado» (al final) con su commit.
Si el código y este documento no coinciden, se corrige el que esté mal y se anota el porqué. Las reglas del repo (`CLAUDE.md`, `docs/REGLAS_INAMOVIBLES_Y_DECISIONES.md`) siguen mandando.

## 0. Principios para todo el bloque

### 0.1 Costo de nube primero (decisión de Juan David: «aplica para todo»)
- **Nada consulta por su cuenta.** Ninguna pantalla pregunta cada X segundos «¿hay algo nuevo?» contra la base. Lo que cambia se EMPUJA en el momento en que pasa (notificación al celular / a la pestaña abierta).
- **Lo programado se programa una vez.** Un recordatorio crea UNA tarea de Cloud Tasks con su hora exacta (`schedule_time`, máximo 30 días adelante); la base solo se despierta en ese momento. Lo que quede a más de 30 días lo encola el paso diario del Job de operaciones cuando entra en la ventana. Nada de Jobs cada 15 minutos.
- **Lo en vivo solo vive mientras está abierto.** Bingo, ruleta, asamblea y su pantalla pública consultan SOLO mientras la sesión está activa, y contra una respuesta en memoria del servicio (la base se lee como máximo cada pocos segundos por instancia). Sin nada en vivo, cero consultas.
- **Los totales se guardan, no se recalculan en cada vista** (tabla de posiciones de la polla, utilidad del evento): se recalculan cuando entra el dato que los cambia.
- En el servidor local no hay Cloud Tasks: lo programado lo despierta un hilo que duerme hasta la siguiente hora (`JOBS_BACKEND=db`); no cuesta nada.

### 0.2 Reglas que no se rompen
- Endpoints `def`; base compatible con el pooler de Neon; migraciones a mano (id ≤ 32); archivos solo por `app/storage.py`; trabajo de fondo por `app/jobs.py`; horas en UTC; nada de datos personales en logs; `toast.js`; tokens `--gw-*`; sin JS en línea; persona `PRUEBA` fuera de todo conteo (bingo, polla, asamblea, reportes).
- Ruta global nueva → decidir si el coordinador temporal (`app/event_only.py`) la puede abrir.
- Pantallas del kiosco que escriben → `gwFetch`/`GWOff.send` cuando tenga sentido sin red (el bingo y la asamblea necesitan red; la ruleta ya funciona en el servidor local).
- Datos de pago (cuentas bancarias) **cifrados** con `app/crypto.py`, nunca en la API completos (solo últimos 4 dígitos) ni en logs.
- Cada fase: pruebas (`tests/`), `ruff`, `node --check`, CHANGELOG, commit + push a `hotfix/codigo-obligatorio-2026-11-25`, comando de staging para Juan David. Producción solo con su autorización.

### 0.3 Lo que hace Juan David en la nube (y nada más)
- Fase 1: crear UNA llave de notificaciones al celular en Secret Manager con `deploy/gcp/webpush_secret.sh staging|production` (secreto `webpush-vapid-key` → variable `WEBPUSH_VAPID_KEY`; la pública se deriva). La cola de Cloud Tasks ya existe.

## Fase 1 — Asignación de contable e inventario + notificaciones de todo

**Asignación al evento.** Como el comercial y el coordinador: `events.accounting_staff_id` y `events.inventory_staff_id` (opcionales, uno por evento). Se eligen al crear/editar el evento entre cuentas con rol `contabilidad` / `almacen` (principal o sumado). El rol de inventario ya tiene sus pantallas: solo se integra al flujo y a los avisos.

**Notificaciones.** Ya existen `Notification`, `app/notifications.py › notify()` (campana + correo por la cola) y la campana. Se amplía:
- **Campana arriba a la derecha** en todas las pantallas del personal, con número de no leídas. Carga al abrir la página; después se actualiza SOLO por empuje (el service worker recibe la notificación y avisa a las pestañas abiertas). Sin sondeo.
- **Al celular / computador aunque la página esté cerrada:** Web Push estándar (VAPID) con el service worker que ya existe. Android/Chrome/Edge/escritorio: directo. **iPhone: solo si la persona agrega Orum a la pantalla de inicio** (regla de Apple, iOS 16.4+); la campana lo explica. Tablas: `push_subscriptions` (cuenta, endpoint, llaves, última vez que funcionó; se borra sola si el servicio responde 404/410).
- **Correo** solo para los avisos importantes (asignación a un evento, recordatorio de tarea/llamada del CRM, factura vencida, pago). El resto: campana + celular.
- **Preferencias por persona** (`notification_prefs`): por grupo de aviso, campana / celular / correo. Todo encendido por defecto.
- **Envío inmediato:** `notify()` encola `notification_push` en la MISMA transacción; la cola la despierta Cloud Tasks al instante. Idempotente.
- **Recordatorios programados** (`reminders`): tareas y llamadas del CRM, notas del calendario, vencimientos. «Avisarme» 1 día / 1 hora / 15 min antes o fecha y hora exactas. Cada uno crea su tarea de Cloud Tasks con la hora (ver 0.1). Si se cambia o borra la fecha, el recordatorio viejo se marca cancelado (la tarea llega y no hace nada).
- **A quién le llega** (los «involucrados»): coordinador, comercial, contable e inventario del evento; admins para lo de la empresa; el dueño de la tarea/oportunidad en el CRM; las cuentas asignadas al evento cuando corresponde. Nunca a quien hizo la acción.
- **Catálogo inicial de avisos** (se amplía en cada fase): evento creado / asignado a ti / cambió de estado / fechas cambiadas; base cargada a un evento (con conteo, sin nombres); inventario listo, salida y devolución, alertas de inventario (ya existen); CRM: oportunidad asignada, cambio de etapa, cotización aprobada, tarea o llamada próxima/vencida; calendario: recordatorios; legalización enviada/aprobada/rechazada; reimpresión pedida (ya existe); alertas del sistema (ya existen); fases siguientes: factura, cobro, pago a digitadores, gastos.
- Nunca datos personales de asistentes en el texto del aviso.

## Fase 2 — Digitador temporal fijo

- Nuevo tipo al crear usuarios temporales: **«Digitador fijo»** (`staff_users.shared_account = true`, rol digitador). Se asigna a varios eventos a la vez y entra desde varios equipos al mismo tiempo (no le aplica el límite de un dispositivo ni la aprobación de equipo de los temporales normales). **Sin fecha de vencimiento.**
- Al entrar pide **«¿Quién está usando esta cuenta?»** (nombre) y lo guarda en la sesión; el historial y la auditoría muestran «Cuenta fija · Nombre».
- **No cuenta para pagos de digitadores** (la usan varios).

## Fase 3 — Módulo contable (por evento) y pago a digitadores

**Ingresos del evento**
- **Factura:** adjuntar el PDF (número, valor, fecha de emisión, vencimiento) ligado a la cotización aprobada del CRM, **o** generarla con el diseñador de PDF de cotizaciones del CRM (nuevo tipo de documento «Factura» con sus propias plantillas). `event_invoices`.
- **Cobros:** fecha, valor, medio y soporte; admite pagos parciales; saldo pendiente y aviso de vencida. `event_collections`.

**Jornadas y pagos a digitadores**
- El **coordinador** marca en «Usuarios del evento › Llamado» (ya existe: a tiempo / tarde / no llegó) además **por día**: tipo de jornada y horas extra. `event_staff_shifts`.
- **Tipos de jornada** configurables por el contable (completa, media, nocturna…) con su valor. `pay_shift_types`.
- **Valor a pagar:** lo más específico manda → valor acordado para ese digitador en ese evento → tarifa propia del digitador → valor del tipo de jornada. Más horas extra.
- **Llegar tarde:** el evento decide si descuenta (no / valor fijo / porcentaje) — a veces sí, a veces no.
- **Directorio de digitadores** del contable: datos de contacto y **datos de pago cifrados** (banco, tipo y número de cuenta, Nequi/Daviplata). `staff_payment_info`.
- **Liquidación:** por rango de fechas o por evento, cuánto se le debe a cada uno y de qué eventos/jornadas sale. Se marca pagado con fecha y comprobante (`staff_payouts`). **Cuenta de cobro en PDF** de cada digitador.
- Rol: `contabilidad` (y admin). El coordinador solo marca jornadas.

## Fase 4 — Gastos por evento y tablero de gerencia

- **Gastos del evento** (`event_expenses`): digitadores (automático desde la fase 3), alquiler de equipos, transporte, alimentación, otros; con **proveedores** (`providers`), valor, fecha y soporte. Se suman las **legalizaciones aprobadas** del coordinador.
- **Infraestructura por consumo real del evento:** Google y Neon no facturan por evento, así que se MIDE lo que consume cada evento (peticiones y su tiempo, fotos guardadas, cálculos faciales, cargas, correos) y se reparte la factura real del mes en proporción. La medición se acumula en memoria y se guarda solo cuando ya hay tráfico (nunca despierta la base). `event_usage_daily`.
- **Tablero de gerencia** (en el panel de Gastos que ya existe): por evento, cliente y mes → cotizado (CRM) vs facturado vs cobrado, frente a digitadores + proveedores + legalizaciones + infraestructura → utilidad y margen.

## Fase 5 — Voz en la ruleta + Bingo (módulo del kiosco, igual que la ruleta)

- **Voz:** el navegador de la pantalla pública lee el ganador / la balota (`speechSynthesis`, sin costo de nube). Se enciende en Parámetros, en ruleta y en bingo.
- **Bingo de 75 balotas** (B-I-N-G-O, 5×5, centro libre). Figuras configurables: línea, cuatro esquinas, X, L, marco, cartón lleno (y figuras propias dibujando la cuadrícula).
- **Cartones (los tres, se habilitan en Configuración):**
  - **Virtuales:** la persona del evento lo ve en el celular (enlace/QR de su escarapela digital) y las balotas se marcan solas.
  - **Impresos por Orum:** PDF de varias páginas, cada cartón numerado, ligado a una persona (nombre/código) o suelto.
  - **Externos (comprados ya hechos):** el software solo saca las balotas; para un ganador fijo se digitan antes los números del cartón ganador.
- **Modos (los mismos de la ruleta):** gana una persona; varios en orden fijo; varios en orden aleatorio; todos por igual (aleatorio real); filtro y elijo yo; filtro y sorteo real. «Gana X» = X tiene el cartón que completa la figura.
- **Sorteo dirigido creíble:** el motor (`app/bingo_core.py`, puro y probado) simula el juego con todos los cartones en juego para saber en qué balota se completaría NATURALMENTE la figura y ubica al ganador dentro de esa ventana (nunca demasiado pronto); **ningún otro cartón completa la figura antes**. Queda en la auditoría interna (`bingo_games.is_random`), como la ruleta.
- **Ritmo:** automático (cada X–Y s) o **manual** (la balota espera hasta que el operador la suelte).
- **Pantalla pública** `/bingo/<código>` (`/b/` ya es la escarapela digital) como la de la ruleta: bombo animado, balota grande, tablero de las que salieron, voz opcional. **Verificación:** el operador digita el número del cartón y el sistema dice si completó la figura y en qué balota.
- Tablas: `bingo_configs`, `bingo_cards`, `bingo_games`, `bingo_claims`. Funciona en el servidor local (como la ruleta).

## Fase 6 — Asamblea (módulo del kiosco)

Para asambleas de copropiedad o de cualquier grupo que decide algo.
- **Votantes:** las personas del evento con su **peso** (coeficiente decimal) y su unidad (apto, local, empresa…). Carga por Excel o a mano.
- **Presencia:** quien está registrado en la puerta (registro de siempre) cuenta para el quórum.
- **Poderes:** quién representa a quién, con su soporte; el peso del representado se suma con la distinción visible («propio» vs «por poder»). **Tope de poderes por persona configurable.**
- **Peso extra** «porque sí» (decisión de la asamblea) distinto del que viene por poder.
- **Quórum en vivo** por peso y por número de personas, con la regla configurable.
- **Preguntas** con orden arrastrable; tipo (sí/no/abstención, una opción, varias opciones); mayoría por pregunta (simple, absoluta, calificada con % configurable); voto secreto o nominal; abrir / cerrar; **agregar preguntas u opciones en vivo** al instante.
- **Votar:** desde el celular con el QR de la escarapela o un enlace personal por correo; quien no tenga celular vota a través del operador (queda marcado así).
- **Área delimitada (opcional por asamblea):** se dibuja en un mapa. Encendida: si la persona está fuera del área o no da su ubicación, **el voto se anula** (sin revisión manual). Apagada: no se pide ubicación.
- **Resultados en vivo** (operador y pantalla pública), **acta en PDF** con el diseñador del CRM, registro de votos solo de escritura (quién, qué, cuándo, peso, vía).

## Fase 7 — Polla (servicio del menú, no solo fútbol)

- Una polla por empresa; opcionalmente ligada a un cliente o evento. Sirve para cualquier deporte o concurso (fútbol, baloncesto, realities, votaciones internas…).
- **Participantes (ambas opciones):** inscripción por enlace público (nombre, cédula, correo; entra con código por correo) o los asistentes de un evento.
- **Cobro (ambas opciones):** sin cobro, o inscripción por Wompi con la cuenta de cobro elegida.
- **Estructura:** fases (grupos, octavos…) y enfrentamientos genéricos (A vs B o una lista de opciones), con fecha y cierre X minutos antes.
- **Puntos configurables:** marcador exacto, ganador + diferencia, ganador/empate, preguntas especiales (campeón, goleador…) y **trivia** con su puntaje; **comodín** (doble puntaje en un partido elegido); bonus por fase.
- **Desempate** configurable (más exactos, más aciertos, quién pronosticó primero).
- **Tabla general y por subgrupo** (código privado por empresa o área). Los pronósticos de los demás se ven solo después del cierre.
- Los resultados los digita el administrador; la tabla se recalcula al guardar un resultado (no en cada vista).
- Solo nube (no en el servidor local).

## Fase 8 — Revisión de costos de Neon y Cloud (máxima prioridad al terminar)

Revisar toda la aplicación buscando lo que despierta Neon o gasta Cloud Run sin necesidad, sin dañar nada: Job horario de operaciones (qué pasos pueden ser diarios), sondeos que queden en pantallas viejas, precalentamiento, mínimo de instancias, tamaños de CPU/memoria, cachés, consultas pesadas, crecimiento de tablas (auditoría, colas), almacenamiento y su clase. Informe con lo que se cambió y cuánto se espera ahorrar.

## Coherencia visual del portal de inicio (pedido del 3-dic-2026)
Todo lo que quede «al nivel de inicio» (una opción nueva del menú lateral: Polla, Contabilidad, etc.) lleva su tarjeta en el portal `/inicio` con su escena animada 3D en `static/js/portal-escenas.js`
(mismo motor y estilo de las demás; fondo en z positivo) y su entrada en `app/portal.py` con las mismas condiciones del menú (`tests/test_portal_inicio.py` falla si el menú y el portal no coinciden).
Los módulos del kiosco (bingo, asamblea) siguen el estilo de sus vecinos del kiosco (ruleta).

## Cómo se arranca (cuando Juan David diga «empieza»)
1. Leer esta guía y la fase que toca. 2. Si es la fase 1, partir de la rama `borrador/fase1-notificaciones` (unirla a la rama de trabajo y terminarla).
3. Al cerrar cada fase: pruebas, CHANGELOG, commit + push, comando de staging y marcar aquí el estado. 4. No empezar la siguiente sin que Juan David revise la anterior en staging, salvo que él diga seguir de corrido.

## Decisiones tomadas con Juan David (3-dic-2026) que no hay que volver a preguntar
- Bingo: 75 balotas; los tres tipos de cartón (virtual, impreso por Orum en PDF numerado, externo ya hecho) se habilitan desde Configuración; todos los modos de la ruleta; ritmo automático o manual; voz opcional en Parámetros (también en la ruleta). Sin aviso de Coljuegos: es para gestión interna de empresas, sin dinero.
- Polla: ambas formas de participar y ambas de cobro; todo configurable, no solo fútbol.
- Digitador fijo: sin fecha de vencimiento.
- Notificaciones: campana arriba a la derecha + celular (Web Push) + correo para lo importante; envío al instante cuando pasa la acción, sin consultas periódicas; recordatorios por Cloud Tasks programadas (nada que despierte la base a cada rato).
- Contable: factura adjunta o hecha con el diseñador de PDF del CRM; descuento por llegar tarde decidido por evento; la jornada y la asistencia las marca el coordinador.
- Gastos: infraestructura repartida por consumo medido de cada evento (no en partes iguales); se incluyen las legalizaciones aprobadas.
- Asamblea: módulo del kiosco; voto por QR de la escarapela o enlace personal, y por el operador para quien no tenga celular; tope de poderes configurable; área delimitada opcional y, si está encendida, el voto fuera del área o sin ubicación SE ANULA sin revisión manual.
- Orden: el de este documento (no hay evento próximo que obligue a adelantar nada). Al final, la revisión de costos de Neon y Cloud como máxima prioridad.

## Cómo quedó frente al plan (3-dic-2026)
Lo que había quedado distinto se cerró el mismo 3-dic-2026 (CHANGELOG «Cierre del bloque de diciembre», migración `0181_consumo_y_bingo_sync`, `tests/test_cierre_plan_dic.py`):
- **Fase 3:** tipo de plantilla «Factura (documento de cobro)» en el diseñador de PDF del CRM; el documento que genera Contabilidad sale con ella. Las jornadas quedaron en su propia pestaña de «Usuarios del evento».
- **Fase 4:** medidor de consumo por evento (`event_usage_daily`, `app/usage_meter.py`) y reparto de los costos variables por ese consumo. Los gastos con proveedores van en `event_costs` (el nombre `event_expenses` ya era de las legalizaciones) y el tablero está en Contabilidad › Resultado. Los digitadores no se cuentan dos veces (jornadas + rubro de la legalización).
- **Fase 5:** la pantalla pública es `/bingo/<código>` (`/b/` ya era la escarapela digital). El cartón virtual tiene botón en la escarapela digital. Los juegos terminados en un servidor local suben a la nube. La voz de la ruleta se enciende en Ruleta › Diseño visual.
- **Fase 6:** el área se dibuja en el mapa (o centro + radio). El acta sale con la plantilla «Acta de asamblea» del diseñador del CRM. El voto tiene botón en la escarapela digital.
- **Fase 7:** el participante entra con un código que llega a su correo (y conserva su enlace personal). El pago por Wompi se confirma con el aviso automático (y «Ya pagué» como respaldo).
- **Decisiones tomadas al cerrar (para no volver a discutirlas):** la inscripción NUEVA a la polla entrega el enlace en pantalla sin pedir código (la persona acaba de escribir sus datos; el código es para volver a entrar); el código no se guarda en la base (firma de 10 minutos); del bingo local sube el resultado, no los cartones; con jornadas valoradas el rubro «Digitadores» de la legalización no se suma.
- **Pendiente que no es código:** medir la factura real de Neon y Google después de un mes (`docs/31_REVISION_COSTOS_DIC_2026.md`).
- **Nada de las fases 3 a 8 se ha visto en una pantalla ni en un celular real:** solo pasó las pruebas automáticas de GitHub. La primera prueba real es en staging.

## Estado

| Fase | Estado | Commit |
|---|---|---|
| 1 Asignación + notificaciones | construida, en pruebas de GitHub; falta staging | (ver CHANGELOG 2026-12-03) |
| 2 Digitador fijo | construida, en pruebas de GitHub; falta staging | (ver CHANGELOG 2026-12-03) |
| 3 Contable | construida, en pruebas de GitHub; falta staging | (ver CHANGELOG 2026-12-03) |
| 4 Gastos y tablero | construida, en pruebas de GitHub; falta staging. El tablero quedó en Contabilidad › Resultado; la infraestructura se reparte por consumo medido (0181) | (ver CHANGELOG 2026-12-03) |
| 5 Voz + Bingo | construida, en pruebas de GitHub; falta staging. La pantalla pública es `/bingo/<código>`; el orden de balotas se arma al empezar el juego | (ver CHANGELOG 2026-12-03) |
| 6 Asamblea | construida, en pruebas de GitHub; falta staging. El área se dibuja en el mapa y el acta usa el diseñador del CRM | (ver CHANGELOG 2026-12-03) |
| 7 Polla | construida, en pruebas de GitHub; falta staging. Entra con código por correo o con su enlace; el pago lo confirma el aviso de Wompi | (ver CHANGELOG 2026-12-03) |
| 8 Costos | hecha la revisión del código; informe en `docs/31_REVISION_COSTOS_DIC_2026.md`. Falta medir la factura después de un mes | (ver CHANGELOG 2026-12-03) |
