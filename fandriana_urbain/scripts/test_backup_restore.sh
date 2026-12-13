#!/usr/bin/env bash
# Vérifie de bout en bout qu'une sauvegarde chiffrée est restaurable :
# sauvegarde -> déchiffrement -> restauration dans une base temporaire -> comparaison des comptages -> nettoyage.
# Prérequis : cluster local démarré (scripts/pg_local.sh start). Aucun fichier n'est laissé dans le dépôt.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${PROJECT_DIR}/.env.local"
PGRUN="${PGRUN:-${PROJECT_DIR}/data/pgrun}"

[[ -f "${ENV_FILE}" ]] || { echo "[ERREUR] .env.local absent (lancer scripts/pg_local.sh start)." >&2; exit 1; }
set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a
PGPORT="${PGPORT:-5433}"
SOURCE_DB="${PGDATABASE:-sig_district}"
RESTORE_DB="sig_restore_check_$$"
WORK_DIR="$(mktemp -d)"
chmod 700 "${WORK_DIR}"

super_psql() { psql -h "${PGRUN}" -p "${PGPORT}" -U postgres -v ON_ERROR_STOP=1 -qtA "$@"; }

cleanup() {
  super_psql -d postgres -c "DROP DATABASE IF EXISTS ${RESTORE_DB};" >/dev/null 2>&1 || true
  rm -rf "${WORK_DIR}"
}
trap cleanup EXIT

echo "[1/4] Sauvegarde chiffrée vers un répertoire temporaire..."
BACKUP_DIR="${WORK_DIR}/backups" RETENTION_DAYS=1 bash "${SCRIPT_DIR}/backup_postgis.sh" >/dev/null
enc="$(find "${WORK_DIR}/backups" -name 'sig_district_*.dump.enc' -type f | head -1)"
[[ -n "${enc}" ]] || { echo "[ÉCHEC] Aucune sauvegarde produite." >&2; exit 1; }

echo "[2/4] Déchiffrement et contrôle de l'archive..."
openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 -pass env:BACKUP_PASSPHRASE -in "${enc}" -out "${WORK_DIR}/restore.dump"
pg_restore --list "${WORK_DIR}/restore.dump" >/dev/null

echo "[3/4] Restauration dans la base temporaire ${RESTORE_DB}..."
super_psql -d postgres -c "CREATE DATABASE ${RESTORE_DB};" >/dev/null
pg_restore -h "${PGRUN}" -p "${PGPORT}" -U postgres -d "${RESTORE_DB}" --no-owner --exit-on-error "${WORK_DIR}/restore.dump"

echo "[4/4] Comparaison source / restauration..."
fail=0
for table in districts communes fokontany houses households house_events audit_logs alembic_version; do
  src="$(super_psql -d "${SOURCE_DB}" -c "SELECT COUNT(*) FROM ${table}")"
  dst="$(super_psql -d "${RESTORE_DB}" -c "SELECT COUNT(*) FROM ${table}")"
  status="OK"; [[ "${src}" == "${dst}" ]] || { status="ÉCART"; fail=1; }
  printf '  %-16s source=%-8s restaurée=%-8s %s\n' "${table}" "${src}" "${dst}" "${status}"
done
trg="$(super_psql -d "${RESTORE_DB}" -c "SELECT COUNT(*) FROM pg_trigger WHERE tgname = 'trg_audit_logs_immutable'")"
[[ "${trg}" == "1" ]] || { echo "  trigger d'immutabilité audit_logs absent" >&2; fail=1; }

if [[ "${fail}" -ne 0 ]]; then
  echo "[ÉCHEC] La sauvegarde restaurée ne correspond pas à la source." >&2
  exit 1
fi
echo "[OK] Sauvegarde chiffrée restaurable et conforme (fichiers temporaires supprimés)."
