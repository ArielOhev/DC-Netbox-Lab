#!/usr/bin/env bash
# Stage 6: run the NetBox Discovery (Orb Agent) container against the lab range.
#
# By default, starts orb-agent in the foreground, waits for both one-shot
# policies (`dc1_lab_range` network_discovery + `dc1_switch_test`
# device_discovery) to finish ingesting into Diode, and stops the container
# cleanly so a single command completes a full scan cycle.
#
# Usage (from the repo root):
#   ./discovery/run_orb.sh           # run one full scan cycle and exit cleanly
#   ./discovery/run_orb.sh --follow  # keep orb-agent running until Ctrl+C
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${REPO_ROOT}/.env"
ORB_IMAGE="${ORB_IMAGE:-netboxlabs/orb-agent:latest}"
CONTAINER_NAME="dc1-orb-agent-scan"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "[FAIL] ${ENV_FILE} not found. Copy .env.example to .env and fill in DIODE_CLIENT_ID/SECRET and SWITCH_PASSWORD." >&2
  exit 1
fi

for required_var in DIODE_CLIENT_ID DIODE_CLIENT_SECRET SWITCH_USERNAME SWITCH_PASSWORD; do
  val="$(grep -E "^${required_var}=" "${ENV_FILE}" | cut -d= -f2- | tr -d '"'"'"'' || true)"
  if [[ -z "${val}" || "${val}" == *"replace_with"* ]]; then
    echo "[FAIL] ${required_var} is missing or still a placeholder in ${ENV_FILE}" >&2
    exit 1
  fi
done

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

"${DOCKER[@]}" rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true

if [[ "${1:-}" == "--follow" ]]; then
  echo ">> Running ${ORB_IMAGE} interactively (Ctrl+C to stop)"
  exec "${DOCKER[@]}" run --rm --net=host \
    --name "${CONTAINER_NAME}" \
    -v "${SCRIPT_DIR}:/opt/orb:ro" \
    --env-file "${ENV_FILE}" \
    "${ORB_IMAGE}" run -c /opt/orb/agent.yaml
fi

echo ">> Starting one-shot discovery scan (${ORB_IMAGE})"
"${DOCKER[@]}" run -d --net=host \
  --name "${CONTAINER_NAME}" \
  -v "${SCRIPT_DIR}:/opt/orb:ro" \
  --env-file "${ENV_FILE}" \
  "${ORB_IMAGE}" run -c /opt/orb/agent.yaml >/dev/null

cleanup() {
  "${DOCKER[@]}" rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Poll container logs (up to 120s) until both network_discovery and
# device_discovery report completion.
net_done=0
dev_done=0
for _ in $(seq 1 60); do
  logs="$("${DOCKER[@]}" logs "${CONTAINER_NAME}" 2>&1 || true)"
  if grep -qE '"backend":"network_discovery".*(discovery complete|policy run finished|finished)' <<<"${logs}"; then
    net_done=1
  fi
  if grep -qE 'Policy dc1_switch_test.*executed successfully' <<<"${logs}"; then
    dev_done=1
  fi
  if [[ "${net_done}" -eq 1 && "${dev_done}" -eq 1 ]]; then
    break
  fi
  sleep 2
done

"${DOCKER[@]}" logs "${CONTAINER_NAME}"
"${DOCKER[@]}" stop -t 10 "${CONTAINER_NAME}" >/dev/null 2>&1 || true

if [[ "${net_done}" -ne 1 || "${dev_done}" -ne 1 ]]; then
  echo "[FAIL] Timed out waiting for both discovery policies to complete (network=${net_done}, device=${dev_done})." >&2
  exit 1
fi

echo ""
echo "[OK]   Orb Agent finished both Network Discovery (192.168.1.80-99) and Device Discovery (192.168.1.99)."
