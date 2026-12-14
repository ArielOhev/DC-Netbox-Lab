#!/usr/bin/env python3
"""Stage 6: retroactively create missing components on existing Devices
from their DeviceType's templates.

NetBox only auto-creates a Device's components from its DeviceType's
templates at Device-creation time. When a DeviceType's templates are added
or changed afterward, existing Devices don't pick up the change
automatically - this script catches them up, in two independent passes:

1. Front/rear ports on ODF Devices (the 16 Fibernet ODFs), across a few
   passes of fixing their front/rear port modeling.
2. Power ports (PSU1/PSU2, or a UPS/Busway/PDU's "Input") on Access
   Switch, Core Switch, Rack Server, Blade Chassis, KVM Switch, KVM
   Console and Power (UPS-A/UPS-B, Busway-A/Busway-B, the 32 Rack PDUs)
   Devices, after PR #29 added their vendored DeviceTypes' missing
   power-port templates. Also reconciles an *existing* PowerPort's
   type/maximum_draw/allocated_draw against its DeviceType's template,
   since NetBox never pushes a later template edit onto Devices created
   before it, or a later device_type swap (e.g. a UPS model upgrade).

Every other role is left untouched by either pass.

For each in-scope Device:
- Gets its DeviceType's RearPortTemplates, and get-or-creates a matching
  RearPort (same name/type/positions) on the Device (pass 1 only).
- Gets its DeviceType's FrontPortTemplates, and get-or-creates a matching
  FrontPort (same name/type), with its rear_ports mapping translated from
  the template's RearPortTemplate reference to the real RearPort just
  created/found on this Device (pass 1 only).
- Gets its DeviceType's PowerPortTemplates, and get-or-creates a matching
  PowerPort (same name/type/maximum_draw/allocated_draw) on the Device -
  or, if one already exists by that name, updates whichever of those
  fields drifted from the template (pass 2 only).

Idempotent: an existing component already matching its template is left
untouched and counted unchanged.

Usage (from the repo root, with the venv active):
    python scripts/sync_device_components.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pynetbox
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
ODF_ROLE_SLUG = "odf"
POWER_PORT_ROLE_SLUGS = (
    "access-switch",
    "core-switch",
    "rack-server",
    "blade-chassis",
    "kvm-switch",
    "kvm-console",
    "power",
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
            f"{label}: {self.created} created, {self.updated} updated, "
            f"{self.unchanged} unchanged."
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


def update_if_changed(record: Record, fields: dict[str, Any], counters: Counters) -> None:
    """Update a record's fields that drifted from `fields`, else count it unchanged."""
    changed = {key: value for key, value in fields.items() if current_value(record, key) != value}
    if changed:
        record.update(changed)
        counters.updated += 1
    else:
        counters.unchanged += 1


def sync_rear_ports(
    nb: pynetbox.api, device: Record, device_type_id: int, counters: Counters
) -> dict[int, Record]:
    """Get or create every RearPort on `device` from its DeviceType's
    RearPortTemplates. Returns a map of RearPortTemplate id -> the real
    RearPort Record on this Device, for front-port linking."""
    templates = nb.dcim.rear_port_templates.filter(device_type_id=device_type_id)
    template_to_real: dict[int, Record] = {}

    for template in templates:
        rear_port = nb.dcim.rear_ports.get(device_id=device.id, name=template.name)
        if rear_port is None:
            rear_port = nb.dcim.rear_ports.create(
                device=device.id,
                name=template.name,
                type=template.type.value,
                positions=template.positions,
            )
            counters.created += 1
            print(f"  created RearPort {device.name}/{template.name}")
        else:
            counters.unchanged += 1
        template_to_real[template.id] = rear_port

    return template_to_real


def sync_front_ports(
    nb: pynetbox.api,
    device: Record,
    device_type_id: int,
    rear_port_map: dict[int, Record],
    counters: Counters,
) -> None:
    """Get or create every FrontPort on `device` from its DeviceType's
    FrontPortTemplates, linking each to the real RearPort via `rear_port_map`."""
    templates = nb.dcim.front_port_templates.filter(device_type_id=device_type_id)

    for template in templates:
        front_port = nb.dcim.front_ports.get(device_id=device.id, name=template.name)
        if front_port is not None:
            counters.unchanged += 1
            continue

        mapping: list[dict[str, Any]] = []
        for link in template.rear_ports or []:
            rear_port = rear_port_map.get(link.rear_port)
            if rear_port is None:
                fail(
                    f"{device.name}/{template.name}: its template's rear_port "
                    f"template id {link.rear_port} wasn't found among "
                    f"{device.name}'s synced RearPorts - sync_rear_ports must "
                    "run first"
                )
            mapping.append(
                {
                    "rear_port": rear_port.id,
                    "rear_port_position": link.rear_port_position,
                    "position": link.position,
                }
            )

        nb.dcim.front_ports.create(
            device=device.id,
            name=template.name,
            type=template.type.value,
            rear_ports=mapping,
        )
        counters.created += 1
        print(f"  created FrontPort {device.name}/{template.name}")


def sync_power_ports(
    nb: pynetbox.api, device: Record, device_type_id: int, counters: Counters
) -> None:
    """Get or create every PowerPort on `device` from its DeviceType's
    PowerPortTemplates, reconciling an existing one's type/maximum_draw/
    allocated_draw against the template if they've drifted."""
    templates = nb.dcim.power_port_templates.filter(device_type_id=device_type_id)

    for template in templates:
        fields: dict[str, Any] = {
            "type": template.type.value if template.type else None,
            "maximum_draw": template.maximum_draw,
            "allocated_draw": template.allocated_draw,
        }
        power_port = nb.dcim.power_ports.get(device_id=device.id, name=template.name)
        if power_port is None:
            nb.dcim.power_ports.create(device=device.id, name=template.name, **fields)
            counters.created += 1
            print(f"  created PowerPort {device.name}/{template.name}")
        else:
            update_if_changed(power_port, fields, counters)


def devices_for_roles(nb: pynetbox.api, role_slugs: tuple[str, ...]) -> list[Record]:
    """Return every Device whose role slug is one of `role_slugs`."""
    devices: list[Record] = []
    for role_slug in role_slugs:
        role = nb.dcim.device_roles.get(slug=role_slug)
        if role is None:
            fail(f"DeviceRole slug={role_slug!r} not found")
        devices.extend(nb.dcim.devices.filter(role_id=role.id))
    return devices


def main() -> None:
    """Sync front/rear ports on ODF Devices and power ports on the 6
    server/switch roles plus the Power role, each from their DeviceType's
    templates."""
    nb = connect()
    rear_counters = Counters()
    front_counters = Counters()
    power_port_counters = Counters()

    odf_role = nb.dcim.device_roles.get(slug=ODF_ROLE_SLUG)
    if odf_role is None:
        fail(f"DeviceRole slug={ODF_ROLE_SLUG!r} not found")

    odf_devices = list(nb.dcim.devices.filter(role_id=odf_role.id))
    if not odf_devices:
        fail(f"no Devices found with role {ODF_ROLE_SLUG!r}")

    for device in odf_devices:
        rear_port_map = sync_rear_ports(nb, device, device.device_type.id, rear_counters)
        sync_front_ports(nb, device, device.device_type.id, rear_port_map, front_counters)

    power_port_devices = devices_for_roles(nb, POWER_PORT_ROLE_SLUGS)
    if not power_port_devices:
        fail(f"no Devices found with roles {POWER_PORT_ROLE_SLUGS!r}")

    for device in power_port_devices:
        sync_power_ports(nb, device, device.device_type.id, power_port_counters)

    rear_counters.report("RearPort")
    front_counters.report("FrontPort")
    power_port_counters.report("PowerPort")


if __name__ == "__main__":
    main()
