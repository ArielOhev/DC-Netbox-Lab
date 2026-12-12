#!/usr/bin/env python3
"""Stage 1 smoke test: check that NetBox is reachable and the API token works.

Reads NETBOX_URL, NETBOX_TOKEN and NETBOX_SSL_VERIFY from .env in the repo root.

Usage (from the repo root, with the venv active):
    python scripts/check_netbox.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pynetbox
import requests
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent


def fail(message: str) -> None:
    print(f"[FAIL] {message}")
    sys.exit(1)


def main() -> None:
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        fail(".env not found. Run: cp .env.example .env   and put your token in it.")
    load_dotenv(env_file)

    url = os.getenv("NETBOX_URL", "").rstrip("/")
    # NetBox's "Copy" button copies "Bearer nbt_...": accept the token with or without it
    token = os.getenv("NETBOX_TOKEN", "").strip().removeprefix("Bearer ").strip()
    verify = os.getenv("NETBOX_SSL_VERIFY", "false").lower() == "true"

    if not url:
        fail("NETBOX_URL is empty in .env")
    if not token or "replace_with" in token:
        fail("NETBOX_TOKEN in .env is still the placeholder. Paste the token you created in NetBox.")
    if not token.startswith("nbt_"):
        print("[WARN] Token does not start with 'nbt_'. This lab expects an API token v2.")

    # 1. Is NetBox up? (the login page needs no token)
    try:
        requests.get(f"{url}/login/", timeout=10, verify=verify).raise_for_status()
    except requests.RequestException as exc:
        fail(f"Cannot reach NetBox at {url}: {exc}")
    print(f"[OK]   NetBox is reachable at {url}")

    # 2. Does the token work? (every API call below needs a valid token)
    nb = pynetbox.api(url, token=token)
    nb.http_session.verify = verify
    try:
        status = nb.status()
        sites = nb.dcim.sites.count()
    except pynetbox.RequestError as exc:
        if exc.req.status_code == 403:
            fail("NetBox rejected the token (403). Check NETBOX_TOKEN in .env.")
        fail(f"API error: {exc}")
    except requests.RequestException as exc:
        fail(f"API request failed: {exc}")

    print(f"[OK]   API token is valid (pynetbox {pynetbox.__version__})")
    print(f"       NetBox version : {status.get('netbox-version')}")
    print(f"       Workers running: {status.get('rq-workers-running')}")
    print(f"       Sites in NetBox: {sites}")
    print("\nStage 1 check passed.")


if __name__ == "__main__":
    main()
