#!/usr/bin/env python3
"""Stage 3: import APC rack types and assign each of the 16 racks its model.

Reads the APC RackType YAML files vendored under data/device-types/rack-types/
(from netbox-community/devicetype-library) and data/rack_types.yml for which
model each rack gets, then creates whatever is missing in NetBox and
reconciles each rack's rack_type field. Safe to run more than once.

Usage (from the repo root, with the venv active):
    python scripts/assign_rack_types.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pynetbox
import yaml
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
RACK_TYPES_DIR = REPO_ROOT / "data" / "device-types" / "rack-types"
RACK_TYPES_CONFIG = REPO_ROOT / "data" / "rack_types.yml"

# Fields read straight from each rack-type YAML and passed to NetBox as-is.
RACK_TYPE_FIELDS = (
    "model",
    "slug",
    "description",
    "form_factor",
    "width",
    "u_height",
    "starting_unit",
    "desc_units",
    "outer_width",
    "outer_height",
    "outer_depth",
    "outer_unit",
    "weight",
    "max_weight",
    "weight_unit",
    "mounting_depth",
    "comments",
)


class Counters:
    """Tallies how many objects were created, updated or left unchanged."""

    def __init__(self) -> None:
        """Start every counter at zero."""
        self.created = 0
        self.updated = 0
        self.unchanged = 0

    def report(self, label: str) -> None:
        """Print the label and its created/updated/unchanged summary."""
        print(
            f"{label}: {self.created} created, {self.updated} updated, {self.unchanged} unchanged."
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


def current_value(record: Record, key: str) -> Any:
    """Return `record`'s value for `key`, resolving a related object or choice
    field (e.g. a foreign key or `weight_unit`) to the plain value we compare
    against."""
    value = getattr(record, key)
    if isinstance(value, Record):
        return value.id if hasattr(value, "id") else value.value
    return value


def update_if_changed(
    record: Record, fields: dict[str, Any], counters: Counters
) -> None:
    """Update a record's fields that drifted from `fields`, else count it unchanged."""
    changed = {
        key: value
        for key, value in fields.items()
        if current_value(record, key) != value
    }
    if changed:
        record.update(changed)
        counters.updated += 1
    else:
        counters.unchanged += 1


def ensure_manufacturer(nb: pynetbox.api, name: str, counters: Counters) -> Record:
    """Get or create the Manufacturer named `name`."""
    manufacturer = nb.dcim.manufacturers.get(slug=name.lower())
    if manufacturer is None:
        manufacturer = nb.dcim.manufacturers.create(name=name, slug=name.lower())
        counters.created += 1
        print(f"  created Manufacturer {name}")
    else:
        update_if_changed(manufacturer, {"name": name}, counters)
    return manufacturer


def ensure_rack_type(
    nb: pynetbox.api, spec: dict[str, Any], manufacturer: Record, counters: Counters
) -> Record:
    """Get or create the RackType described by `spec`, under `manufacturer`."""
    fields = {key: spec[key] for key in RACK_TYPE_FIELDS if key in spec}
    fields["manufacturer"] = manufacturer.id
    rack_type = nb.dcim.rack_types.get(slug=spec["slug"])
    if rack_type is None:
        rack_type = nb.dcim.rack_types.create(**fields)
        counters.created += 1
        print(f"  created RackType {spec['model']} ({spec['slug']})")
    else:
        update_if_changed(rack_type, fields, counters)
    return rack_type


def import_rack_types(nb: pynetbox.api) -> dict[str, Record]:
    """Import every rack-type YAML under RACK_TYPES_DIR; return slug -> RackType."""
    manufacturer_counters = Counters()
    rack_type_counters = Counters()
    rack_types: dict[str, Record] = {}

    for yaml_path in sorted(RACK_TYPES_DIR.glob("*/*.y*ml")):
        spec = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        manufacturer = ensure_manufacturer(
            nb, spec["manufacturer"], manufacturer_counters
        )
        rack_type = ensure_rack_type(nb, spec, manufacturer, rack_type_counters)
        rack_types[spec["slug"]] = rack_type

    manufacturer_counters.report("Manufacturer")
    rack_type_counters.report("RackType")
    return rack_types


def assign_rack_types(nb: pynetbox.api, rack_types: dict[str, Record]) -> None:
    """Set each Stage 2 rack's rack_type field per data/rack_types.yml."""
    config = yaml.safe_load(RACK_TYPES_CONFIG.read_text(encoding="utf-8"))
    default_slug = config["default_rack_type"]
    overrides = config["rack_type_overrides"]

    counters = Counters()
    for rack in nb.dcim.racks.all():
        slug = overrides.get(rack.name, default_slug)
        rack_type = rack_types.get(slug)
        if rack_type is None:
            fail(f"rack_types.yml references unknown rack type slug {slug!r}")
        update_if_changed(rack, {"rack_type": rack_type.id}, counters)
    counters.report("Rack")


def main() -> None:
    """Import the vendored APC rack types and assign them to all 16 racks."""
    if not RACK_TYPES_DIR.exists():
        fail(f"{RACK_TYPES_DIR} not found.")
    if not RACK_TYPES_CONFIG.exists():
        fail(f"{RACK_TYPES_CONFIG} not found.")

    nb = connect()
    try:
        rack_types = import_rack_types(nb)
        assign_rack_types(nb, rack_types)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")


if __name__ == "__main__":
    main()
