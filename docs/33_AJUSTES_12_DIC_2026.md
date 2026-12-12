# Ajustes del 12-dic-2026 (12 puntos de Juan David)

Decisiones tomadas con Juan David: coordinador = «todo lo del evento» (sin clientes, CRM, contabilidad ni plataforma); pre-impresión = interruptor por evento; restricciones = por categoría de la persona; entrega = todo junto y un solo staging.

| # | Pedido | Dónde quedó |
|---|--------|-------------|
| 1 | Atajos de teclado en escarapela y PDF | `templates/badge_editor.html` (bloque `kb*`), `static/js/crm_plantilla_hoja.js` |
| 2 | Variables del QR como casillas | `#p_qr_vars` (fieldset) + `static/css/gw-disenador.css` |
| 3 | Errores con motivo | `static/js/toast.js` (`gwApiError`), `event-actions.js`, `gw-clientes.js`, `app/inventory.py` (`blocking_message`) |
| 4 | Campo «Solo texto» | `text_only` en `models.FIELD_TYPES`, `api._invalid_email_fields`, `personform`, `selfreg`, `registered_list`, `field-render.js` |
| 5 | Formulario de persona del coordinador | `routers/person_form.py` (PUT), `main.py` (`person_form_can_design`) |
| 6 | Mayúsculas por defecto | `personform.init_new_event`, llamado en `events.create_event` (solo eventos nuevos) |
| 7 | Filtro por variable en Registro | `static/js/directory.js` (`fieldSelect`, `passField`) |
| 8 | Pre-impresión que registra | `events.preprint_register` (0182), `routers/preprint.py`, `preprint.js` |
| 9 | Restricción por categoría | `app/cat_restrict.py`, columnas `allowed_categories` (0183), `routers/areas_inventory.py`, Parámetros |
| 10 | Reporte con fórmulas | `report_charts.count_formulas`, `report_book.decorate(sheet_cols, header_row)` |
| 11 | «Si me equivoqué» siempre | `templates/kiosk_roster.html`, `routers/api.py` (`roster_uploaded` vuelve a falso) |
| 12 | Coordinador | `routers/forms.py`, `routers/analytics.py`, plantillas de estadísticas/zonas/inventario |

## Límites conocidos
- La restricción por categoría la hace cumplir el servidor; el modo SIN conexión (contingencia) de Zonas todavía no la aplica (`offline-data.js`): pendiente si se quiere.
- «Entrega por la base» (`inv_assign`) no pasa por la restricción: lo que se entrega allí lo decide la base.
- En el Excel solo los gráficos de variables son fórmulas; los de horas/días, rangos numéricos y cambios son datos fijos. Un Excel abierto en un visor sin cálculo (vista previa del correo) muestra los gráficos vacíos hasta abrirlo en Excel.
- Mayúsculas por defecto: eventos existentes no cambian.
