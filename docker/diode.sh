#!/usr/bin/env bash
# Stage 6: NetBox Diode server for DC-Netbox-Lab (self-hosted Community stack).
#
# Usage (from the repo root):
#   ./docker/diode.sh install       # download Diode quickstart into DIODE_DIR (/opt/diode) and generate OAuth2 secrets
#   ./docker/diode.sh up            # start the Diode server containers on port 8080
#   ./docker/diode.sh wire-netbox   # write netbox-to-diode secret into netbox.env (git-ignored) and recreate netbox
#   ./docker/diode.sh status        # show Diode container status
#   ./docker/diode.sh logs          # follow Diode reconciler/ingester logs
#   ./docker/diode.sh down          # stop Diode server containers (volumes kept)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
NBD_DIR="${SCRIPT_DIR}/netbox-docker"

# Prefer /opt/diode if it already exists (standard Diode quickstart location),
# otherwise allow overriding via DIODE_DIR or fall back to /opt/diode.
DIODE_DIR="${DIODE_DIR:-/opt/diode}"
QUICKSTART_URL="https://raw.githubusercontent.com/netboxlabs/diode/release/diode-server/docker/scripts/quickstart.sh"

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

compose() {
  (cd "${DIODE_DIR}" && "${DOCKER[@]}" compose "$@")
}

need_install() {
  if [[ ! -f "${DIODE_DIR}/docker-compose.yaml" ]]; then
    echo "Diode server is not installed in ${DIODE_DIR}. Run: ./docker/diode.sh install" >&2
    exit 1
  fi
}

netbox_url() {
  local url=""
  if [[ -f "${REPO_ROOT}/.env" ]]; then
    url="$(grep -E '^NETBOX_URL=' "${REPO_ROOT}/.env" | cut -d= -f2- | tr -d '"'"'"'' || true)"
  fi
  echo "${url:-http://192.168.1.80:8000}"
}

install() {
  if [[ -f "${DIODE_DIR}/docker-compose.yaml" ]]; then
    echo "Already installed: ${DIODE_DIR}"
    return
  fi

  if ! command -v jq >/dev/null 2>&1; then
    echo "[FAIL] jq is required by Diode quickstart.sh. Install it with: sudo apt-get install -y jq" >&2
    exit 1
  fi

  echo ">> Preparing Diode directory: ${DIODE_DIR}"
  if [[ ! -d "${DIODE_DIR}" ]]; then
    sudo mkdir -p "${DIODE_DIR}"
    sudo chown "$(id -u):$(id -g)" "${DIODE_DIR}"
  fi

  local nb_url
  nb_url="$(netbox_url)"
  echo ">> Running Diode quickstart against NetBox at ${nb_url}"
  (
    cd "${DIODE_DIR}"
    curl -sSfLo quickstart.sh "${QUICKSTART_URL}"
    chmod +x quickstart.sh
    ./quickstart.sh "${nb_url}"
  )
  echo ">> Done. Next: ./docker/diode.sh up && ./docker/diode.sh wire-netbox"
}

up() {
  need_install
  echo ">> Starting Diode server containers in ${DIODE_DIR}"
  compose up -d
  compose ps
}

wire_netbox() {
  need_install
  local creds_file="${DIODE_DIR}/oauth2/client/client-credentials.json"
  local netbox_env="${NBD_DIR}/env/netbox.env"

  if [[ ! -f "${creds_file}" ]]; then
    echo "[FAIL] Missing ${creds_file}. Run './docker/diode.sh install' first." >&2
    exit 1
  fi
  if [[ ! -f "${netbox_env}" ]]; then
    echo "[FAIL] Missing ${netbox_env}. Run './docker/netbox.sh install' first." >&2
    exit 1
  fi

  local secret
  secret="$(jq -r '.[] | select(.client_id == "netbox-to-diode") | .client_secret' "${creds_file}")"
  if [[ -z "${secret}" || "${secret}" == "null" ]]; then
    echo "[FAIL] Could not extract netbox-to-diode secret from ${creds_file}" >&2
    exit 1
  fi

  echo ">> Writing NETBOX_TO_DIODE_CLIENT_SECRET into git-ignored ${netbox_env}"
  if grep -q '^NETBOX_TO_DIODE_CLIENT_SECRET=' "${netbox_env}"; then
    sed -i "s|^NETBOX_TO_DIODE_CLIENT_SECRET=.*|NETBOX_TO_DIODE_CLIENT_SECRET=${secret}|" "${netbox_env}"
  else
    echo "NETBOX_TO_DIODE_CLIENT_SECRET=${secret}" >> "${netbox_env}"
  fi

  echo ">> Syncing configuration/plugins.py and recreating netbox + netbox-worker"
  cp "${SCRIPT_DIR}/configuration/plugins.py" "${NBD_DIR}/configuration/plugins.py"
  cp "${SCRIPT_DIR}/docker-compose.override.yml" "${NBD_DIR}/docker-compose.override.yml"
  (cd "${NBD_DIR}" && "${DOCKER[@]}" compose up -d --force-recreate netbox netbox-worker)
  echo ">> Done. Next: create Orb Agent credentials in NetBox UI -> Diode -> Client Credentials"
}

case "${1:-}" in
  install)      install ;;
  up)           up ;;
  wire-netbox)  wire_netbox ;;
  down)         need_install; compose down ;;
  status)       need_install; compose ps ;;
  logs)         need_install; compose logs -f --tail 100 diode-ingester diode-reconciler ;;
  *)
    sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
