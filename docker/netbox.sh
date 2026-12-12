#!/usr/bin/env bash
# NetBox for DC-Netbox-Lab, run with the official netbox-docker project.
#
# Usage (from the repo root):
#   ./docker/netbox.sh install     # first time: download netbox-docker and create random passwords
#   ./docker/netbox.sh build       # build our NetBox image with its plugins (Topology View, Diode)
#   ./docker/netbox.sh up          # start NetBox and wait until it is healthy
#   ./docker/netbox.sh superuser   # create the NetBox admin user (asks for name/password)
#   ./docker/netbox.sh status      # show the containers
#   ./docker/netbox.sh logs        # follow the NetBox logs (Ctrl+C to exit)
#   ./docker/netbox.sh down        # stop NetBox (data is kept in Docker volumes)
#   ./docker/netbox.sh backup      # dump the database to docker/backups/ (keeps the last 3)
#   ./docker/netbox.sh restore <file>  # wipe the database and restore it from a backup file
set -euo pipefail

# Pinned release of netbox-community/netbox-docker (ships NetBox v4.7).
NETBOX_DOCKER_VERSION="5.1.2"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NBD_DIR="${SCRIPT_DIR}/netbox-docker"   # git-ignored: upstream code and its env files with our secrets
BACKUP_DIR="${SCRIPT_DIR}/backups"      # git-ignored: database dumps, kept only on this server
BACKUPS_TO_KEEP=3

# Use sudo for docker only if the current user is not in the docker group yet.
DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

compose() {
  (cd "${NBD_DIR}" && "${DOCKER[@]}" compose "$@")
}

need_install() {
  if [[ ! -f "${NBD_DIR}/docker-compose.yml" ]]; then
    echo "netbox-docker is not installed yet. Run: ./docker/netbox.sh install" >&2
    exit 1
  fi
}

rand() {
  # 64 hex characters: long enough for SECRET_KEY / API_TOKEN_PEPPER (min. 50), no special characters
  python3 -c 'import secrets; print(secrets.token_hex(32))'
}

set_var() {
  # set_var <file> <VAR> <value>: replace the line VAR=... in an env file
  sed -i "s|^$2=.*|$2=$3|" "$1"
}

install() {
  if [[ -d "${NBD_DIR}" ]]; then
    echo "Already installed: ${NBD_DIR}"
    echo "Installed version: $(git -C "${NBD_DIR}" describe --tags 2>/dev/null || echo unknown)"
    return
  fi

  echo ">> Downloading netbox-docker ${NETBOX_DOCKER_VERSION}"
  git -c advice.detachedHead=false clone --quiet --depth 1 --branch "${NETBOX_DOCKER_VERSION}" \
    https://github.com/netbox-community/netbox-docker.git "${NBD_DIR}"

  echo ">> Replacing the public default passwords with random ones"
  local env="${NBD_DIR}/env"
  local db_pw redis_pw cache_pw
  db_pw="$(rand)"; redis_pw="$(rand)"; cache_pw="$(rand)"

  set_var "${env}/netbox.env"      SECRET_KEY            "$(rand)"
  set_var "${env}/netbox.env"      API_TOKEN_PEPPER_1    "$(rand)"
  set_var "${env}/netbox.env"      DB_PASSWORD           "${db_pw}"
  set_var "${env}/postgres.env"    POSTGRES_PASSWORD     "${db_pw}"
  set_var "${env}/netbox.env"      REDIS_PASSWORD        "${redis_pw}"
  set_var "${env}/redis.env"       REDIS_PASSWORD        "${redis_pw}"
  set_var "${env}/netbox.env"      REDIS_CACHE_PASSWORD  "${cache_pw}"
  set_var "${env}/redis-cache.env" REDIS_PASSWORD        "${cache_pw}"
  chmod 600 "${env}"/*.env

  echo ">> Done. Next: ./docker/netbox.sh up"
}

sync_plugin_files() {
  # Copies our plugin build inputs into netbox-docker, overwriting its
  # placeholder configuration/plugins.py with ours.
  cp "${SCRIPT_DIR}/Dockerfile-Plugins" "${NBD_DIR}/Dockerfile-Plugins"
  cp "${SCRIPT_DIR}/plugin-requirements.txt" "${NBD_DIR}/plugin-requirements.txt"
  cp "${SCRIPT_DIR}/configuration/plugins.py" "${NBD_DIR}/configuration/plugins.py"
}

build() {
  need_install
  sync_plugin_files
  cp "${SCRIPT_DIR}/docker-compose.override.yml" "${NBD_DIR}/docker-compose.override.yml"
  echo ">> Building the NetBox image with our plugins (Topology View, Diode) - takes a few minutes"
  compose build --no-cache netbox
  echo ">> Done. Next: ./docker/netbox.sh up"
}

up() {
  need_install
  sync_plugin_files
  cp "${SCRIPT_DIR}/docker-compose.override.yml" "${NBD_DIR}/docker-compose.override.yml"
  echo ">> Pulling images (first time takes a few minutes)"
  compose pull --quiet
  echo ">> Starting NetBox and waiting until it is healthy (first start runs DB migrations, up to ~5 min)"
  compose up -d --wait --wait-timeout 600
  compose ps
  echo ""
  echo ">> NetBox is up: http://$(hostname -I | awk '{print $1}'):8000"
}

backup() {
  need_install
  mkdir -p "${BACKUP_DIR}"
  local file="${BACKUP_DIR}/netbox-$(date +%Y%m%d-%H%M%S).sql.gz"

  echo ">> Dumping the NetBox database"
  # --clean --if-exists: the dump includes "DROP ... IF EXISTS" statements, so
  # restoring it into an existing database replaces its contents cleanly.
  compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" --clean --if-exists "$POSTGRES_DB"' \
    | gzip > "${file}"
  echo ">> Saved: ${file} ($(du -h "${file}" | cut -f1))"

  echo ">> Keeping the ${BACKUPS_TO_KEEP} most recent backups"
  ls -1t "${BACKUP_DIR}"/netbox-*.sql.gz 2>/dev/null \
    | tail -n "+$((BACKUPS_TO_KEEP + 1))" \
    | xargs -r rm -v --
}

restore() {
  need_install
  local file="${1:-}"

  if [[ -z "${file}" ]]; then
    echo "Usage: ./docker/netbox.sh restore <backup-file>" >&2
    echo "Available backups in ${BACKUP_DIR}:" >&2
    ls -1 "${BACKUP_DIR}" 2>/dev/null >&2 || echo "  (none yet — run './docker/netbox.sh backup' first)" >&2
    exit 1
  fi
  if [[ ! -f "${file}" && -f "${BACKUP_DIR}/${file}" ]]; then
    file="${BACKUP_DIR}/${file}"
  fi
  if [[ ! -f "${file}" ]]; then
    echo "Backup file not found: ${file}" >&2
    exit 1
  fi

  echo "!! This replaces everything currently in NetBox with the contents of:"
  echo "   ${file}"
  read -r -p "Type 'yes' to continue: " confirm
  if [[ "${confirm}" != "yes" ]]; then
    echo "Cancelled."
    exit 1
  fi

  echo ">> Stopping netbox and netbox-worker so nothing writes during the restore"
  compose stop netbox netbox-worker
  echo ">> Restoring the database from ${file}"
  gunzip -c "${file}" | compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
  echo ">> Restarting NetBox"
  compose up -d --wait --wait-timeout 300 netbox netbox-worker
  echo ">> Restore complete."
}

case "${1:-}" in
  install)   install ;;
  build)     build ;;
  up)        up ;;
  down)      need_install; compose down ;;
  status)    need_install; compose ps ;;
  logs)      need_install; compose logs -f --tail 100 netbox ;;
  superuser) need_install; compose exec netbox /opt/netbox/netbox/manage.py createsuperuser ;;
  backup)    backup ;;
  restore)   restore "${2:-}" ;;
  *)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
