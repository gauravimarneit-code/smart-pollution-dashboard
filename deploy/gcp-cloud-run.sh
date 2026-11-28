#!/usr/bin/env bash
# Deploy to Google Cloud Run (Mumbai region). Requires the gcloud CLI and a GCP project with billing.
set -euo pipefail
PROJECT_ID="${1:?Usage: $0 <gcp-project-id> [region]}"
REGION="${2:-asia-south1}"

gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

# Builds the Dockerfile in Cloud Build and deploys it.
gcloud run deploy smart-pollution-dashboard \
  --source . \
  --region "$REGION" \
  --allow-unauthenticated \
  --memory 1Gi \
  --cpu 1 \
  --max-instances 1 \
  --port 8000

echo "Service URL:"
gcloud run services describe smart-pollution-dashboard --region "$REGION" --format 'value(status.url)'
