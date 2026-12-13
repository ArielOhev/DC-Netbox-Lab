#!/usr/bin/env python3
"""Stage 3: create the lab's DeviceRoles, and retire the old "Server" one.

Idempotently creates (or reconciles name/color on) the 9 DeviceRoles this lab
actually uses, and deletes the old "Server" DeviceRole (slug "server") if
it's still there - it's been superseded by the more specific roles below.
The pre-existing "Network" DeviceRole (slug "network") is left untouched.

Usage (from the repo root, with the venv active):
    python scripts/create_device_roles.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pynetbox
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent

# slug -> (name, color)
DEVICE_ROLES = {
    "access-switch": ("Access Switch", "2196f3"),
    "core-switch": ("Core Switch", "1565c0"),
    "blade-chassis": ("Blade Chassis", "2e7d32"),
    "blade": ("Blade", "66bb6a"),
    "rack-server": ("Rack Server", "43a047"),
    "patch-panel": ("Patch Panel", "fbc02d"),
    "odf": ("ODF", "fb8c00"),
    "kvm-console": ("KVM Console", "9e9e9e"),
    "kvm-switch": ("KVM Switch", "616161"),
}

# DeviceRole slugs retired by this script. "network" is never touched.
RETIRED_ROLE_SLUGS = ("server",)


class Counters:
    """Tallies how many objects were created, updated, left unchanged or deleted."""

    def __init__(self) -> None:
        """Start every counter at zero."""
        self.created = 0
        self.updated = 0
        self.unchanged = 0
        self.deleted = 0

    def report(self, label: str) -> None:
        """Print the label and its created/updated/unchanged/deleted summary."""
        print(
            f"{label}: {self.created} created, {self.updated} updated, "
            f"{self.unchanged} unchanged, {self.deleted} deleted."
        )


def fail(message: str) -> None:
    """Print a one-line failure reason and exit non-zero."""
    print(f"[FAIL] {message}")
    sys.exit(1)


def connect() -> pynetbox.api:
    """Build a pynetbox client from the token and URL in .env."""
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        fail(".env not found. Run: cp .env.example .env   and put your token in it.")
    load_dotenv(env_file)

    url = os.getenv("NETBOX_URL", "").rstrip("/")
    token = os.getenv("NETBOX_TOKEN", "").strip().removeprefix("Bearer ").strip()
    verify = os.getenv("NETBOX_SSL_VERIFY", "false").lower() == "true"

    if not url:
        fail("NETBOX_URL is empty in .env")
    if not token or "replace_with" in token:
        fail("NETBOX_TOKEN in .env is still the placeholder.")

    nb = pynetbox.api(url, token=token)
    nb.http_session.verify = verify
    return nb


def ensure_device_role(
    nb: pynetbox.api, slug: str, name: str, color: str, counters: Counters
) -> Record:
    """Get or create the DeviceRole `slug`, reconciling its name/color."""
    role = nb.dcim.device_roles.get(slug=slug)
    fields = {"name": name, "color": color}
    if role is None:
        role = nb.dcim.device_roles.create(slug=slug, **fields)
        counters.created += 1
        print(f"  created DeviceRole {name}")
    else:
        changed = {
            key: value for key, value in fields.items() if getattr(role, key) != value
        }
        if changed:
            role.update(changed)
            counters.updated += 1
            print(f"  updated DeviceRole {name}")
        else:
            counters.unchanged += 1
    return role


def retire_device_role(nb: pynetbox.api, slug: str, counters: Counters) -> None:
    """Delete the DeviceRole `slug` if it exists; no-op if it's already gone."""
    role = nb.dcim.device_roles.get(slug=slug)
    if role is None:
        return
    role.delete()
    counters.deleted += 1
    print(f"  deleted DeviceRole {role.name}")


def main() -> None:
    """Create/reconcile the 9 DeviceRoles and retire the old "Server" role."""
    nb = connect()
    role_counters = Counters()

    try:
        for slug, (name, color) in DEVICE_ROLES.items():
            ensure_device_role(nb, slug, name, color, role_counters)
        for slug in RETIRED_ROLE_SLUGS:
            retire_device_role(nb, slug, role_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    role_counters.report("DeviceRole")


if __name__ == "__main__":
    main()
