# Nombres y parámetros de Golden en Google Cloud. Lo cargan bootstrap.sh y deploy.sh (`source deploy/gcp/config.sh <entorno>`).
# Nada secreto aquí: los valores secretos viven en Secret Manager y solo se referencian por nombre.
#
#   GOLDEN_ENV     staging | production          (primer argumento)
#   REGION         SIN valor fijo en el código: variable REGION, o la propiedad de gcloud `run/region` (`gcloud config set run/region <región>`), o error.
#                  Decisión de Golden (2026-09-29): us-east4 (Virginia del Norte), junto a Neon (AWS us-east-1); us-east1 y us-east4 son ambas Nivel 1.
#                  TODO lo regional (servicios, Jobs, Artifact Registry, Cloud Tasks, Scheduler, bucket) vive en la MISMA región para no pagar tráfico entre
#                  regiones. Mover de región = docs/15 «Mover a otra región» y deploy/gcp/move_region.sh. OLD_REGION solo lo usa ese script.
#   PROJECT_ID     se lee de `gcloud config` (el proyecto se renombró a «GoldenWeb» pero su ID no cambió: nunca se escribe a mano).

GOLDEN_ENV="${1:-${GOLDEN_ENV:-}}"
case "$GOLDEN_ENV" in
  staging) SUFFIX="-staging" ;;
  production) SUFFIX="" ;;
  *) echo "Uso: $0 staging|production" >&2; exit 2 ;;
esac

REGION="${REGION:-$(gcloud config get-value run/region 2>/dev/null)}"
if [ -z "$REGION" ]; then echo "Falta la región: REGION=<región> o gcloud config set run/region <región> (la decidida es us-east4; ver docs/15)." >&2; exit 2; fi
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
if [ -z "$PROJECT_ID" ]; then echo "No hay proyecto en gcloud config: gcloud config set project <ID>" >&2; exit 2; fi
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
GITHUB_REPO="${GITHUB_REPO:-Juando26030/Facial-Recognition-GOLDEN}"
# Rama desde la que GitHub Actions puede desplegar cada entorno (Workload Identity: cualquier otra rama no obtiene credenciales).
if [ "$GOLDEN_ENV" = production ]; then DEPLOY_REF="refs/heads/main"; else DEPLOY_REF="${STAGING_BRANCH_REF:-refs/heads/migra/fase1-2}"; fi
# Modo contingencia del quiosco (copia local de la lista + service worker): ENCENDIDO en staging y en producción (orden explícita de Juan David, 28-oct-2026; antes producción iba en 0: docs/15 D2.5d). Apagarlo = volver producción a =0 y redesplegar.
if [ "$GOLDEN_ENV" = production ]; then CONTINGENCY_ENABLED=1; else CONTINGENCY_ENABLED="${CONTINGENCY_ENABLED:-1}"; fi
# CRM (docs/crm/README.md): staging lo ENCIENDE por defecto; producción queda APAGADO hasta que Juan David lo autorice (en ese momento: CRM_ENABLED=1 en el comando del despliegue).
# `gcloud run deploy --env-vars-file` REEMPLAZA todas las variables del servicio: un CRM_ENABLED puesto a mano se pierde en el siguiente despliegue; por eso el valor vive aquí y deploy.sh lo escribe
# (solo en el servicio `web`). Sirve igual para deploy/gcp/manual_deploy.sh y para GitHub Actions, porque ambos pasan por deploy.sh.
# 16-nov-2026: Juan David AUTORIZÓ encender el CRM en producción (aviso a la auditora aprobado). OJO: el contador `account` debe estar fijado ANTES (scripts/crm_set_counter.py), si no /sistema sale en rojo y crear clientes responde 409.
if [ "$GOLDEN_ENV" = production ]; then CRM_ENABLED="${CRM_ENABLED:-1}"; else CRM_ENABLED="${CRM_ENABLED:-1}"; fi
# Almacén (Pieza 1, docs/ALMACEN.md): staging y producción ENCENDIDOS (producción autorizado por Juan David el 18-nov-2026). Vive aquí por la misma razón que CRM_ENABLED (`--env-vars-file` reemplaza las variables).
if [ "$GOLDEN_ENV" = production ]; then ALMACEN_ENABLED="${ALMACEN_ENABLED:-1}"; else ALMACEN_ENABLED="${ALMACEN_ENABLED:-1}"; fi
# Responsable de lo importado (usuario de la plataforma, p. ej. la comercial): CRM_IMPORT_OWNER_USERNAME=<usuario> en el comando del despliegue; vacío = quien lance la carga. Solo se escribe en `web` si trae valor.
CRM_IMPORT_OWNER_USERNAME="${CRM_IMPORT_OWNER_USERNAME:-}"
# Carga real del importador de SuiteCRM (docs/crm/IMPORTADOR.md): solo staging (1); producción 0 salvo autorización expresa de Juan David (CRM_IMPORT_APPLY=1 en el comando del despliegue).
if [ "$GOLDEN_ENV" = production ]; then CRM_IMPORT_APPLY="${CRM_IMPORT_APPLY:-0}"; else CRM_IMPORT_APPLY="${CRM_IMPORT_APPLY:-1}"; fi
# Firebase Hosting solo da permisos a nivel de PROYECTO (no por sitio). Por eso la cuenta de despliegue de staging NO los recibe salvo
# que staging viva en su propio proyecto de Google Cloud (recomendado, docs/15): FIREBASE_DEPLOY=1 para dárselos igual.
if [ "$GOLDEN_ENV" = production ]; then FIREBASE_DEPLOY="${FIREBASE_DEPLOY:-1}"; else FIREBASE_DEPLOY="${FIREBASE_DEPLOY:-0}"; fi

# Imagen: un repositorio de Artifact Registry POR ENTORNO (staging no puede sobrescribir una imagen que producción vaya a desplegar)
AR_REPO="golden${SUFFIX}"
IMAGE_BASE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/app"

# Cuentas de servicio (una por papel y por entorno: staging nunca puede leer secretos ni archivos de producción)
SA_APP="golden-app${SUFFIX}"          # servicios web/publico/biometria y Job de carga masiva
SA_OPS="golden-ops${SUFFIX}"          # Jobs de operaciones y de migraciones (dueño de la base)
SA_INVOKER="golden-invoker${SUFFIX}"  # identidad de Cloud Tasks y Cloud Scheduler al llamar
SA_DEPLOYER="golden-deployer${SUFFIX}" # GitHub Actions (Workload Identity Federation, sin llaves)
sa_email() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }
# E8 (0C): cuenta de servicio POR SERVICIO. Hoy los 3 servicios corren con SA_APP y comparten TODOS sus secretos; con SPLIT_SERVICE_ACCOUNTS=1 cada uno usa la suya y solo lee lo que necesita
# (qué secretos, abajo). Por defecto 0: nada cambia para quien no lo enciende. Es una decisión en DOS pasos y de Juan David (docs/20_CUENTAS_POR_SERVICIO.md): 1) `SPLIT_SERVICE_ACCOUNTS=1 bash deploy/gcp/bootstrap.sh <entorno>`
# crea las cuentas y sus permisos (los servicios siguen con SA_APP hasta el paso 2); 2) un despliegue con `SPLIT_SERVICE_ACCOUNTS=1` (variable del repositorio en GitHub Actions) pasa cada servicio a su cuenta.
# SA_APP queda para el Job de carga masiva (necesita fotos, base y llave de rostros). Los nombres llevan «svc» para no chocar con los de los servicios (≤ 30 caracteres).
SPLIT_SERVICE_ACCOUNTS="${SPLIT_SERVICE_ACCOUNTS:-0}"
SA_SVC_WEB="golden-svc-web${SUFFIX}"; SA_SVC_PUBLICO="golden-svc-publico${SUFFIX}"; SA_SVC_BIOMETRIA="golden-svc-biometria${SUFFIX}"
service_sa() {   # nombre corto del servicio (web|publico|biometria) -> cuenta que lo ejecuta
  if [ "$SPLIT_SERVICE_ACCOUNTS" != 1 ]; then echo "$SA_APP"; return; fi
  case "$1" in web) echo "$SA_SVC_WEB";; publico) echo "$SA_SVC_PUBLICO";; biometria) echo "$SA_SVC_BIOMETRIA";; *) echo "$SA_APP";; esac
}

# Cloud Run
SVC_WEB="golden-web${SUFFIX}"; SVC_PUBLICO="golden-publico${SUFFIX}"; SVC_BIOMETRIA="golden-biometria${SUFFIX}"
JOB_MIGRATE="golden-migrate${SUFFIX}"; JOB_BULK="golden-bulk${SUFFIX}"; JOB_OPS="golden-ops${SUFFIX}"
run_url() { echo "https://$1-${PROJECT_NUMBER}.${REGION}.run.app"; }          # formato determinista de Cloud Run
run_path() { echo "projects/${PROJECT_ID}/locations/${REGION}/$1/$2"; }

# Dominio público y sitio de Firebase Hosting. Sin Firebase (staging en el mismo proyecto que producción, FIREBASE_DEPLOY=0) no hay quien
# reparta las rutas entre los 3 servicios: el servicio web de staging sirve TODA la app (WEB_MODULE) y su URL de Cloud Run es la pública.
WEB_MODULE="app.entrypoints.web:app"
if [ "$GOLDEN_ENV" = production ]; then
  FIREBASE_SITE="${FIREBASE_SITE:-golden-app-${PROJECT_NUMBER}}"; PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://app.golden-eventos.com}"
elif [ "$FIREBASE_DEPLOY" = 1 ]; then
  FIREBASE_SITE="${FIREBASE_SITE:-golden-staging-${PROJECT_NUMBER}}"; PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://${FIREBASE_SITE}.web.app}"
else
  FIREBASE_SITE=""; WEB_MODULE="app.main:app"; PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-$(run_url "golden-web${SUFFIX}")}"
fi
# Formulario «Pide tu cotización» del sitio web (22-nov-2026, docs/26 Parte C): orígenes del SITIO que pueden llamar a POST /api/public/quote-request (no es secreto). Producción: golden-eventos.com;
# staging: el sitio de ensayo golden-sitio-<número del proyecto>. El correo de destino (QUOTE_TO_EMAIL) es un dato de una persona: va como secreto «quote-to-email» (opcional; ver APP_SECRETS).
if [ "$GOLDEN_ENV" = production ]; then QUOTE_ALLOWED_ORIGINS="${QUOTE_ALLOWED_ORIGINS:-https://golden-eventos.com,https://www.golden-eventos.com}"; else QUOTE_ALLOWED_ORIGINS="${QUOTE_ALLOWED_ORIGINS:-https://golden-sitio-${PROJECT_NUMBER}.web.app}"; fi

# URL limpia de las inscripciones (D2.5k, docs/20): vacío = todo sigue saliendo como /f/<evento>/<formulario>. Con valor (https://app.golden-eventos.com/inscripciones) los enlaces de correos y del panel
# salen limpios (/inscripciones/<evento>/<formulario>). Mismo host de la app: no hay sitio, dominio ni CORS aparte.
PUBLIC_FORMS_BASE_URL="${PUBLIC_FORMS_BASE_URL:-}"

# Orígenes que el bucket deja hacer PUT directo desde el navegador (CORS de la subida con URL firmada). UNA sola definición: la usan bootstrap.sh (la aplica) y
# move_region.sh verify (comprueba EXACTAMENTE esta lista), calculada desde el proyecto y la región. Plantilla de la regla: deploy/gcs-app-cors.json (solo su
# origin cambia). Producción: el dominio propio y los sitios de Firebase, sin run.app (salvo CORS_INCLUDE_RUN_URLS=1). Staging: además las dos URL run.app del servicio web (para probar directo).
# Cloud Run da a cada servicio DOS URL válidas y el navegador puede entrar por cualquiera: la determinista (golden-web-staging-<nº de proyecto>.<región>.run.app) y la corta con hash
# (golden-web-staging-<hash>-uk.a.run.app, que NO se puede calcular: solo se lee del servicio). El CORS del bucket debe tener las dos (incidente de staging, 2026-10-08: solo estaba la
# primera y el PUT de la carga de la base se bloqueaba desde la segunda). Si el servicio aún no existe, solo hay la determinista: por eso cors.sh se vuelve a correr al final de bootstrap.sh.
run_urls() {
  run_url "$1"
  gcloud run services describe "$1" --region "$REGION" --format=json 2>/dev/null | python3 -c '
import json, sys
meta = json.load(sys.stdin).get("metadata", {})
print((meta.get("annotations") or {}).get("run.googleapis.com/urls", "[]"))' 2>/dev/null     | python3 -c 'import json, sys; [print(u) for u in json.load(sys.stdin)]' 2>/dev/null || true
}
cors_origins() {
  {
    echo "$PUBLIC_BASE_URL"
    [ -z "$FIREBASE_SITE" ] || { echo "https://${FIREBASE_SITE}.web.app"; echo "https://${FIREBASE_SITE}.firebaseapp.com"; }
    # run.app: en staging siempre (se prueba directo); en producción NO (solo el dominio y Firebase) salvo CORS_INCLUDE_RUN_URLS=1 (p. ej. mientras se verifica por la URL de Cloud Run antes del dominio).
    if [ "$GOLDEN_ENV" != production ] || [ "${CORS_INCLUDE_RUN_URLS:-0}" = 1 ]; then run_urls "golden-web${SUFFIX}"; fi
  } | { if [ "$GOLDEN_ENV" = production ] && [ "${CORS_INCLUDE_RUN_URLS:-0}" != 1 ]; then grep -v '\.run\.app$'; else cat; fi; } | grep '^https://' | sort -u
}

# Cola, programador
QUEUE="golden-jobs${SUFFIX}"
QUEUE_FACES="golden-faces${SUFFIX}"      # cálculos faciales (vector tras la aceptación): cola aparte, 2 despachos simultáneos, ejecuta el servicio de biometría
SCHEDULER_OPS="golden-ops-hourly${SUFFIX}"

# Buckets: NUEVOS y en la región del entorno (la ubicación de un bucket no se puede cambiar, y los que ya tenía la VM están en otra región: usarlos
# costaría tráfico entre regiones en cada foto y cada respaldo). El nombre lleva la región, así mover de región crea uno nuevo sin chocar con el viejo
# (los nombres son únicos en todo Google Cloud). Las copias que hace la VM (`data/`, `config/`, sus volcados) siguen en los buckets viejos hasta apagar la VM.
# Staging: uno solo (app y respaldos) para que su cuenta de servicio no toque nada de producción.
if [ "$GOLDEN_ENV" = production ]; then
  APP_BUCKET="${APP_BUCKET:-${PROJECT_ID}-golden-app-${REGION}}"; APP_PREFIX="app"
  BACKUP_BUCKET="${BACKUP_BUCKET:-${PROJECT_ID}-golden-backups-${REGION}}"
else
  APP_BUCKET="${APP_BUCKET:-${PROJECT_ID}-golden-staging-${REGION}}"; APP_PREFIX=""
  BACKUP_BUCKET="$APP_BUCKET"
fi

# Secretos (nombre en Secret Manager → variable de entorno). Los marcados con * son obligatorios.
secret_name() { echo "golden-$1${SUFFIX}"; }
APP_SECRETS="database-url:DATABASE_URL* secret-key:SECRET_KEY* face-encryption-key:FACE_ENCRYPTION_KEY* ops-token:OPS_TOKEN*
wompi-public-key:WOMPI_PUBLIC_KEY wompi-integrity-secret:WOMPI_INTEGRITY_SECRET wompi-events-secret:WOMPI_EVENTS_SECRET wompi-private-key:WOMPI_PRIVATE_KEY
wompi-sandbox-public-key:WOMPI_SANDBOX_PUBLIC_KEY wompi-sandbox-integrity-secret:WOMPI_SANDBOX_INTEGRITY_SECRET
wompi-sandbox-events-secret:WOMPI_SANDBOX_EVENTS_SECRET wompi-sandbox-private-key:WOMPI_SANDBOX_PRIVATE_KEY
azure-tenant-id:AZURE_TENANT_ID azure-client-id:AZURE_CLIENT_ID azure-client-secret:AZURE_CLIENT_SECRET graph-sender:GRAPH_SENDER
payment-keys-encryption-key:PAYMENT_KEYS_ENCRYPTION_KEY neon-api-key:NEON_API_KEY quote-to-email:QUOTE_TO_EMAIL webpush-vapid-key:WEBPUSH_VAPID_KEY"   # neon-api-key: Gastos › uso de Neon (opcional; se omite si el secreto no existe)
# E8: secretos por servicio (solo cuentan con SPLIT_SERVICE_ACCOUNTS=1; sin él cada servicio recibe APP_SECRETS completo, como hasta hoy). `web` (panel, cobros y reembolsos, correos) los lleva todos.
# `publico` (abierto a internet: formularios, pagos, aceptación, escarapela digital) NO lleva las credenciales de correo de Microsoft ni la llave PRIVADA de Wompi (reembolsos): solo base, claves de la app,
# ops-token y las claves públicas/de firma de eventos de Wompi. `biometria` NO lleva Microsoft ni nada de Wompi (el correo y los pagos salen por la cola general, que ejecuta `web`).
# Los 4 primeros (database-url, secret-key, face-encryption-key, ops-token) se dejan en los tres por prudencia (la app los lee en el arranque y en /api/ops). Si un servicio pierde un secreto que SÍ usa, falla en staging al desplegar: por eso el interruptor se prueba allí primero.
SECRETS_WEB="$APP_SECRETS"
SECRETS_PUBLICO="database-url:DATABASE_URL* secret-key:SECRET_KEY* face-encryption-key:FACE_ENCRYPTION_KEY* ops-token:OPS_TOKEN*
wompi-public-key:WOMPI_PUBLIC_KEY wompi-integrity-secret:WOMPI_INTEGRITY_SECRET wompi-events-secret:WOMPI_EVENTS_SECRET
wompi-sandbox-public-key:WOMPI_SANDBOX_PUBLIC_KEY wompi-sandbox-integrity-secret:WOMPI_SANDBOX_INTEGRITY_SECRET wompi-sandbox-events-secret:WOMPI_SANDBOX_EVENTS_SECRET
payment-keys-encryption-key:PAYMENT_KEYS_ENCRYPTION_KEY quote-to-email:QUOTE_TO_EMAIL webpush-vapid-key:WEBPUSH_VAPID_KEY"
# ↑ F5-9 E: `publico` sirve /f/ (firma del pago) y /webhooks/ (firma de eventos): con cuentas de cobro de terceros (0118) necesita descifrar sus secretos de
#   integridad y de eventos. Sin esta llave, con SPLIT_SERVICE_ACCOUNTS=1 esos cobros fallaban. Ojo: la misma llave abre también la llave PRIVADA cifrada de esas cuentas.
SECRETS_BIOMETRIA="database-url:DATABASE_URL* secret-key:SECRET_KEY* face-encryption-key:FACE_ENCRYPTION_KEY* ops-token:OPS_TOKEN*"
service_secrets() {   # nombre corto del servicio -> lista «nombre:VARIABLE[*]» que recibe
  if [ "$SPLIT_SERVICE_ACCOUNTS" != 1 ]; then echo "$APP_SECRETS"; return; fi
  case "$1" in publico) echo "$SECRETS_PUBLICO";; biometria) echo "$SECRETS_BIOMETRIA";; *) echo "$SECRETS_WEB";; esac
}
# El Job de operaciones también manda correos (avisos) y lee lo de la app que necesita la purga (llave de rostros).
OPS_SECRETS="direct-database-url:DIRECT_DATABASE_URL* neon-api-key:NEON_API_KEY alert-email:ALERT_EMAIL
onedrive-tenant-id:ONEDRIVE_TENANT_ID onedrive-client-id:ONEDRIVE_CLIENT_ID onedrive-client-secret:ONEDRIVE_CLIENT_SECRET onedrive-drive-user:ONEDRIVE_DRIVE_USER onedrive-folder:ONEDRIVE_FOLDER backup-copy-encryption-key:BACKUP_COPY_ENCRYPTION_KEY"
