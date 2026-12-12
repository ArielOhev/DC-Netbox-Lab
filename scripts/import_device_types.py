#!/usr/bin/env python3
"""Stage 3: import every vendored DeviceType YAML, with its components.

Reads every YAML file under data/device-types/device-types/ (a hand-picked
subset of netbox-community/devicetype-library) and creates the matching
Manufacturer, DeviceType, and component templates (console ports, power
ports, power outlets, interfaces, module bays) in NetBox. This brings in
every vendored model - it does not create any actual Device.

Usage (from the repo root, with the venv active):
    python scripts/import_device_types.py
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
DEVICE_TYPES_DIR = REPO_ROOT / "data" / "device-types" / "device-types"

# Top-level DeviceType fields read straight from the YAML, if present.
DEVICE_TYPE_FIELDS = (
    "part_number",
    "u_height",
    "is_full_depth",
    "airflow",
    "weight",
    "weight_unit",
    "comments",
    "description",
)

# Each vendored YAML's component list -> (pynetbox endpoint, fields to copy as-is).
# power-outlets also gets its power_port resolved by name (handled separately).
COMPONENT_ENDPOINTS = {
    "console-ports": ("console_port_templates", ("name", "type")),
    "power-ports": (
        "power_port_templates",
        ("name", "type", "maximum_draw", "allocated_draw"),
    ),
    "power-outlets": ("power_outlet_templates", ("name", "type", "feed_leg")),
    "interfaces": ("interface_templates", ("name", "type", "mgmt_only")),
    "module-bays": ("module_bay_templates", ("name", "label", "position")),
}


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
    field to the plain value we compare against."""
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
    slug = name.lower().replace(" ", "-")
    manufacturer = nb.dcim.manufacturers.get(slug=slug)
    if manufacturer is None:
        manufacturer = nb.dcim.manufacturers.create(name=name, slug=slug)
        counters.created += 1
    else:
        update_if_changed(manufacturer, {"name": name}, counters)
    return manufacturer


def ensure_device_type(
    nb: pynetbox.api, spec: dict[str, Any], manufacturer: Record, counters: Counters
) -> Record:
    """Get or create the DeviceType described by `spec`, under `manufacturer`."""
    fields = {key: spec[key] for key in DEVICE_TYPE_FIELDS if key in spec}
    # NetBox strips a trailing newline from text fields on save; match that here
    # so a value that only differs by trailing whitespace doesn't look changed.
    if "comments" in fields:
        fields["comments"] = fields["comments"].rstrip("\n")
    fields["model"] = spec["model"]
    fields["manufacturer"] = manufacturer.id

    device_type = nb.dcim.device_types.get(slug=spec["slug"])
    if device_type is None:
        device_type = nb.dcim.device_types.create(slug=spec["slug"], **fields)
        counters.created += 1
        print(f"  created DeviceType {spec['manufacturer']} {spec['model']}")
    else:
        update_if_changed(device_type, fields, counters)
    return device_type


def ensure_component(
    endpoint: Any, device_type: Record, fields: dict[str, Any], counters: Counters
) -> Record:
    """Get or create one component template on `device_type`."""
    component = endpoint.get(device_type_id=device_type.id, name=fields["name"])
    payload = {**fields, "device_type": device_type.id}
    if component is None:
        component = endpoint.create(**payload)
        counters.created += 1
    else:
        update_if_changed(component, payload, counters)
    return component


def sync_components(
    nb: pynetbox.api, device_type: Record, spec: dict[str, Any], counters: Counters
) -> None:
    """Create/reconcile every component template this device type's YAML lists."""
    power_ports: dict[str, Record] = {}

    for key, (endpoint_name, fields_to_copy) in COMPONENT_ENDPOINTS.items():
        endpoint = getattr(nb.dcim, endpoint_name)
        for item in spec.get(key, []):
            fields = {field: item[field] for field in fields_to_copy if field in item}
            if key == "power-outlets" and "power_port" in item:
                power_port = power_ports.get(item["power_port"])
                if power_port is None:
                    fail(
                        f"{spec['slug']}: power-outlet {item['name']!r} references "
                        f"unknown power-port {item['power_port']!r}"
                    )
                fields["power_port"] = power_port.id
            component = ensure_component(endpoint, device_type, fields, counters)
            if key == "power-ports":
                power_ports[component.name] = component


def main() -> None:
    """Import every vendored device-type YAML, with its components."""
    if not DEVICE_TYPES_DIR.exists():
        fail(f"{DEVICE_TYPES_DIR} not found.")

    nb = connect()
    manufacturer_counters = Counters()
    device_type_counters = Counters()
    component_counters = Counters()

    try:
        for yaml_path in sorted(DEVICE_TYPES_DIR.glob("*/*.y*ml")):
            spec = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
            manufacturer = ensure_manufacturer(
                nb, spec["manufacturer"], manufacturer_counters
            )
            device_type = ensure_device_type(
                nb, spec, manufacturer, device_type_counters
            )
            sync_components(nb, device_type, spec, component_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    manufacturer_counters.report("Manufacturer")
    device_type_counters.report("DeviceType")
    component_counters.report("Component")


if __name__ == "__main__":
    main()
