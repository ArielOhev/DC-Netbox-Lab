#!/usr/bin/env bash
# Stage 5: export NETBOX_API/NETBOX_TOKEN/NETBOX_SSL_VERIFY from .env, for
# Ansible's netbox.netbox collection. nb_inventory reads NETBOX_API and
# NETBOX_TOKEN straight from the environment (there's no "url:"/"token:"
# key in inventory/netbox.yml); NETBOX_SSL_VERIFY feeds that file's
# validate_certs.
#
# Usage (from the repo root, with the venv active) - source it, don't run it:
#   source scripts/load_env.sh

if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    echo "[FAIL] source this script, don't run it: 'source scripts/load_env.sh'" >&2
    exit 1
fi

_load_env_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
_load_env_file="${_load_env_repo_root}/.env"

if [ ! -f "${_load_env_file}" ]; then
    echo "[FAIL] ${_load_env_file} not found. Run: cp .env.example .env   and put your token in it." >&2
    unset _load_env_repo_root _load_env_file
    return 1
fi

NETBOX_API="$(grep -E '^NETBOX_URL=' "${_load_env_file}" | cut -d= -f2- | tr -d '"'"'"'')"
export NETBOX_API

NETBOX_TOKEN="$(grep -E '^NETBOX_TOKEN=' "${_load_env_file}" | cut -d= -f2- | tr -d '"'"'"'')"
NETBOX_TOKEN="${NETBOX_TOKEN#Bearer }"
NETBOX_TOKEN="${NETBOX_TOKEN# }"
export NETBOX_TOKEN

NETBOX_SSL_VERIFY="$(grep -E '^NETBOX_SSL_VERIFY=' "${_load_env_file}" | cut -d= -f2- | tr -d '"'"'"'')"
NETBOX_SSL_VERIFY="${NETBOX_SSL_VERIFY:-false}"
export NETBOX_SSL_VERIFY

# Stage 6: optional SSH credentials for live EVE-NG switches (Switch_Test)
_load_env_sw_user="$(grep -E '^SWITCH_USERNAME=' "${_load_env_file}" | cut -d= -f2- | tr -d '"'"'"'' || true)"
if [ -n "${_load_env_sw_user}" ]; then
    SWITCH_USERNAME="${_load_env_sw_user}"
    export SWITCH_USERNAME
fi

_load_env_sw_pass="$(grep -E '^SWITCH_PASSWORD=' "${_load_env_file}" | cut -d= -f2- | tr -d '"'"'"'' || true)"
if [ -n "${_load_env_sw_pass}" ]; then
    SWITCH_PASSWORD="${_load_env_sw_pass}"
    export SWITCH_PASSWORD
fi

echo "Loaded NETBOX_API=${NETBOX_API} (NETBOX_TOKEN and NETBOX_SSL_VERIFY set, not printed)"

unset _load_env_repo_root _load_env_file _load_env_sw_user _load_env_sw_pass
