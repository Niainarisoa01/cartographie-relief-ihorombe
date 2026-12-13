#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${PROJECT_DIR}/.env.local"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "[ERREUR] .env.local absent. Lancez scripts/pg_local.sh start ou configurez DATABASE_URL." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

host="${PGHOST:-127.0.0.1}"
port="${PGPORT:-5433}"
database="${PGDATABASE:-sig_district}"
user="${PGUSER:-sig_app}"

for attempt in $(seq 1 30); do
  if pg_isready -h "${host}" -p "${port}" -U "${user}" -d "${database}" >/dev/null 2>&1; then
    break
  fi
  if [[ "${attempt}" -eq 30 ]]; then
    echo "[ERREUR] PostgreSQL indisponible sur ${host}:${port}/${database}." >&2
    exit 1
  fi
  sleep 1
done

cd "${PROJECT_DIR}"
../.venv/bin/alembic upgrade head
printf '[OK] Base de test prête sur %s:%s/%s\n' "${host}" "${port}" "${database}"
