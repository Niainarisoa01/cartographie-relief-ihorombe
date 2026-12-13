#!/usr/bin/env bash
set -euo pipefail

# Sauvegarde quotidienne chiffrée (AES-256-CBC PBKDF2) de la base PostgreSQL/PostGIS
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${PROJECT_DIR}/.env.local"
BACKUP_DIR="${BACKUP_DIR:-${PROJECT_DIR}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

if [[ -z "${BACKUP_PASSPHRASE:-}" ]]; then
  echo "[ERREUR] BACKUP_PASSPHRASE non défini." >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/sig_district_${STAMP}.dump.enc"

export PGPASSWORD="${PGPASSWORD:-}"
pg_dump \
  -h "${PGHOST:-127.0.0.1}" \
  -p "${PGPORT:-5433}" \
  -U "${PGUSER:-sig_app}" \
  -d "${PGDATABASE:-sig_district}" \
  --format=custom \
  --compress=6 \
  | openssl enc -aes-256-cbc -salt -pbkdf2 -iter 100000 -pass env:BACKUP_PASSPHRASE -out "${OUT_FILE}"

chmod 600 "${OUT_FILE}"

# Nettoyage des sauvegardes au-delà de la rétention
find "${BACKUP_DIR}" -name "sig_district_*.dump.enc" -type f -mtime +"${RETENTION_DAYS}" -delete

echo "[OK] Sauvegarde chiffrée créée : ${OUT_FILE} ($(du -h "${OUT_FILE}" | cut -f1))"
