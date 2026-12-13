#!/usr/bin/env python3
"""Stage 3: import every vendored DeviceType and ModuleType YAML, with their
components.

Reads every YAML file under data/device-types/device-types/ and
data/device-types/module-types/ (a hand-picked subset of
netbox-community/devicetype-library) and creates the matching Manufacturer,
DeviceType/ModuleType, and component templates (console ports, power ports,
power outlets, interfaces, module bays, device bays) in NetBox. This brings
in every vendored model - it does not create any actual Device or Module.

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
MODULE_TYPES_DIR = REPO_ROOT / "data" / "device-types" / "module-types"

# Top-level DeviceType fields read straight from the YAML, if present.
DEVICE_TYPE_FIELDS = (
    "part_number",
    "u_height",
    "is_full_depth",
    "subdevice_role",
    "airflow",
    "weight",
    "weight_unit",
    "comments",
    "description",
)

# Top-level ModuleType fields read straight from the YAML, if present.
MODULE_TYPE_FIELDS = (
    "part_number",
    "weight",
    "weight_unit",
    "comments",
    "description",
)

# Each vendored YAML's component list -> (pynetbox endpoint, fields to copy as-is).
# power-outlets also gets its power_port resolved by name, and front-ports its
# rear_port, both handled separately below. rear-ports must be synced before
# front-ports, since a front-port's rear_port is looked up by name among the
# rear-ports already created for this owner - dict order here is that order.
# device-bays and module-bays only ever appear on DeviceType YAMLs (a chassis
# holding child blades and/or swappable IO/PSU modules); ModuleType YAMLs only
# use the component keys above those two.
COMPONENT_ENDPOINTS = {
    "console-ports": ("console_port_templates", ("name", "type")),
    "power-ports": (
        "power_port_templates",
        ("name", "type", "maximum_draw", "allocated_draw"),
    ),
    "power-outlets": ("power_outlet_templates", ("name", "type", "feed_leg")),
    "interfaces": ("interface_templates", ("name", "type", "mgmt_only")),
    "rear-ports": (
        "rear_port_templates",
        ("name", "type", "positions", "color"),
    ),
    # front-ports' rear-port link isn't a plain field - see ensure_front_port.
    "front-ports": ("front_port_templates", ("name", "type", "color")),
    "module-bays": ("module_bay_templates", ("name", "label", "position")),
    "device-bays": ("device_bay_templates", ("name", "label")),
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
    endpoint: Any,
    owner_kind: str,
    owner: Record,
    fields: dict[str, Any],
    counters: Counters,
) -> Record:
    """Get or create one component template on `owner` (a DeviceType or ModuleType).

    `owner_kind` is "device_type" or "module_type" - it names both the filter
    used to look the component up and the field used to link it on create.
    """
    component = endpoint.get(**{f"{owner_kind}_id": owner.id}, name=fields["name"])
    payload = {**fields, owner_kind: owner.id}
    if component is None:
        component = endpoint.create(**payload)
        counters.created += 1
    else:
        update_if_changed(component, payload, counters)
    return component


def ensure_front_port(
    endpoint: Any,
    owner_kind: str,
    owner: Record,
    item: dict[str, Any],
    rear_port: Record,
    counters: Counters,
) -> Record:
    """Get or create one front-port template and its 1:1 rear-port mapping.

    Unlike every other component, FrontPortTemplate's rear-port link isn't a
    flat field: NetBox 4.x writes/reads it as `rear_ports`, a list of
    {rear_port, rear_port_position, position} mappings, to support a front
    port spanning several rear-port positions (e.g. a fiber trunk). We only
    ever write a single mapping here (position 1), matching every front-port
    YAML seen so far; the generic field-diff in update_if_changed can't compare
    that list meaningfully (it reads back as Records, not plain dicts), so the
    mapping is checked and updated by hand instead.
    """
    name = item["name"]
    rear_port_position = item.get("rear_port_position", 1)
    fields: dict[str, Any] = {"name": name, "type": item["type"], owner_kind: owner.id}
    if "color" in item:
        fields["color"] = item["color"]
    mapping = [
        {"rear_port": rear_port.id, "rear_port_position": rear_port_position, "position": 1}
    ]

    component = endpoint.get(**{f"{owner_kind}_id": owner.id}, name=name)
    if component is None:
        component = endpoint.create(**fields, rear_ports=mapping)
        counters.created += 1
        return component

    current_mapping = [
        (m.rear_port, m.rear_port_position) for m in (component.rear_ports or [])
    ]
    changed = {
        key: value for key, value in fields.items() if current_value(component, key) != value
    }
    if current_mapping != [(rear_port.id, rear_port_position)]:
        changed["rear_ports"] = mapping
    if changed:
        component.update(changed)
        counters.updated += 1
    else:
        counters.unchanged += 1
    return component


def sync_components(
    nb: pynetbox.api,
    owner_kind: str,
    owner: Record,
    spec: dict[str, Any],
    counters: Counters,
) -> None:
    """Create/reconcile every component template `owner`'s YAML spec lists."""
    power_ports: dict[str, Record] = {}
    rear_ports: dict[str, Record] = {}

    for key, (endpoint_name, fields_to_copy) in COMPONENT_ENDPOINTS.items():
        endpoint = getattr(nb.dcim, endpoint_name)
        for item in spec.get(key, []):
            if key == "front-ports" and "rear_port" in item:
                rear_port = rear_ports.get(item["rear_port"])
                if rear_port is None:
                    fail(
                        f"{spec.get('slug', spec['model'])}: front-port "
                        f"{item['name']!r} references unknown rear-port "
                        f"{item['rear_port']!r}"
                    )
                ensure_front_port(endpoint, owner_kind, owner, item, rear_port, counters)
                continue

            fields = {field: item[field] for field in fields_to_copy if field in item}
            if key == "power-outlets" and "power_port" in item:
                power_port = power_ports.get(item["power_port"])
                if power_port is None:
                    fail(
                        f"{spec.get('slug', spec['model'])}: power-outlet "
                        f"{item['name']!r} references unknown power-port "
                        f"{item['power_port']!r}"
                    )
                fields["power_port"] = power_port.id
            component = ensure_component(endpoint, owner_kind, owner, fields, counters)
            if key == "power-ports":
                power_ports[component.name] = component
            if key == "rear-ports":
                rear_ports[component.name] = component


def ensure_module_type(
    nb: pynetbox.api, spec: dict[str, Any], manufacturer: Record, counters: Counters
) -> Record:
    """Get or create the ModuleType described by `spec`, under `manufacturer`.

    Unlike DeviceType, ModuleType has no slug - it's looked up by manufacturer
    and model instead.
    """
    fields = {key: spec[key] for key in MODULE_TYPE_FIELDS if key in spec}
    if "comments" in fields:
        fields["comments"] = fields["comments"].rstrip("\n")
    fields["model"] = spec["model"]
    fields["manufacturer"] = manufacturer.id

    module_type = nb.dcim.module_types.get(
        manufacturer_id=manufacturer.id, model=spec["model"]
    )
    if module_type is None:
        module_type = nb.dcim.module_types.create(**fields)
        counters.created += 1
        print(f"  created ModuleType {spec['manufacturer']} {spec['model']}")
    else:
        update_if_changed(module_type, fields, counters)
    return module_type


def main() -> None:
    """Import every vendored device-type and module-type YAML, with components."""
    if not DEVICE_TYPES_DIR.exists():
        fail(f"{DEVICE_TYPES_DIR} not found.")

    nb = connect()
    manufacturer_counters = Counters()
    device_type_counters = Counters()
    module_type_counters = Counters()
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
            sync_components(nb, "device_type", device_type, spec, component_counters)

        if MODULE_TYPES_DIR.exists():
            for yaml_path in sorted(MODULE_TYPES_DIR.glob("*/*.y*ml")):
                spec = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
                manufacturer = ensure_manufacturer(
                    nb, spec["manufacturer"], manufacturer_counters
                )
                module_type = ensure_module_type(
                    nb, spec, manufacturer, module_type_counters
                )
                sync_components(
                    nb, "module_type", module_type, spec, component_counters
                )
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    manufacturer_counters.report("Manufacturer")
    device_type_counters.report("DeviceType")
    module_type_counters.report("ModuleType")
    component_counters.report("Component")


if __name__ == "__main__":
    main()
