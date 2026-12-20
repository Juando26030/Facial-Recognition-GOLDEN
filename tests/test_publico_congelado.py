"""Fase 1.5 (decisión de Juan David, 5-nov-2026): lo que ven las personas (formulario público, consentimiento, escarapela digital, certificado, páginas legales, pantalla
del proyector) y la impresión NO se rediseñan ni se tocan por ahora — hay un formulario activo. Esta prueba guarda la huella (SHA-256) de esos archivos: si alguien los cambia,
falla. Para cambiarlos a propósito (con orden expresa de Juan David) se actualiza la huella en este archivo y se explica en el PR."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 12-nov-2026, orden expresa de Juan David: «(opcional)» de los formularios públicos sale en negrilla (form-render.js: font-weight 700, sin opacidad); hash renovado.
# 9-nov-2026 (cierre Fase 4): form_public.html, legal_base.html y form-render.js cambiaron A PROPÓSITO (compromiso digital: ficha, secciones, avisos); hashes renovados.
# 22-nov-2026 (revisión integral, SEO de la plataforma): legal_base.html cambió A PROPÓSITO solo en el <head> (descripción, canónico y título); hash renovado.
# 9-nov-2026 (revisión F5-9): digital_badge.html cambió A PROPÓSITO en la Fase 8 (QR dinámico, Wallet y enlace de contactos, orden de Juan David); y por ORDEN EXPRESA de
# Juan David todas las páginas llevan el ícono de Golden en la pestaña (solo se agregaron las líneas <link rel="icon">). Hashes renovados.
# 9-nov-2026, orden expresa de Juan David: estado de carga en botones («en ningún botón se pueda pensar que no funcionó»). form_public.html («Continuar» del código de
# acceso y de la identificación), aceptar.html («Continuar», aceptar/no aceptar, enviar selfie) y digital_badge.html (Google Wallet) solo ganaron aria-busy + una rueda en
# el botón pulsado; sin cambiar textos, validaciones ni flujo. El certificado y la ruleta ya mostraban «Buscando…»/«Girando…»: no se tocaron. Hashes renovados.
# 10-nov-2026 (Fase 10, bloque C), orden de Juan David: la ruleta (roulette_display.html y roulette-render.js) gana datos del ganador a elección, logos/banners arriba y giro libre (Iniciar/Detener); el QR de la escarapela (impresa y digital) y del pase de Wallet pasa a ser una vCard (guardar el contacto al escanear). Cambian badge-render.js
# (dibuja la vCard, nivel de corrección L), digital_badge.html (QR dinámico en vCard) y los <script> de vcard.js en badge_print/certificate_public. Tamaños y parámetros de impresión intactos. Hashes renovados.
# 10-nov-2026 (tras probar staging), orden de Juan David: roulette-render.js gana tamaño propio y alineación por logo/banner y escala del texto del nombre y de los demás datos del ganador (variables CSS --rr-top-h, --rr-name-scale, --rr-fields-scale). Hash renovado.
# 11-nov-2026, orden expresa de Juan David (ajustes de la ruleta): roulette_display.html gana los sorteos en fila (cada paso con su forma de girar y arranque automático
# opcional, una sola autorización) y gw-ruleta-display.css deja de anular el tamaño de «más datos» del ganador. Huella renovada.
# 21-nov-2026, HOTFIX con orden expresa de Juan David (formulario del evento 14 en curso: «Error de red al subir el archivo» en celulares): direct-upload.js copia el archivo a memoria
# al elegirlo y reintenta la subida con una URL nueva si la conexión se corta. Mismo flujo y mismos textos del formulario. Huella renovada.
# 18-nov-2026, cambios pedidos por Juan David (revisados el 21-nov al dejar las pruebas en verde): escarapela digital con la plantilla de la física en el QR y el código de
# la persona (digital_badge.html, badge-render.js); solo se imprime a quien ya está registrado salvo preimpresión y certificados, y sin hojas en blanco (badge_print.html,
# badge-render.js; parámetros de impresión intactos: los fija tests/test_impresion_parametros_fijos.py); Términos y Reembolsos aprobados por la auditora sin marcas de borrador
# y con quién cobra (legal_terminos.html, legal_reembolsos.html). Huellas renovadas.
# 25-nov-2026, orden expresa de Juan David: en el compromiso del digitador (solo `.fr-pledge`) las preguntas de contrato y asistencia van resaltadas (form-render.js:
# solo CSS del compromiso; los formularios públicos no cambian). Huella renovada.
# 24-nov-2026, HOTFIX con orden expresa de Juan David (eventos 14 y 15: varias personas inscritas desde el mismo celular se perdían): form_public.html renueva la clave
# de envío cada vez que una inscripción queda confirmada. Mismo flujo y mismos textos. Huella renovada.
# 3-dic-2026, pedidos de Juan David del bloque de diciembre (docs/30): roulette_display.html gana la voz opcional que lee al ganador (fase 5) y deja de consultar con la pestaña
# oculta o sin sorteos (fase 8, costo de Neon); digital_badge.html gana los botones «Mi cartón de bingo» y «Votar en la asamblea» y solo pide códigos QR con la página a la vista.
# Sin cambios en textos legales, en el QR de entrada ni en la impresión. Huellas renovadas.
# 15-dic-2026 (confirmado por Juan David el 15-dic-2026): badge-render.js gana los destinos del QR «Un enlace» y «Un archivo» (modos url/file; tamaño del QR y de la etiqueta intactos). Huella renovada por quien aplicó la revisión.
# 17-dic-2026, orden expresa de Juan David: roulette_display.html deja la ruleta fija con varios ganadores (el último grande y los anteriores en lista compacta con su propio
# desplazamiento), gana atajos de teclado (Espacio/Enter, F, «?»), puntero que se oculta y el informe de progreso al operador (POST /r/<token>/progress). Huella renovada.
# 18-dic-2026, pedido expreso de Juan David («eliminar que el id salga en vCard», «al poner vCard por URL sigue saliendo saturado el QR»): badge-render.js deja de poner la cédula en los
# QR de CONTACTO (vCard, MECARD, enlace): lleva el código opaco `qr_tag` de badge-print-data, y el modo enlace lleva SOLO la ruta corta /t/<id>.<firma> con nivel L. Tamaño del QR,
# de la etiqueta y parámetros de impresión intactos (tests/test_impresion_parametros_fijos.py). Huella renovada.
# 18-dic-2026, pedido expreso de Juan David (escarapelas con nombre o empresa largos): badge-render.js gana el interruptor de la plantilla `text_overflow` («Dar prioridad al
# texto»: el texto baja de línea a su tamaño, lo de abajo se corre y la escarapela se alarga; «Respetar el tamaño» = lo de siempre, y así quedan las plantillas guardadas). El largo
# físico sigue con su regla (más de 96 mm se reduce, label-compose.js) y los parámetros de impresión intactos (tests/test_impresion_parametros_fijos.py). Huella renovada.
FROZEN = {
    "templates/form_public.html": "1559922e5543d5b50c6a2484fe9f644b5783b6a92ebc8ffca3c7312598143517",
    "templates/aceptar.html": "a5331fff1d3c6a4056db7474136ec3133fdd0bf8620875664b489ca402af567d",
    "templates/aceptar_no_disponible.html": "a8de359cc787156269fb23be9d91729a0e1cf977168d1a4c7b5ee2131b2b01e4",
    "templates/digital_badge.html": "959311de7e8552f48166d87aad93918ae57d3914b92bfc5f6e480295b2bdf15d",
    "templates/certificate_public.html": "bfdbb50504e97fdfe29cfa80e1a1236314f7d24ed75debc063026f1b1f8b3b49",
    "templates/legal_base.html": "eca4219b9674cf30801589c1c370c211ba9eab3f452415dd825acc44b55b2f85",
    "templates/legal_privacidad.html": "04482353406d3bbe8df4d3929bb0e0c774d65656de3db0662608740a62b9f4a4",
    "templates/legal_privacidad_v11.html": "4367004251dd59ae1e27c9b27bcfbb7038e9f7ccce156a0ee490af5bc6e12076",
    "templates/legal_reembolsos.html": "215b6d5f98c0d835bd78a48238a3c7ccf5e5f2e44ea3f5162291e4e035f5b9aa",
    "templates/legal_terminos.html": "ff29dbd98775aaa06a957d3500431a33efcfd425d5c09eb097229e09b1deb9c2",
    "templates/roulette_display.html": "6f9ec6b96572214fbfcf91d3ef1f183b0b547caf7a581df3f81057528edd413c",
    "templates/badge_print.html": "d060d26f520e350a42bea112e18803c409e069d1af3f1422eb030c3e07cc6d9a",
    # 6-nov-2026, ORDEN EXPRESA de Juan David: sin asteriscos de cara al público; «(opcional)» en lo no obligatorio y aviso «Tienes que llenar este campo».
    "static/js/form-render.js": "38371803e18350b8f34843ef900dd4e6a139b9c006a620b2695236dbd00c83c7",
    "static/js/rich-text.js": "98faba6a4a983a5d0a9cd0946236e4816b40ed29b4bb23931b22874cf5d57405",
    "static/js/direct-upload.js": "a20c385146b9bc4acf209975e05c21ca2175e9a6952770461c48d910d9004e5a",
    "static/js/fonts-propias.js": "ba6dfca9f9f9dda41587f0fb04d292221b45ca0f9ba858faeb90cdec197a0498",
    "static/css/fonts-propias.css": "ac7d385e4523d16f1e096040af3ec024beb81e283f04805597cd945821ec93f0",
    "static/js/cookie-notice.js": "3ba161fa3e997046272fdba4dbcab23582579669995ebc3a64bdd281cab33990",
    "static/js/badge-render.js": "a2e058758dd80ea94757db192aa90ca7b8200c12417cd2c54e6c5be1200560a9",
    "static/js/roulette-render.js": "4987b437bc4bf570c9c9db64dfe61f572b0689645f00fde0425c08399737c143",
    "static/js/photo-capture.js": "d2d938ab04bba511f06b20981fb12e2a94321239e047a961d81eb41b88b55da4",
    "static/css/agrandir.css": "a3ca46e1a8b678f2f3a55b4663f529d6c975e81c9dc6bf5313b2c0c09ea4384d",
}


def _sha(rel: str) -> str:
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def test_public_and_print_files_are_unchanged():
    changed = [rel for rel, digest in FROZEN.items() if _sha(rel) != digest]
    assert not changed, f"Archivos congelados que cambiaron (la Fase 1.5 no los toca; ver docs/ux/FASE_1_5_PLAN.md §0): {changed}"


def test_public_pages_do_not_load_the_admin_design_system():
    # lo global (modo touch, componentes .gw-*, style.css) no debe alcanzar a las páginas públicas
    for rel in ("templates/form_public.html", "templates/aceptar.html", "templates/digital_badge.html", "templates/certificate_public.html", "templates/roulette_display.html"):
        html = (ROOT / rel).read_text(encoding="utf-8")
        assert not re.search(r"design-system\.css|css/style\.css|_gw_head|touch-detect|gw-ui\.js", html), rel
