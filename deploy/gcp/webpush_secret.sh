#!/usr/bin/env bash
# Crea (una sola vez) la llave de las notificaciones al celular (Web Push, docs/30 fase 1) en Secret Manager y le da permiso de lectura a las cuentas de la aplicación.
# La ejecuta Juan David, una vez por entorno, ANTES del despliegue que trae las notificaciones:
#
#   REGION=us-east4 CLOUDSDK_CORE_PROJECT=goldenweb-staging bash deploy/gcp/webpush_secret.sh staging
#   REGION=us-east4 CLOUDSDK_CORE_PROJECT=goldenweb-prod    bash deploy/gcp/webpush_secret.sh production
#
# Si el secreto ya tiene valor NO lo cambia (cambiar la llave obligaría a todos a volver a activar los avisos en su dispositivo). El valor nunca se muestra.
# Sin este secreto la aplicación funciona igual: la campana y el correo siguen, solo queda apagado el envío al celular.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=deploy/gcp/config.sh
source deploy/gcp/config.sh "${1:-}"
S="$(secret_name webpush-vapid-key)"
if gcloud secrets versions access latest --secret "$S" >/dev/null 2>&1; then
  echo "✓ $S ya tiene valor: no se toca."
else
  gcloud secrets describe "$S" >/dev/null 2>&1 || gcloud secrets create "$S" --replication-policy automatic >/dev/null
  # 32 bytes al azar en base64url = una llave privada P-256 válida (la aplicación deriva la pública).
  head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n' | gcloud secrets versions add "$S" --data-file=- >/dev/null
  echo "✓ $S creado."
fi
for sa in "$SA_APP" "$SA_OPS" "$SA_SVC_WEB" "$SA_SVC_PUBLICO" "$SA_SVC_BIOMETRIA"; do
  gcloud secrets add-iam-policy-binding "$S" --member "serviceAccount:$(sa_email "$sa")" --role roles/secretmanager.secretAccessor --quiet >/dev/null || echo "⚠ no se pudo dar permiso a $sa" >&2
done
echo "== LISTO ($GOLDEN_ENV): el próximo despliegue conecta la llave sola (WEBPUSH_VAPID_KEY)."
