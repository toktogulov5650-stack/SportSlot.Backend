#!/usr/bin/env bash
# Одноразовая настройка Google Cloud для автодеплоя. Запускать после `gcloud auth login`.
# Создаёт репозиторий образов, сервисный аккаунт для GitHub и ключ для него.
set -euo pipefail

PROJECT=ecobilling-karakulja
REGION=europe-west3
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

for role in roles/run.admin roles/artifactregistry.writer roles/iam.serviceAccountUser; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:$SA_EMAIL" --role "$role" --condition=None >/dev/null
done

gcloud iam service-accounts keys create "$KEY_FILE" --iam-account "$SA_EMAIL"

echo
echo "Готово. Ключ сохранён в $KEY_FILE."
echo "Вставьте его содержимое в GitHub: Settings → Secrets and variables → Actions → New secret,"
echo "имя секрета: GCP_SA_KEY. После этого удалите файл ключа с компьютера."
