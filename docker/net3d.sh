#!/usr/bin/env bash
# Stage 7 (bonus 3D viewer): run net3d against DC-Netbox-Lab's NetBox v4.7.
#
# Upstream project: https://github.com/hervehildenbrand/net3d
# Zoom continuously from the world map (Site: Tel Aviv) -> 3D glass building
# (16 racks across POD-1/2, ROW-A/B) -> 3D rack elevation with live cabling.
#
# Usage (from the repo root):
#   ./docker/net3d.sh install   # clone net3d (git-ignored), patch NetBox v4.7 v2 token auth, geocode Tel Aviv
#   ./docker/net3d.sh up        # build & start net3d on http://192.168.1.80:9000
#   ./docker/net3d.sh status    # show container status
#   ./docker/net3d.sh logs      # follow net3d container logs
#   ./docker/net3d.sh down      # stop net3d
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
NET3D_DIR="${SCRIPT_DIR}/net3d"
NET3D_PORT="${NET3D_PORT:-9000}"
NET3D_REPO="https://github.com/hervehildenbrand/net3d.git"

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

compose() {
  (cd "${NET3D_DIR}" && "${DOCKER[@]}" compose "$@")
}

need_install() {
  if [[ ! -f "${NET3D_DIR}/docker-compose.yml" ]]; then
    echo "net3d is not installed yet. Run: ./docker/net3d.sh install" >&2
    exit 1
  fi
}

read_env_var() {
  local key="$1"
  if [[ ! -f "${REPO_ROOT}/.env" ]]; then
    echo ""
    return
  fi
  grep -E "^${key}=" "${REPO_ROOT}/.env" | cut -d= -f2- | tr -d '"'"'"'' || true
}

patch_net3d_for_lab() {
  # 1. Upstream net3d hardcodes `Authorization: Token ${token}` (NetBox v1 header).
  #    NetBox 4.7 API tokens v2 (`nbt_...`) require `Authorization: Bearer ${token}`.
  # 2. Upstream net3d enables @fastify/helmet's default `upgrade-insecure-requests`
  #    CSP directive, which works on http://localhost but forces Chrome on a plain
  #    HTTP LAN IP (http://192.168.1.80:9000) to rewrite /assets/*.js to https://,
  #    causing a blank white screen. Disable upgradeInsecureRequests + HSTS for LAN HTTP.
  python3 - "${NET3D_DIR}" << 'PY'
import pathlib
import sys

root = pathlib.Path(sys.argv[1]) / "packages" / "server" / "src"
expr = "(token.startsWith('nbt_') || token.startsWith('Bearer ') ? `Bearer ${token.replace(/^Bearer\\s+/, '')}` : `Token ${token}`)"

patched = 0
for fname in ("netbox.ts", "connection-check.ts"):
    path = root / fname
    if not path.exists():
        continue
    text = path.read_text(encoding="utf-8")
    if "`Token ${token}`" in text:
        path.write_text(text.replace("`Token ${token}`", expr), encoding="utf-8")
        patched += 1

app_ts = root / "app.ts"
if app_ts.exists():
    app_text = app_ts.read_text(encoding="utf-8")
    changed = False
    if "upgradeInsecureRequests: null" not in app_text and "defaultSrc: [\"'self'\"]," in app_text:
        app_text = app_text.replace(
            "defaultSrc: [\"'self'\"],",
            "defaultSrc: [\"'self'\"],\n        upgradeInsecureRequests: null,",
            1,
        )
        changed = True
    if "strictTransportSecurity: false" not in app_text and "crossOriginEmbedderPolicy: false," in app_text:
        app_text = app_text.replace(
            "crossOriginEmbedderPolicy: false,",
            "crossOriginEmbedderPolicy: false,\n    crossOriginOpenerPolicy: false,\n    originAgentCluster: false,\n    strictTransportSecurity: false,",
            1,
        )
        changed = True
    if changed:
        app_ts.write_text(app_text, encoding="utf-8")
        patched += 1

print(f"   Applied NetBox v4.7 Bearer auth + LAN HTTP CSP fixes across {patched} file(s).")
PY
}

sync_net3d_env() {
  local nb_url nb_token
  nb_url="$(read_env_var NETBOX_URL)"
  nb_token="$(read_env_var NETBOX_TOKEN)"
  nb_token="${nb_token#Bearer }"
  nb_token="${nb_token# }"

  if [[ -z "${nb_url}" || -z "${nb_token}" || "${nb_token}" == *"replace_with"* ]]; then
    echo "[FAIL] NETBOX_URL or NETBOX_TOKEN is missing/placeholder in ${REPO_ROOT}/.env" >&2
    exit 1
  fi

  # If NETBOX_URL points to localhost, rewrite to host IP so the net3d container reaches NetBox
  if [[ "${nb_url}" == *"localhost"* || "${nb_url}" == *"127.0.0.1"* ]]; then
    local host_ip
    host_ip="$(hostname -I | awk '{print $1}')"
    nb_url="http://${host_ip}:8000"
  fi

  cat > "${NET3D_DIR}/.env" << EOF
NET3D_PORT=${NET3D_PORT}
NETBOX_URL=${nb_url%/}
NETBOX_TOKEN=${nb_token}
NETBOX_TLS_VERIFY=false
PREWARM=1
EOF
  chmod 600 "${NET3D_DIR}/.env"
}

geocode_tel_aviv_site() {
  # net3d auto-fits its world map to geocoded NetBox Sites. Set Tel Aviv's
  # latitude/longitude idempotently if unset (leaves create_hierarchy.py untouched).
  local py_bin="python3"
  if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    py_bin="${REPO_ROOT}/.venv/bin/python"
  fi

  "${py_bin}" - "${REPO_ROOT}" << 'PY'
import os
import pathlib
import sys
import pynetbox
from dotenv import load_dotenv

repo = pathlib.Path(sys.argv[1])
load_dotenv(repo / ".env")
url = os.getenv("NETBOX_URL", "").rstrip("/")
token = os.getenv("NETBOX_TOKEN", "").strip().removeprefix("Bearer ").strip()
verify = os.getenv("NETBOX_SSL_VERIFY", "false").lower() == "true"

nb = pynetbox.api(url, token=token)
nb.http_session.verify = verify
site = nb.dcim.sites.get(slug="tel-aviv") or nb.dcim.sites.get(name="Tel Aviv")
if site is None:
    print("   [WARN] Site 'Tel Aviv' not found in NetBox yet; skipping GPS coordinates.")
    sys.exit(0)

lat, lon = 32.0853, 34.7818
cur_lat = float(site.latitude) if site.latitude is not None else None
cur_lon = float(site.longitude) if site.longitude is not None else None
if cur_lat != lat or cur_lon != lon:
    site.update({"latitude": lat, "longitude": lon})
    print(f"   Set GPS coordinates on Site '{site.name}' -> ({lat}, {lon})")
else:
    print(f"   Site '{site.name}' already geocoded at ({lat}, {lon})")
PY
}

install() {
  if [[ ! -d "${NET3D_DIR}" ]]; then
    echo ">> Cloning net3d into ${NET3D_DIR} (git-ignored)"
    git clone --depth 1 "${NET3D_REPO}" "${NET3D_DIR}"
  else
    echo ">> Already cloned: ${NET3D_DIR}"
  fi

  echo ">> Enabling NetBox v4.7 API Token v2 (Bearer nbt_...) support"
  patch_net3d_for_lab

  echo ">> Writing ${NET3D_DIR}/.env from repo .env (port ${NET3D_PORT})"
  sync_net3d_env

  echo ">> Ensuring Site 'Tel Aviv' has GPS coordinates for net3d's world map"
  geocode_tel_aviv_site

  echo ">> Done. Next: ./docker/net3d.sh up"
}

up() {
  need_install
  sync_net3d_env
  patch_net3d_for_lab
  geocode_tel_aviv_site
  echo ">> Building and starting net3d on port ${NET3D_PORT} (first build takes ~1-2 min)"
  compose up -d --build
  compose ps
  echo ""
  echo ">> net3d 3D Data Center Viewer is up: http://$(hostname -I | awk '{print $1}'):${NET3D_PORT}"
}

case "${1:-}" in
  install) install ;;
  up)      up ;;
  down)    need_install; compose down ;;
  status)  need_install; compose ps ;;
  logs)    need_install; compose logs -f --tail 100 ;;
  *)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
