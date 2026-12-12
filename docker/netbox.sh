#!/usr/bin/env bash
# NetBox for DC-Netbox-Lab, run with the official netbox-docker project.
#
# Usage (from the repo root):
#   ./docker/netbox.sh install     # first time: download netbox-docker and create random passwords
#   ./docker/netbox.sh up          # start NetBox and wait until it is healthy
#   ./docker/netbox.sh superuser   # create the NetBox admin user (asks for name/password)
#   ./docker/netbox.sh status      # show the containers
#   ./docker/netbox.sh logs        # follow the NetBox logs (Ctrl+C to exit)
#   ./docker/netbox.sh down        # stop NetBox (data is kept in Docker volumes)
set -euo pipefail

# Pinned release of netbox-community/netbox-docker (ships NetBox v4.7).
NETBOX_DOCKER_VERSION="5.1.2"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NBD_DIR="${SCRIPT_DIR}/netbox-docker"   # git-ignored: upstream code and its env files with our secrets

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

up() {
  need_install
  cp "${SCRIPT_DIR}/docker-compose.override.yml" "${NBD_DIR}/docker-compose.override.yml"
  echo ">> Pulling images (first time takes a few minutes)"
  compose pull --quiet
  echo ">> Starting NetBox and waiting until it is healthy (first start runs DB migrations, up to ~5 min)"
  compose up -d --wait --wait-timeout 600
  compose ps
  echo ""
  echo ">> NetBox is up: http://$(hostname -I | awk '{print $1}'):8000"
}

case "${1:-}" in
  install)   install ;;
  up)        up ;;
  down)      need_install; compose down ;;
  status)    need_install; compose ps ;;
  logs)      need_install; compose logs -f --tail 100 netbox ;;
  superuser) need_install; compose exec netbox /opt/netbox/netbox/manage.py createsuperuser ;;
  *)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
