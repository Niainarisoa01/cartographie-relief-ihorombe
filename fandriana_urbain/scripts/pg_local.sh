#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PGDATA="${PROJECT_DIR}/data/pgdata"
PGRUN="${PROJECT_DIR}/data/pgrun"
PGLOG="${PROJECT_DIR}/data/postgres.log"
ENV_FILE="${PROJECT_DIR}/.env.local"
PGPORT="${PGPORT:-5433}"

generate_secrets() {
  if [[ ! -f "${ENV_FILE}" ]]; then
    local db_pass
    local sess_key
    local backup_pass
    db_pass="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
    sess_key="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    backup_pass="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
    umask 077
    cat > "${ENV_FILE}" <<EOF
DATABASE_URL=postgresql+psycopg2://sig_app:${db_pass}@127.0.0.1:${PGPORT}/sig_district
PGHOST=127.0.0.1
PGPORT=${PGPORT}
PGDATABASE=sig_district
PGUSER=sig_app
PGPASSWORD=${db_pass}
SESSION_SECRET=${sess_key}
BACKUP_PASSPHRASE=${backup_pass}
EOF
    chmod 600 "${ENV_FILE}"
    echo "[PG] Fichier de secrets local généré (0600) : ${ENV_FILE}"
  fi
}

load_env() {
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
}

init_cluster() {
  mkdir -p "${PGDATA}" "${PGRUN}"
  chmod 700 "${PGDATA}" "${PGRUN}"

  if [[ ! -f "${PGDATA}/PG_VERSION" ]]; then
    echo "[PG] Initialisation du cluster PostgreSQL + PostGIS dans ${PGDATA}..."
    initdb -D "${PGDATA}" -U postgres --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
    cat >> "${PGDATA}/postgresql.conf" <<EOF
listen_addresses = '127.0.0.1'
port = ${PGPORT}
unix_socket_directories = '${PGRUN}'
shared_buffers = 256MB
max_connections = 50
EOF
    cat > "${PGDATA}/pg_hba.conf" <<EOF
local   all             postgres                                trust
host    all             all             127.0.0.1/32            scram-sha-256
host    all             all             ::1/128                 scram-sha-256
EOF
  fi
}

start_cluster() {
  generate_secrets
  load_env
  init_cluster
  if ! pg_ctl -D "${PGDATA}" status >/dev/null 2>&1; then
    pg_ctl -D "${PGDATA}" -l "${PGLOG}" -o "-p ${PGPORT} -k ${PGRUN}" start
  fi

  # Créer le rôle applicatif non-superuser et la base PostGIS si absents
  psql -h "${PGRUN}" -p "${PGPORT}" -U postgres -d postgres -tAc \
    "SELECT 1 FROM pg_roles WHERE rolname = 'sig_app'" | grep -q 1 || \
    psql -h "${PGRUN}" -p "${PGPORT}" -U postgres -d postgres -v pw="${PGPASSWORD}" <<'SQL'
SELECT format('CREATE ROLE sig_app WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', :'pw') \gexec
SQL

  psql -h "${PGRUN}" -p "${PGPORT}" -U postgres -d postgres -tAc \
    "SELECT 1 FROM pg_database WHERE datname = 'sig_district'" | grep -q 1 || \
    psql -h "${PGRUN}" -p "${PGPORT}" -U postgres -d postgres -c \
      "CREATE DATABASE sig_district OWNER sig_app;"

  psql -h "${PGRUN}" -p "${PGPORT}" -U postgres -d sig_district -c \
    "CREATE EXTENSION IF NOT EXISTS postgis; GRANT ALL ON SCHEMA public TO sig_app;" >/dev/null

  echo "[PG] PostgreSQL + PostGIS actif sur 127.0.0.1:${PGPORT} (base sig_district)."
}

stop_cluster() {
  if [[ -f "${PGDATA}/PG_VERSION" ]] && pg_ctl -D "${PGDATA}" status >/dev/null 2>&1; then
    pg_ctl -D "${PGDATA}" stop -m fast
    echo "[PG] Cluster arrêté."
  fi
}

case "${1:-start}" in
  start) start_cluster ;;
  stop) stop_cluster ;;
  status) pg_ctl -D "${PGDATA}" status || true ;;
  *) echo "Usage: $0 {start|stop|status}" && exit 1 ;;
esac
