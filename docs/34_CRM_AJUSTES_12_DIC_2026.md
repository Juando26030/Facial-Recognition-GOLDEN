# CRM: ajustes del 12-dic-2026 (pedido de Juan David) y revisión de usabilidad

## Lo pedido
| Pedido | Dónde quedó |
|---|---|
| Búsqueda: «Top» → «Top Brand» primero; «ASOC Cundi» encuentra «Asociación Cundinamarquesa» | `app/textrank.py` (servidor) y `static/js/gw-textrank.js` (pantallas): cada fragmento debe estar en cualquier parte (como `%asoc%` y `%cundi%`); orden: igual → empieza por → palabra completa → palabras que empiezan en orden → empieza una palabra → en medio. Cuentas, búsqueda global, oportunidades, cotizaciones, leads, productos, eventos (`/api/events/search`, Clientes, Inicio). Registro: dentro de «lo escrito bien», primero la palabra completa (`search-core.js`). |
| Nueva tarea desde la cuenta y la oportunidad | Pestaña «Tareas» en la ficha de cuenta; «Nueva tarea» en la oportunidad (queda ligada). |
| Contacto opcional en la tarea | `contact_id` en el formulario (contactos de la cuenta). |
| Toda la información de la tarea | Detalle (`GET /api/crm/activities/{id}` con cuenta, contacto, oportunidad, responsable) al tocar el asunto. |
| Editar en «Mi día» | Botón «Editar»: tipo, asunto, fecha, recordatorio, prioridad, contacto, oportunidad, descripción. |
| Marcar hecha con observación | «Hecha + observación» (`done_note`, migración 0185); sección «Hechas» en Mi día y en la ficha. |
| Prioridad urgente / prioridad / normal | `priority` (0185): rojo, amarillo, verde; en cada día lo urgente arriba. |
| Todo el CRM para la comercial | `app.crm.CRM_FULL_ROLES`; `admin_staff` del CRM = comercial+; `can_admin` de las pantallas incluye comercial. |
| «Asignar inventario» aparte | Botón propio + columna «Tiene inventario» + filtro «Sin inventario (por asignar)»; al crear un producto se abre solo. |
| Varias cotizaciones por oportunidad con su estado | Se agrupan por número en la oportunidad, cada una con su estado y «Cambiar estado…»; el inventario del evento toma la **aprobada** más reciente (`crm_inventory.last_quote`). |

## Revisión de usabilidad (3 revisores, principio dummie) — aplicado
- Errores: tareas sin fecha desaparecían (ahora la fecha es obligatoria y las viejas salen en «Próximas»); editar ya no suelta el contacto u oportunidad archivados; la lista de tareas se recupera tras un error; «Nota» ya no se ofrece como tarea; meses de vencidas en hora UTC correcta; una tarea no sale dos veces (recordatorio y próxima); Tableros usa la misma regla de vencida que Mi día; vaciar la búsqueda global ya no muestra error.
- Flujo de venta: «Nueva oportunidad» y pestaña «Oportunidades» en la cuenta; «Convertir en cliente» pasa a «Más»; en la oportunidad, las cotizaciones arriba y «Nueva cotización» como botón principal; al aprobar una cotización se ofrece ganar la oportunidad; desde la cotización se vuelve a su oportunidad; el siguiente estado de la cotización es un botón visible («Ya la envié al cliente», «Aprobada por el cliente», «Rechazada»); el PDF y los cambios de estado guardan antes lo pendiente; mismos nombres y colores de estado en todas las pantallas («En negociación», rechazada en rojo).
- Celular: tareas en columna, botones de 44 px, categorías de Mi día en una fila deslizable, sin teclado automático en los formularios.
- Textos: «tarea» en vez de «actividad» donde se ve; «Anular tarea» (no «Cancelar», que ya es cerrar la ventana).

## Pendiente (propuesto, no hecho para no romper pruebas ni rutas)
- Reagrupar la barra del CRM (Embudos, Importar y Productos bajo «Configuración»; «Tableros» → «Reportes»; `/crm` → Mi día).
- Ayuda en contexto (`gw-help`) en Oportunidades, Cotización y Mi día.
- Tarea personal sin cuenta (hoy el servidor exige una liga).
