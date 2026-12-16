# Ajustes del 15-dic-2026

Cada sección la escribe quien hizo esa parte; agrega la tuya al final.

## D1. Zonas e Inventario no operan con personas «No registradas»

**Regla.** «Registrada» en un evento = tiene al menos un acceso real (`AccessLog` con `record_type != "Actualizado"`): la misma regla del Directorio, Estadísticas y `dependents.is_registered`. La persona `PRUEBA` queda exenta (existe para ensayar el flujo).

**Servidor** (`app/routers/areas_inventory.py`, `require_registered`): responde **409** «Esta persona no está registrada en el evento: regístrala primero (Registro).» ANTES de crear nada:
- Zonas: `_apply_movement`, solo la **entrada** (`in`). Cubre cédula, QR, código externo, búsqueda por nombre (todas terminan en `/movement`) y rostro (`/movement-face`). La **salida** se deja registrar a propósito: alguien pudo quedar adentro antes de que le deshicieran el registro, y hay que poder sacarlo.
- Inventario elegido: `POST /inventory/deliver` (antes de tocar existencias). Inventario «la base lo define»: `inv_assign.deliver` ya devolvía 409 (sin cambios).
- No existe modo `force` en estos flujos (confirmar solo aplica al «Acreditar» de «Falta confirmar», que viene después del bloqueo).

**Pantallas.** `GWPersonCard.canOperate(u)` (`static/js/person-card.js`) = `status !== 'No registrado'` o cédula `PRUEBA`.
- `areas.js`: aviso rojo «No registrada en el evento» sin botón; con y sin red (`registerOffline` mira la copia local) y ante el 409 del servidor (cédula, QR y cámara facial).
- `inventario.js`: la tarjeta no trae «Entregar»; `deliver()` lo comprueba otra vez (cubre «escanear = entregar» y la copia sin red) y el 409 sale en rojo.

**Límites.** Sin red, la decisión usa la copia local del estado: si la persona se registró en otro puesto después de la última sincronización, el dispositivo la bloquea hasta refrescar (es lo seguro). Un movimiento de zona encolado sin red que el servidor rechace al volver la conexión queda como error en la bandeja. Las rutas de nodo local (`app/node_extra.py`, repetición de historial de un servidor local) no aplican esta regla: solo repiten lo que el servidor local ya decidió.

## D2. Cada evento con su propia base

**Modelo (sin cambios):** `User` = una fila por (cédula, cliente); `EventAttendee` enlaza persona y evento. No se rehízo la llave primaria.

**Qué cambia (`app/event_person.py`, `PUT /users/{id}/cedula`):**
- «Ya existe» solo se evalúa dentro del evento y de su superevento (`events.super_event_id`: ahí SÍ se comparte la base). Una cédula que existe solo en otro evento del cliente ya no da 409; da 409 («Ya hay otra persona con esa cédula en este evento») solo si ya está en este evento/superevento. También se rechaza una cédula suprimida (Ley 1581).
- Si la cédula vieja **solo vivía aquí**: igual que antes (se muda toda, se borra la fila vieja, el rostro y la constancia se trasladan). Si la nueva ya existe en el cliente, se reutiliza esa fila sin tocar sus datos y se borra el rostro huérfano de la vieja.
- Si la cédula vieja **sigue en otros eventos**: NO se renombra para todos. Se crea (o reutiliza) el `User` nuevo y se mueven solo las filas de ESTE evento y su superevento, de todas las tablas del modelo que tengan `user_id` + `event_id` (asistencia, accesos, impresiones, zonas, entregas, cambios, solicitudes, colas, bingo, asamblea…; se descubren del modelo, una tabla nueva se suma sola). La fila vieja queda intacta.
- Biometría: el `User` nuevo creado desde una cédula que sigue en otros eventos **nace sin rostro, sin vector y sin constancia** (copia solo datos de texto y fecha de nacimiento, para no saltarse la regla de menores). `audit_consent_logs` es solo-INSERT y nunca se reescribe: la aceptación pertenece a la cédula original. El reconocimiento ya exigía aceptación vigente POR EVENTO (`consent.accepted_user_ids`), así que reutilizar una persona en un evento nuevo no la reconoce por rostro hasta que acepte ahí. La retención de 7 días y `privacy.is_suppressed` no cambian.
- Alta manual (`POST /register`): ya inscribía a la cédula existente en el cliente sin bloquear ni pisar sus datos; ahora la respuesta trae `kept_existing_fields` (solo NOMBRES de campos que lo tecleado difiere de lo guardado) para que se corrijan con «Editar».
- El dedupe de la tarjeta/«posible duplicado» (`similar_people`), la vista previa y la carga «solo agregar» ya eran por evento.

**Límite importante (decisión consciente).** Los datos de texto (nombre, cargo, entidad, correo…) viven en la fila `User`, compartida por todos los eventos de esa cédula. No se agregó una tabla de «datos por evento»: leerla exigiría tocar el Directorio, escarapelas, reportes, estadísticas y formularios. Por eso:
- el alta manual y «solo agregar» no pisan los datos guardados de una persona que viene de otro evento (se ven los del otro evento);
- editar a una persona (`PATCH /users/{id}`) y la carga normal (`mode=normal`, que pisa a quien ya existe) siguen escribiendo en la fila compartida y, por tanto, se ven en los otros eventos de esa cédula.
Si hace falta aislamiento completo de datos, el siguiente paso es una tabla aditiva `event_attendee_data` (JSON por inscripción) con una única función de lectura que mezcle sobre `User`.

**Riesgos de datos.** `move_person_rows` hace `UPDATE` masivo por tabla del modelo; revisar en staging con una persona con zonas, entregas e impresiones en dos eventos. No hay migración. `_repoint_person_rows` (otro cambio del mismo día) se BORRÓ por ser código muerto: `move_person_rows` lo cubre; la prueba `test_pure_cedula_change_covers_every_table_with_fk_to_users` (metadatos) exige que toda tabla con FK a `users` tenga `event_id`.

**Revisión (mismo día).** Cambiar la cédula de una persona que NO está en la base de este evento (ni en su superevento) responde 404 «Persona no encontrada en este evento». `NEVER_REWRITE = {audit_consent_logs, web_acceptances}`: en un cambio de cédula «solo en este evento» la firma/aceptación NO se traslada (pertenece a la cédula original) y la persona nueva debe aceptar de nuevo.

## A. Caracteres y categorías (migración `0186_chars_multicat`)

- **«Caracteres» por campo** (Parámetros › Campos, columna nueva; `app/chars_filter.py`, espejo en `static/js/chars-filter.js`). «Permitir todo» (lo normal) no cambia nada; «Bloquear tildes y símbolos raros» solo deja letras sin tilde (la ñ SIEMPRE se puede), cifras, espacio y `. , - _ '` (más `@ +` en el correo y `+ ( )` en el teléfono). Al escribir a mano el servidor rechaza con el motivo (400); en la carga masiva NO rechaza: limpia (á→a). Revisión: solo se rechaza un carácter malo que la persona NO tenía ya guardado (comparación sin distinguir mayúsculas), así activar la regla no impide editar a quien ya tiene «JOSÉ»; también se revisa en `_outbox_edit_person` (ediciones hechas sin red). La pista del campo (`role="status"`, vacía de antemano y descrita con `aria-describedby`) se queda hasta la siguiente escritura buena o al salir del campo.
- **Categorías.** «Sin categoría» NO es una categoría (no se ofrece ni se guarda; una persona sin categoría tiene la lista vacía). Con «Una persona puede tener más de una categoría» apagado (lo normal) la persona tiene UNA. Si la fila «Categoría» está marcada Obligatoria y el evento tiene categorías, hay que elegir una real: en el alta, siempre; en la edición, solo si esa edición toca la categoría o la persona aún no está registrada (no se bloquea editar el teléfono de alguien ya registrado sin categoría). La persona `PRUEBA` queda exenta. Un «Sin categoría» ya guardado de antes no se imprime en la escarapela ni cuenta como plantilla por categoría (`category_rules.keep`).
- **Tipo de asistente.** Ya no nace con los eventos nuevos (`init_new_event_fields` lo deja «borrado» con la marca `carga_base`: una carga cuya base trae la columna lo reactiva). Se quitó de la plantilla `plantilla_carga_base_asistentes.xlsx` y la columna fija de la tabla de Registro se oculta si el campo está borrado. Un campo borrado tampoco se ofrece para el inventario por base ni como código enlazado (`person_code.deleted_field_keys`).

## B. QR y código (migración `0187_code_source_field`)

- **Destino del QR de la escarapela:** «Un enlace» (solo http/https, normalizado) o «Un archivo» (`app/qr_file_core.py`). El archivo se sube a `upload-qr-file` (coordinador en adelante; ahora exige `event_lease.assert_writable_by` y `event_archive.require_data_open`), queda en el almacenamiento bajo un token al azar y se sirve público en `/archivo/<token>/<nombre>`. Al guardar la plantilla, `sanitize_qr_elements` REHACE el nombre (`clean_filename`) y la URL (`base + /archivo/<token>/<nombre limpio>`): nadie cuela otro nombre ni otra ruta por esa vía.
- **Código enlazado a un campo** (Parámetros › Campos › Código de la persona): el código de cada persona sale de Cargo, Entidad, Tipo de asistente o un campo opcional. El campo enlazado debe tener valores ÚNICOS por persona. Revisión: si el valor no sirve (repetido, vacío, igual a una cédula, relleno tipo «N/A»), la persona NO se pierde: se carga/registra SIN código y se avisa («⚠️ Fila N: el campo enlazado como código no sirve (motivo) — se cargó sin código»; en el alta manual, `warning` en la respuesta). Con el código obligatorio sí se omite/400. La carga «solo agregar» usa el mismo ciclo de filas, así que recibe lo mismo. Al editar, el valor anterior del campo se lee ANTES de tocar nada y ya no se inscribe a la persona solo para sincronizar el código.

## C. Permisos, barra de estado, tabla y evento 36

- **Coordinador:** configura todo SU evento (ver tabla). Reimpresión: `PUT /events/{id}/reprint-mode` la cambia el coordinador ASIGNADO a ese evento o un admin (`reprint.can_decide`); un coordinador de otro evento recibe 403.
- **Barra de estado** (franja de arriba de toda pantalla del evento, `static/js/event-status-bar.js`): botón con la PALABRA del estado, con buen contraste y que cabe a 320 px. Reabrir un evento «Finalizado» pide escribir REABRIR (`GWConfirm.reopenEvent`) y devolver «En proceso» a «Creado» usa la ventana de `revert-event.js` (solo admin); la ventana de estado no se cierra con Escape si hay otra encima.
- **Tabla «Campos de la persona»** (12 columnas): encabezados y las dos primeras columnas pegados solo en pantallas anchas; en celular cada campo es una tarjeta con la ayuda «Qué significa cada columna».
- **Evento 36 (error 500 al cambiar la cédula).** Causa: `area_movements` e `inventory_deliveries` tienen llave foránea compuesta `(user_id, tenant_id) -> users`; el endpoint reapuntaba solo asistencia/accesos/impresiones y al borrar el `User` viejo la base respondía `ForeignKeyViolation`. Hoy `event_person.move_person_rows` reapunta TODA tabla del modelo con `user_id` + `event_id`, y una prueba de metadatos impide que vuelva a pasar.

### Qué se abrió al coordinador y qué sigue restringido

| Se abrió al coordinador (sobre SUS eventos) | Quién lo tenía antes |
|---|---|
| Parámetros del evento, estado del evento desde el kiosco, reimpresión (modo), plantilla de escarapela y QR a archivo, formulario de persona, unificar/alinear/borrar envíos de formularios, informes de tiempos, resúmenes de zonas e inventario, cambio de cédula | admin |

| Sigue restringido | Rol | Por qué |
|---|---|---|
| Archivar / restaurar el evento | admin | quita el evento de las listas y cierra su base; deshacerlo toca a todo el equipo |
| Devolver «En proceso» a «Creado» con datos | admin | el quiosco deja de registrar y reconocer; queda auditado quién y por qué |
| Borrados definitivos (evento, zona, ítem, formulario, plantilla de formulario, documento, gasto, histórico de accesos) | super_admin | irreversibles |
| Reembolsos de pagos de formularios | admin | sale dinero |
| Exportar / importar formularios entre entornos | admin | mueve configuración (con cuentas de cobro) entre producción y staging |
| Borrar rostros (evento o persona) | admin | irreversible y legal (Ley 1581): lo decide quien responde por los datos |
| Puesto de impresión compartida (qué equipo imprime por quién) | admin | decide a qué equipo físico llegan las escarapelas; ver nota en pendientes |
| Entrega al cliente / facturación, asignar personal existente, nombre público del enlace | comercial | es proceso comercial y evita suplantaciones |
| Declaración legal de precálculo, reabrir base archivada, respaldos del servidor local | super_admin | legal / infraestructura |

## E. Opción B: cada evento con su base de personas (migraciones `0188_person_space` y `0189_ix_event_moves`, 15/16-dic-2026)

Reemplaza a D2: `users` tiene llave (cliente, espacio, cédula); espacio = `e<evento>` (suelto) o `s<super evento>` (compartido solo si el evento está en un
super evento). Regla y código: `app/person_space.py`, `app/person_space_core.py`. Revisión de dos revisores aplicada el 16-dic (decisiones):

- **Foto vieja sin espacio (antes de 0188).** Una fila la usa de respaldo solo si tiene rostro propio (vector o constancia; la hora de captura sola no cuenta) o
  es la única fila de la cédula (`enroll.legacy_allowed`). Se borra cuando ninguna OTRA fila de la cédula tiene rostro propio (`enroll.legacy_deletable` /
  `legacy_holders`): una copia sin rostro no la retiene. El reparto (`app/photo_split.py`) corre SOLO cada día, como primer paso de la purga del Job de ops, y a
  mano con `python -m app.ops_runner split-photos`. Desviación consciente del pedido «hogar solo con vector o constancia»: si la cédula tiene UNA sola fila
  también recibe la foto (es la persona de siempre; su foto cargada puede estar esperando la aceptación); si no, `maybe_enqueue` quedaría sin foto.
- **Fila hogar en la migración (I2).** Conserva vector y constancia solo con aceptación vigente en su espacio **o** si el rostro es pre-cálculo de carga masiva
  (`biometric_consent_source = 'carga_masiva'`): ese vector existe por la declaración del organizador en un evento con pre-cálculo autorizado
  (`events.precalculo_autorizado`, regla A) y `faces._build(ungated=True)` lo usa solo con un clic válido del quiosco; borrarlo rompería ese camino legítimo.
  Con `is_biometric_enabled = false` (menor) se borra siempre. La hora de captura (`face_captured_at`) se CONSERVA: es el reloj de retención de cualquier foto
  que quede (7 días / tope de 180); sin ella la purga nunca la vería.
- **Menores (I1).** Una fecha de menor en cualquier espacio bloquea la biometría en todos (`consent.biometric_blocked`); al detectarlo (Editar, aceptación con
  fecha válida, carga masiva) `privacy.erase_minor` borra lo biométrico de TODAS las filas de la cédula (sin registrar revocación) y apaga la biometría. Al
  fusionar un evento en un super evento, la fila destino que quede menor o con biometría apagada pierde rostro y fotos.
- **Mover un evento (IB/IC).** Bloqueo de la fila del evento (`FOR UPDATE`) y nueva comparación del super evento; no se mueve con una carga de base en cola o
  corriendo en un evento del espacio de origen o de destino. Las fotos que sobran se borran DESPUÉS del commit (`person_space.after_commit_photo_deletes`; si la
  transacción, o el SAVEPOINT donde se agendaron, se deshace, no se borra nada). Igual al quitar a una persona del evento y al cambiar la cédula (las fotos se
  COPIAN a la cédula nueva y las viejas se borran tras el commit). Si el proceso muere entre el commit y el borrado, el paso diario de reparto barre las
  huérfanas: imágenes de `known_people/<espacio>/` sin fila (cliente, espacio, cédula), de más de `PHOTO_SWEEP_MIN_AGE_MINUTES` (120) y nunca en un espacio con
  una carga de base en curso (una carga sube las fotos antes de confirmar las filas).
- **Despliegue:** ver `deploy/gcp/README.md` § 8.
