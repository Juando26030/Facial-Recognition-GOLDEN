"""Portal de inicio (1-dic-2026, pedido de Juan David): al entrar, en vez de caer directo en «Clientes», la persona ve una tarjeta animada por cada cosa que SU usuario puede hacer.

Es el menú lateral contado en grande: mismas opciones, mismo orden y las MISMAS condiciones por rol que `templates/_sidebar.html` (si allí no sale, aquí tampoco). El portal no da permisos: cada
pantalla sigue validando su acceso; esto solo decide qué tarjetas se pintan. `tests/test_portal_inicio.py` comprueba que portal y menú ofrezcan exactamente los mismos destinos.
Módulo puro (sin base de datos ni sesión) para poder probarlo sin servidor."""

# clave (también nombre de la escena animada), destino, título y explicación de una línea, en el orden del menú lateral
ITEMS = (
    ("clientes", "/clientes", "Clientes y cuentas", "Las empresas para las que haces eventos. Crea una nueva o abre la que necesites."),
    ("crm", "/crm", "CRM", "Tus oportunidades de venta, cotizaciones y tareas del día."),
    ("eventos", "/eventos", "Eventos", "Abre un evento para registrar personas, imprimir escarapelas y ver las cifras."),
    ("calendario", "/calendario", "Calendario", "Qué eventos hay cada día y los recordatorios del equipo."),
    ("inventario", "/inventario", "Inventario", "Los equipos y materiales de la bodega: qué hay, qué salió y qué volvió."),
    ("servidor_local", "/servidor-local", "Servidor local", "Baja un evento a este equipo para trabajar sin internet."),
    ("sincronizacion", "/sincronizacion", "Sincronización", "Envía a la nube lo que se hizo sin internet."),
    ("cuentas_cobro", "/cuentas-de-cobro", "Cuentas de cobro", "Revisa y aprueba las cuentas de cobro del personal."),
    ("configuracion", "/configuracion", "Configuración", "Apariencia, usuarios y permisos, y los ajustes generales."),
    ("sistema", "/sistema", "Estado del sistema", "Mira si todo está funcionando bien: servicios, respaldos y alertas."),
    ("gastos", "/gastos", "Gastos", "Los gastos de cada evento y sus legalizaciones."),
    ("pollas", "/pollas", "Pollas", "Pronósticos de cualquier deporte o concurso, con tabla de posiciones y premios."),
    ("contabilidad", "/contabilidad", "Contabilidad", "Facturas y cobros de cada evento, y los pagos a los digitadores."),
    ("plataforma", "/plataforma", "Empresas (SaaS)", "Las empresas que usan la plataforma, sus planes y límites."),
)
MOST_USED = "eventos"


def portal_items(role, *, event_only=False, external=False, local_server=False, crm_visible=False):
    """Las tarjetas que le tocan a esta sesión. `role` es el rol que se muestra en pantalla (el mismo `staff_role` que usa el menú lateral); `crm_visible` lo calcula quien llama."""
    admin = role in ("admin", "super_admin")
    show = {
        "clientes": not event_only,
        "crm": crm_visible and not event_only and not external,
        "eventos": True,
        "calendario": True,
        "inventario": not event_only and not local_server,
        "servidor_local": local_server and not event_only,
        "sincronizacion": local_server and not event_only,
        "cuentas_cobro": admin and not event_only and not external and not local_server,
        "configuracion": not event_only,
        "sistema": admin and not event_only and not external,
        "gastos": (admin or role == "contabilidad") and not event_only and not external and not local_server,
        "pollas": not event_only and not external and not local_server,
        "contabilidad": (admin or role == "contabilidad") and not event_only and not external and not local_server,
        "plataforma": role == "super_admin" and not event_only and not local_server,
    }
    return [{"key": k, "href": href, "title": title, "text": text, "most_used": k == MOST_USED} for k, href, title, text in ITEMS if show[k]]
