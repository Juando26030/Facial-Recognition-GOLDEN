# Servidor local para eventos sin internet, con sincronización a la nube (diseño)

Necesidad (Juan David, 2026-10-05): hay eventos en lugares sin internet estable o sin señal (pueblos alejados). Antes se montaba el software en un equipo que hacía de servidor y se le conectaba un router;
los demás equipos se conectaban a él. Ahora: **sin instancia de software aparte por servidor** (nada de «otro sistema con sus eventos y usuarios»): el servidor local trabaja con el MISMO sistema y apenas
tenga internet sincroniza con la nube; si solo el servidor tiene conexión, hace una copia automática del evento a la versión de la nube. Restricciones: **cero presupuesto de hardware nuevo**, laptops
Windows de la empresa, 5-6 equipos (celulares, tabletas, laptops) por router; más carga = más routers o hasta 2 laptops servidoras.

## 1. Opciones evaluadas
| Opción | Cómo sería | A favor | En contra |
|---|---|---|---|
| **A. Contenedores (Docker Desktop) en la laptop** | `docker compose` con la MISMA imagen de la nube (`golden-app`) + PostgreSQL | Mismo código y mismas migraciones que la nube (sin una segunda versión que mantener); ya existen la imagen y `deploy/docker-compose.yml`; días para un piloto | Docker Desktop en Windows necesita virtualización activada y ~2-4 GB de RAM; arranque lento; hay que confirmar la licencia y que las laptops lo soporten |
| **B. Nativo en Windows** (Python + PostgreSQL + dlib instalados por un script) | Un instalador deja el servicio andando | Más liviano; sin virtualización | Hay que mantener un instalador y las versiones de dlib/PostgreSQL en Windows; más trabajo y más cosas que pueden fallar en campo |
| **C. Solo web instalable (PWA) sin servidor** | Cada equipo guarda todo en su navegador | Nada que instalar | NO sirve para varios equipos en la misma red (cada uno tendría datos distintos); es lo que ya hace el modo contingencia como respaldo de un equipo |
| D. SQLite en vez de PostgreSQL | App más liviana | — | El código usa funciones propias de PostgreSQL (`FOR UPDATE`, `xmin`, funciones PL/pgSQL, JSONB): sería otra versión de la aplicación. Descartada |

**Recomendación:** empezar con **A** como piloto (rápido y fiel a la nube), medir en una laptop real de las que usarán, y dejar **B** como plan alternativo si Docker no es confiable en esas laptops. El modo
contingencia actual (lista local en cada navegador) queda como último respaldo si el servidor falla.

## 2. HTTPS en la red local (el punto técnico más delicado)
La cámara (`getUserMedia`), el service worker del quiosco y la impresión USB (WebUSB, B1) **solo funcionan en un contexto seguro**: `https://` o `localhost`. Una dirección como `http://192.168.1.10` NO lo es.
Opciones para los celulares/tabletas:
1. **Autoridad certificadora local**: el servidor genera su propia CA y un certificado para su IP/nombre; cada equipo de Golden instala la CA UNA vez (Android: Ajustes → Seguridad → instalar certificado de
   CA; Chrome la acepta). Limpio y administrable; requiere un paso por equipo.
2. **Bandera de Chrome** «Insecure origins treated as secure» (`chrome://flags`) con la dirección del servidor: sin certificados, pero se configura a mano en cada dispositivo y es frágil.
3. Dominio propio apuntando a la IP privada con un certificado público: necesita DNS local en la red sin internet; descartado por complejidad.
Se prueba la opción 1 en el piloto y se deja la 2 como salida de emergencia.

## 3. Modelo de sincronización
- **Un solo escritor por evento («arrendamiento»).** Antes de salir, el servidor local «toma» el evento: la nube lo marca *en servidor local* (con el nodo y la hora) y deja de aceptar registros de ese evento
  (los usuarios de la nube lo ven en solo lectura con un aviso). Un administrador puede recuperarlo (se rompe el arrendamiento) mostrando la última sincronización. Esto evita el problema de fusionar datos
  cambiados en dos sitios.
- **Bajada (paquete del evento):** el evento y su configuración (parámetros, campos, plantilla de escarapela), las personas y asistentes del evento, y los usuarios con acceso a ese evento (con su clave ya
  protegida, para entrar sin internet). Los rostros: las codificaciones faciales viajan cifradas y el servidor necesita la `FACE_ENCRYPTION_KEY` para usarlas; se entrega al preparar el servidor, nunca se guarda
  en el repositorio, y la laptop va con el disco cifrado (BitLocker). La retención biométrica (7 días tras finalizar) aplica igual.
- **Subida (bandeja de salida):** todo lo que el servidor escribe de ese evento (ingresos, personas y asistentes nuevos o editados, movimientos de áreas, impresiones, fotos) se registra en una bandeja de salida
  y se envía en lotes cuando hay internet, con **identificador único por registro** (el mismo mecanismo idempotente del modo contingencia: reenviar nunca duplica) y confirmación antes de borrar de la bandeja.
  Las fotos suben aparte. La nube aplica los cambios y marca hasta dónde llegó.
- **Copia al vuelo:** si solo el servidor tiene internet, el mismo proceso sube en segundo plano cada pocos segundos; los demás equipos siguen hablando con el servidor por la red local.
- **Versión:** el servidor informa su versión (commit y esquema); la nube rechaza una subida incompatible y dice qué actualizar. Nunca se sincroniza entre versiones que no coinciden.
- **Seguridad:** el servidor se identifica con un token propio por nodo (se puede revocar), todo por HTTPS hacia la nube; el panel de estado muestra último paquete bajado, última subida y cuántos registros esperan.

## 4. Fallas y límites
- **Sin internet:** el servidor puede trabajar todo el evento (días); el límite real es el disco y la energía. La bandeja de salida crece solo con registros (pequeños) y fotos.
- **Se cae la laptop servidora:** se pierde lo que no se haya sincronizado. Mitigación: copia periódica de la base local a un disco USB o a una segunda laptop y sincronizar apenas haya cualquier internet (un celular
  compartiendo datos basta para subir lotes pequeños). Hasta que se pruebe, el modo contingencia (lista local en los navegadores) cubre un corte del servidor.
- **Más de 5-6 equipos:** otro router en el mismo servidor, o una segunda laptop servidora con SU propio evento o su propia mitad de equipos (no se reparten los mismos registros entre dos servidores en la primera versión).
- **Lo que NO hace en la primera versión:** formularios públicos con pago (siguen en la nube), ni dos servidores escribiendo el mismo evento.

## 5. Fases
- **E0 · Piloto (días):** laptop con la imagen actual en modo servidor, router y 3-4 equipos; elegir el HTTPS (sección 2); medir arranque, memoria y reconocimiento facial en una laptop real.
- **E1 · Paquete y bandeja de salida:** bajar un evento a la laptop y subir lo registrado, primero con un comando manual; arrendamiento en la nube; panel de estado.
- **E2 · Sincronización automática:** envío en segundo plano, reintentos, copia al vuelo, versión; pruebas de cortes de red y de energía.
- **E3 · Ensayo general:** un evento de ~8.000 personas simulado sin internet, caída de la laptop a mitad, recuperación y comparación con la nube (cero sobrantes, cero faltantes).

## 6. Preguntas abiertas
1. Modelo y memoria (RAM) de las laptops que harían de servidor, Windows 10/11 y si tienen la virtualización activada.
2. ¿Hace falta el reconocimiento facial sin internet, o basta cédula/QR/búsqueda en esos eventos? (dlib en una laptop es posible pero más lento que la nube).
3. Duración típica de un evento sin internet y cuántos registros nuevos (personas que no están en la lista) se esperan.
4. ¿Quién arma y verifica el servidor antes de salir? (define cuánta automatización necesita el paso de preparación).

## 7. Paquete de evento (exportar/importar) y el servidor local — diseño (28-oct-2026)
El servidor local **no se construye todavía**, pero el formato del paquete de `docs/18_EXPORTAR_EVENTOS.md` ya lo contempla:
1. **Ida (nube → local):** el servidor local importa el `.zip` del evento (mismo importador que la nube: `scripts/event_import.py`), sin biometría salvo orden expresa.
2. **Operación sin internet:** se registra, imprime y acredita en el local; cada registro conserva su `client_id` y su hora UTC.
3. **Vuelta (local → nube), «solo lo nuevo»:** `scripts/event_export.py --since <marca UTC>` genera un paquete con únicamente lo hecho allá (registros, movimientos de áreas, entregas, impresiones, cambios, consentimientos, aceptaciones y las personas/inscripciones nuevas). El importador de la nube los **fusiona** con el evento original (mapa por código del evento + identificador de importación; los `client_id` hacen la fusión idempotente, sin duplicar).
4. Las cuentas del personal no viajan: el local usa las suyas y los registros conservan el nombre de usuario como texto.

## 8. Instalación nativa en Windows y actualización (Fase 6, 9-nov-2026)
Decisión de Juan David: instalación directa en Windows, de doble clic, sin Docker ni comandos (Docker queda solo como plan B: `deploy/local/`). El detalle, los pasos para construir el instalador, la publicación del paquete de actualización y lo que NO se pudo probar están en [`FASE_6_SERVIDOR_LOCAL.md`](FASE_6_SERVIDOR_LOCAL.md) («Actualizar e instalar»). Scripts en `deploy/windows/`. HTTPS local (§2): `gen_cert.py` crea la autoridad «Golden Local CA» y el certificado del servidor con el nombre del equipo y sus IP; la autoridad se instala en Windows con el instalador y en los celulares a mano. **Cambio de IP (20-nov-2026):** la IP que muestra la pantalla es la del adaptador real que está usando (fija o automática, sin adaptadores virtuales; `app/localmode.py`, se relee cada 15 s), y el certificado se vuelve a firmar solo con la MISMA autoridad cuando el equipo cambia de IP (`Update-ServerCert` en `config.ps1`: al arrancar la app, cada minuto en el servicio actualizador, y en el instalador). Conserva las IP anteriores (hasta 10) y solo cubre IP privadas. Los scripts viajan con el INSTALADOR, no con el paquete de actualización: un servidor ya instalado recibe la IP correcta por actualización, pero la renovación automática del certificado solo después de reinstalar con el instalador nuevo. **Router del evento sin internet (20-nov-2026):** el servidor suele tener DOS redes (el cable al router del evento, que los demás equipos necesitan, y otra con internet: Wi-Fi o zona del celular). `Update-RouteMetrics` (`config.ps1`, cada minuto en el actualizador y en `prereq.ps1`) baja la prioridad (métrica 700) de la conexión que Windows ve «solo red local» cuando otra sí tiene internet, y la devuelve a automática si deja de haber dos; `prereq.ps1` apaga además `fMinimizeConnections`. La red local no cambia.


### Error 0xC0000005 al instalar: qué hace el instalador (4-dic-2026)
Síntoma real: en algunos equipos el paso «Base de datos PostgreSQL» fallaba con «el proceso hijo fue terminado por una excepción 0xC0000005» (postgres.exe se cae al arrancar; causa típica: el componente
Visual C++ 2015-2022 x64 del equipo viejo o dañado). Lo que hace ahora (`config.ps1`, lo usan `install.ps1` y `prereq.ps1`, que es también el acceso directo «verificar y reparar»):
- **Visual C++ siempre al día:** compara la versión del registro (`Major.Minor.Bld.Rbld`) con la del `tools\vc_redist.x64.exe` que trae el instalador. Más vieja o ausente → `/install /quiet /norestart`;
  igual o más nueva → no se toca, salvo que PostgreSQL se caiga → `/repair /quiet /norestart`. Códigos: 0 y 1638 bien; 3010/1641 reinicio pendiente; otro = error con mensaje claro.
- **Prueba previa:** antes de crear la base, `postgres.exe -V` e `initdb.exe -V`. Si salen con 0xC0000005, 0xC0000135 o 0xC000007B, o no dicen «PostgreSQL», repara Visual C++ y vuelve a probar (máximo 2 intentos).
  Si initdb mismo falla con «C0000005», repara una vez más y reintenta desde cero. Todo intento queda en `logs\instalador.log` (y la salida de initdb en `logs\initdb.log`).
- **Reinicio pendiente:** si Visual C++ pide reiniciar y PostgreSQL sigue sin arrancar, deja la entrada `GoldenLocalContinuar` en `HKLM\...\RunOnce`, sale con código 3010 y el asistente muestra
  «Reinicia el equipo; la instalación continúa sola al encender» (aviso, no error) y ofrece reiniciar. Al iniciar sesión un administrador, Windows corre una vez `install.ps1 -Continuar` en una ventana propia
  (pide permisos si no quedó elevado) y muestra el resultado al final. Se eligió RunOnce y no una tarea programada como SYSTEM: corre en el mismo contexto que el instalador normal (initdb suelta los permisos
  de administrador y deja la base a nombre de NetworkService) y las tareas programadas ya se quedaron en «Queued» en algunos equipos. El instalador es repetible: lo ya hecho no se pisa.
- **Si aun así falla:** `logs\resultado-instalacion.txt` empieza con una «Posible causa» en lenguaje sencillo (Visual C++ dañado / antivirus X bloqueando) y qué hacer, y agrega: Windows (nombre y compilación),
  Visual C++ del equipo y del instalador, nombres de antivirus (SecurityCenter2) y la última caída de postgres.exe/initdb.exe en el Visor de eventos (Id 1000, últimos 30 min: módulo con errores y código).
  Sin datos personales. El instalador nunca desactiva el antivirus ni toca Defender; a lo sumo sugiere pedir una exclusión de `C:\GoldenLocal` a quien lo administra.
- **Tildes:** el texto salía «excepci¾n» porque initdb escribía en la página ANSI y PowerShell lo leía con la de la consola, y con `Stop` la línea de error se volvía el «Motivo». Ahora initdb corre con
  `LC_MESSAGES=C` (sus mensajes salen en inglés, ASCII) y sin convertir stderr en excepción; nuestros mensajes siguen en español y el archivo de resultado va en ANSI, que es como lo lee el `.iss`.
- **No probado aquí (sin Windows):** pruebas de texto en `tests/test_instalador_vc_reparacion.py`. Falta probarlo en un equipo real (idealmente uno con el error).

## Llaves de producto (20-nov-2026)
Nadie instala ni vincula un servidor local sin una **llave de producto** (`GLD-XXXX-XXXX-XXXX`, alfabeto sin 0/O/1/I), de un solo uso y que vence a los 7 días si no se usa.
- **Crear / ver / deshabilitar:** Configuración › Servidor local › «Llaves de producto» (solo admin y super_admin; `app/routers/server_keys.py`, tabla `local_server_keys`, migración 0158). La lista muestra estado
  (sin usar / reclamada / activa / vencida / deshabilitada), el servidor asociado, cuándo lo vimos por última vez y si está **al día con producción** (compara el «commit|esquema» que reportó contra el de la nube).
- **Instalador liviano:** el `.exe` NO lleva el código de la app (sí Python, PostgreSQL y herramientas). El asistente pide la llave, genera la identificación de la instalación y `install.ps1` →
  `download-app.ps1` reclama la llave (`POST /api/node/key/claim`: queda atada a esa instalación) y baja el paquete con un permiso temporal de 2 h (`X-Install-Ticket` + `X-Install-Id`), verificando su SHA-256.
  Sin llave válida no hay app. La pantalla de la llave sale SIEMPRE (20-nov-2026): si el equipo ya tiene una llave vinculada se puede dejar vacía para conservarla; si falta la app pero `local.env` tiene `SERVER_KEY` e `INSTALLATION_ID`, install.ps1 la vuelve a bajar con esa llave. Con `/KEY=GLD-…` se instala en silencio. Al terminar, install.ps1 corre una **verificación final** (servicios, puerto, `/health` con la autoridad propia, certificado, cortafuegos, migraciones, piezas de Python) y deja `logs\resultado-instalacion.txt`; si algo falla el asistente lo muestra (paso y motivo) y no ofrece abrir la app.
- **Vincular:** `local_link` envía llave + identificación al `/api/node/enroll`; la llave se «quema» (guarda `node_id` y `activated_at`). Los servidores ya vinculados (sin llave) siguen funcionando con su token.
- **ID del servidor:** la llave es el ID; se ve como etiqueta morada clara junto a «Al día» y la IP (`/api/ops/server-id`, clic = copiar).
- **Deshabilitar:** la nube revoca el token del nodo. Sin internet el servidor sigue trabajando; cuando vuelve a conectarse recibe 403 «Servidor deshabilitado…» (`server_keys.DISABLED_DETAIL`), escribe
  `SERVER_DISABLED=1` en `config\local.env` y TODA la app queda cerrada (`app/server_lock.py` + middleware). No se reabre: hace falta una llave nueva (reinstalar con otra llave limpia el bloqueo y el vínculo viejo).
  Si el servidor tenía un evento arrendado, queda solo lectura en la nube: recuperarlo desde Sincronización.
- **«Solo eventos del cliente…» (0163, 22-nov-2026; opcional):** al crear la llave se puede elegir UN cliente. El servidor que se instale con ella hereda ese cliente
  (`local_server_keys.tenant_id` → `local_nodes.tenant_id` al vincular) y la nube solo le deja ver, tomar, bajar, sincronizar y devolver eventos de ese cliente: los demás no salen en su
  lista y cualquier llamada sobre ellos responde 404 (`node_api._event_for_node`, `nodes._leased_event`). Sin elegir («Todos los clientes»), como siempre. Las llaves y servidores
  anteriores quedan sin cliente (sin restricción); no se puede cambiar después: para otro cliente, otra llave. Recomendado para todo portátil que salga de la oficina.
- **Con qué cuenta sube el servidor (22-nov-2026):** con la que lo vinculó. Antes solo valía admin/super_admin y un servidor vinculado por un **coordinador o comercial** recibía 403 en
  cada subida (los datos se quedaban en el portátil). Ahora suben las mismas cuentas que pueden vincular (`node_auth.ENROLL_ROLES`); una que no es de administración solo sube a eventos
  que esa cuenta puede ver (`get_event_for_staff` / `_event_for_sync`). Si la cuenta se desactiva o se archiva, el servidor deja de subir (403): vincularlo de nuevo.
- **Plazo de gracia sin nube (22-nov-2026; CALCULADO, todavía NO aplicado):** `app/server_lock.py` lleva la cuenta de la última respuesta válida de la nube (`LOCAL_CLOUD_OK_AT` en
  `local.env`) y de los 401 seguidos (token revocado con «Revocar», que no es lo mismo que «Deshabilitar» la llave). `grace_state()` da `ok` / `warn` / `readonly`: solo lectura tras
  `LOCAL_GRACE_DAYS` días sin nube (14 por defecto; 0 = apagado) o 24 h después de 3 respuestas 401 seguidas; nunca el mismo día (sin internet la puerta sigue, con aviso). Volver a
  conectarse lo restablece solo. **Falta** que el middleware de `app/main.py` lo aplique (`server_lock.write_blocked`) y que las pantallas muestren el aviso: hasta entonces el servidor
  se comporta como antes. Límite conocido: un administrador de Windows puede cambiar el reloj o editar `local.env`; esto frena al equipo perdido, no a un atacante con el disco en la mano
  (para eso: BitLocker).
- **Eliminar deshabilitadas (0159):** las llaves ya deshabilitadas se pueden quitar de la lista (botón «Eliminar» por fila o «Eliminar las N deshabilitadas»). El apagado no depende de la llave: queda en `local_nodes.disabled_at`, así que el servidor sigue recibiendo el 403 de deshabilitado; la auditoría conserva `server_key_delete`.
- **Descarga del paquete:** con `UPDATE_PACKAGE_AUTH=1` el manifiesto no entrega la URL/huella y `/api/ops/update-package/*` exige `X-Node-Token` o el permiso del instalador. **Viene apagado**; se enciende cuando
  todos los servidores ya instalados corran una versión que envía su token (`fetch_manifest` y `run-update.ps1` ya lo envían).
- **Límites conocidos:** el instalador/PowerShell no se puede construir ni probar fuera de Windows; una vez instalada, el código está en el portátil; quien edite `local.env` a mano puede quitar el bloqueo local
  (la nube igual rechaza su token). Mientras `UPDATE_PACKAGE_AUTH` siga apagado, el paquete de la app (código, sin datos ni secretos) se puede descargar sin llave: la llave protege la VINCULACIÓN con la
  nube (token del servidor), no el código, que de todas formas es público en GitHub. Pruebas: `tests/test_server_keys*.py`.

## Seguridad del portátil: qué hay en el disco, pérdida o robo, y devolución del equipo (revisión 22-nov-2026)
Detalle y hallazgos en [`revision_2026-11-22/04_seguridad_servidor_local.md`](revision_2026-11-22/04_seguridad_servidor_local.md).
- **Qué queda en el disco de un servidor local:** la base PostgreSQL (`C:\GoldenLocal\data\pgdata`: personas de los eventos bajados con cédula, nombre, teléfono, correo y campos extra; TODAS las
  cuentas del personal con el hash de su contraseña, que la nube manda para poder entrar sin internet), los archivos de los eventos (`data\files`), hasta 14 copias diarias de la base (`backups\*.dump`,
  sin cifrar), los secretos y la vinculación (`config\local.env`: `SECRET_KEY`, `LOCAL_DB_PASSWORD`, `NODE_TOKEN`, `SERVER_KEY`) y la llave de la autoridad HTTPS (`certs\ca.key`). **No hay rostros**: el
  paquete que baja un servidor local nunca trae biometría y el servidor no tiene `FACE_ENCRYPTION_KEY`.
- **Los permisos de carpeta (solo SYSTEM y Administradores) protegen frente a otras cuentas de Windows, NO frente a quien se lleve el portátil** (se saca el disco o se arranca desde un USB y se lee
  todo). Por eso el portátil servidor DEBE llevar **BitLocker** encendido (Windows 10/11 Pro: Panel de control › Cifrado de unidad BitLocker; la clave de recuperación se guarda en la cuenta de la
  empresa, nunca en el portátil) y una cuenta de Windows con contraseña. Hay un script que lo hace sin costo: `scripts\proteger-disco.ps1 -RecoveryKeyFolder E:\` (PowerShell como administrador; E:\ = memoria USB o carpeta de red, NUNCA el mismo disco). Solo usa BitLocker si Windows ya lo trae
  (Pro/Enterprise/Education, o «Cifrado de dispositivo» en algunos Home) y el equipo tiene TPM; si no, lo dice y NO hace nada (nunca compra ni instala). Con `-StatusOnly` solo informa. La clave de recuperación se guarda en la carpeta indicada y se muestra
  una vez en pantalla; no queda en registros ni en el repositorio. Sin probar en Windows real. El instalador todavía no lo corre solo.
- **Protocolo de pérdida o robo (lo primero, antes de cualquier otra cosa):** en la nube, Configuración › Servidor local › Llaves de producto › **Deshabilitar** la llave de ese equipo. Con eso el
  token del servidor deja de servir en el momento (la nube responde 403 a todo) y el equipo se cierra en cuanto vuelva a tener internet. Mientras no se deshabilite, ese token puede: listar todos los
  eventos de la nube, tomar cualquier evento y bajar su base de personas, subir datos al evento que tenga, y bajar la lista de cuentas (con hashes). Sin internet el equipo robado sigue abriendo la
  app con cualquier cuenta cuya contraseña conozca el ladrón (por eso las contraseñas del personal deben ser fuertes y cambiarse en la nube tras un robo: al vincular otro servidor llegan las nuevas).
- **Baja automática al deshabilitar la llave (22-nov-2026, decisión de Juan David):** cuando el servidor se entera de que su llave fue deshabilitada (la nube respondió «servidor deshabilitado»; un 401 o la falta
  de internet NO la disparan), el servicio actualizador de Windows lanza UNA vez `scripts\autodestruir.ps1` en una tarea programada aparte (`GoldenLocalBaja`, como SYSTEM): borra datos, copias, secretos y certificados
  (`borrar-datos.ps1 -Yes`), corre el desinstalador y borra `C:\GoldenLocal`; deja una línea con la fecha en `C:\ProgramData\GoldenLocal-baja.log`. **Lo que no se haya subido se pierde**: por eso «Deshabilitar» pide
  escribir `DESHABILITAR`. Se apaga con `LOCAL_WIPE_ON_DISABLE=0` en `config\local.env`. Un equipo robado SIN internet no se entera: lo cubren el plazo de gracia (solo lectura tras `LOCAL_GRACE_DAYS`, 14 por
  defecto) y BitLocker. Sin probar en Windows real.
- **Devolver, prestar o dar de baja el portátil (`scripts\borrar-datos.ps1`, sin probar en Windows real):** 1) en Sincronización, «Pasar a internet» en cada evento (0 pendientes); 2) deshabilitar la
  llave en la nube si el equipo no seguirá siendo servidor; 3) PowerShell como administrador:
  `powershell -NoProfile -ExecutionPolicy Bypass -File C:\GoldenLocal\scripts\borrar-datos.ps1 -Overwrite` (pide escribir `BORRAR`; detiene los servicios; elimina base, archivos, copias,
  registros, secretos, vinculación y llaves de certificados; retira la autoridad «Golden Local CA» de Windows; con `-Overwrite` sobrescribe el espacio libre para que no se recupere nada);
  4) desinstalar «Golden Local» desde Programas y borrar `C:\GoldenLocal`. Si el equipo pasa a otra persona de Golden, basta con reinstalar con una llave nueva (los secretos se generan de nuevo).
- **Purga local de rostros al devolver (23-nov-2026, sin probar con base de datos):** al terminar «Pasar a internet» el servidor local borra foto, vector y marca de consentimiento de las personas del evento (`privacy.purge_returned_event`, llamada desde `node_sync.release_event`); si falla queda «Purga local pendiente» y se reintenta cada ciclo. Detalle y lo que falta: `docs/revision_2026-11-22b/09_purga_local_y_escarapela_dependientes.md`.
- **Lo que sigue sin borrarse solo:** el resto (personas, ingresos) de un evento devuelto a internet («Pasar a internet») queda en la base local como copia inerte, con sus personas, y en las copias diarias; la supresión de una persona hecha
  en la nube (Ley 1581) no llega a esa copia. Hasta que exista la purga automática (propuesta en el reporte), la regla es: terminado el evento y devuelto a internet, borrar los datos del portátil con
  el script de arriba (o reinstalar) antes de guardarlo.


## Red del servidor: se revisa y se arregla sola (1-dic-2026)
Caso real: el servidor «conectado» (cable al router del evento + Wi‑Fi con internet) no sincronizaba («Sin conexión con la nube») aunque las prioridades ya estaban bien (Wi‑Fi 35, cable 700).
`app/local_net.py` corre cada minuto `app/windows/net_doctor.ps1` (como SYSTEM) y cubre las tres causas:
1. **Ruta:** prueba CADA red contra la nube (`curl --interface <ip> https://<nube>/health`); las que no llegan quedan en métrica 750 y las que llegan en automática. La red de los quioscos no cambia.
2. **Mismo rango** (las dos redes en 192.168.1.x): no se puede arreglar desde el equipo; se avisa en Sincronización. **Regla para los routers de Golden: configurarlos en 192.168.50.1** (o cualquier rango distinto de 192.168.0.x/1.x, que es lo que usan casi todos los Wi‑Fi de los lugares).
3. **DNS:** si el DNS de la red no resuelve la nube y uno público sí, se agrega una regla NRPT solo para el dominio de la nube (comentario `Orum-DNS`, 1.1.1.1 y 8.8.8.8); se quita sola si el DNS público deja de responder.
Además avisa del **portal del lugar** (Wi‑Fi que pide aceptar condiciones en una página) y «Sin conexión con la nube» ahora dice el motivo (DNS, tiempo agotado, certificado, corte).
Llega a los servidores ya instalados con la actualización normal (va dentro de la app); `build_cross.py` además empaca los scripts de Windows en `app/winscripts` y la app los copia a la
carpeta de scripts (valen desde el próximo reinicio). `Update-RouteMetrics` del actualizador no hace nada mientras la app deja su latido (`data\update\net-doctor.json`). Apagar: `LOCAL_NET_FIX=0`.
