#!/usr/bin/env bash
# Одноразовая настройка Google Cloud для автодеплоя. Запускать после `gcloud auth login`.
# Создаёт репозиторий образов, сервисный аккаунт для GitHub (с правами только на sportslot-api)
# и ключ для него.
set -euo pipefail

PROJECT=word-ap-project
REGION=europe-west3
SERVICE=sportslot-api
REPO=sportslot
SA=github-deployer
SA_EMAIL="$SA@$PROJECT.iam.gserviceaccount.com"
KEY_FILE="${1:-github-deployer-key.json}"

gcloud config set project "$PROJECT"

gcloud services enable run.googleapis.com artifactregistry.googleapis.com iam.googleapis.com

gcloud artifacts repositories describe "$REPO" --location "$REGION" >/dev/null 2>&1 \
  || gcloud artifacts repositories create "$REPO" --repository-format=docker --location "$REGION" \
       --description "Образы SportSlot"

gcloud iam service-accounts describe "$SA_EMAIL" >/dev/null 2>&1 \
  || gcloud iam service-accounts create "$SA" --display-name "Деплой SportSlot из GitHub"

# Права только на нужное: запись образов в свой репозиторий и обновление одного сервиса.
gcloud artifacts repositories add-iam-policy-binding "$REPO" --location "$REGION" \
  --member "serviceAccount:$SA_EMAIL" --role roles/artifactregistry.writer >/dev/null
gcloud run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
  --member "serviceAccount:$SA_EMAIL" --role roles/run.developer >/dev/null

# Сервис запускается от своего сервисного аккаунта; деплоить от его имени можно только с этой ролью.
RUNTIME_SA=$(gcloud run services describe "$SERVICE" --region "$REGION" \
  --format 'value(spec.template.spec.serviceAccountName)')
if [ -z "$RUNTIME_SA" ]; then
  NUMBER=$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')
  RUNTIME_SA="$NUMBER-compute@developer.gserviceaccount.com"
fi
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
  --member "serviceAccount:$SA_EMAIL" --role roles/iam.serviceAccountUser >/dev/null

gcloud iam service-accounts keys create "$KEY_FILE" --iam-account "$SA_EMAIL"

echo
echo "Готово. Ключ сохранён в $KEY_FILE."
echo "Вставьте его содержимое в GitHub: Settings → Secrets and variables → Actions → New secret,"
echo "имя секрета: GCP_SA_KEY. После этого удалите файл ключа с компьютера."
