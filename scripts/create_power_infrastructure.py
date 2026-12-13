#!/usr/bin/env python3
"""Stage 4: build the A/B power chain (UPS -> Busway -> Power Panel ->
Power Feed -> Rack PDU), per docs/design.md section 4.

Idempotently creates, for the whole site:

- One DeviceRole "Power" (for UPS, Busway and Rack PDU Devices).
- One custom field "fed_from" on PowerPanel (type object -> dcim.device),
  recording which Busway Device feeds a tap-off Panel - NetBox can't model
  a busway tap as a Cable, since a Cable needs a discrete terminable port
  on both ends and a tap isn't one.
- 2 UPS Devices (UPS-A, UPS-B) and 2 Busway Devices (Busway-A, Busway-B),
  all assigned to Location "Server-Room-01" with no Rack (site equipment).
- 2 Rack PDU Devices per rack (<rack>-left-PDU, <rack>-right-PDU), for all
  16 racks, assigned to that Rack.
- 2 PowerPanel objects per rack (<rack>-TAP-OFF-left/right, native
  dcim.PowerPanel, no DeviceType), in the rack's own Location, with
  fed_from set to Busway-A (left) or Busway-B (right).
- 1 PowerFeed per PowerPanel (<rack>-FEED-left/right): type primary,
  supply ac, phase three-phase, 400V, 32A, 80% max utilization.

No Cables are created here - UPS->Busway and Feed->PDU cabling is a
separate next step.

Usage (from the repo root, with the venv active):
    python scripts/create_power_infrastructure.py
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

POWER_ROLE_SLUG = "power"
FED_FROM_FIELD_NAME = "fed_from"
SERVER_ROOM_LOCATION_NAME = "Server-Room-01"
UPS_DEVICE_TYPE_SLUG = "apc-galaxy-vs-20kva"
BUSWAY_DEVICE_TYPE_SLUG = "starline-track-busway-400a"
PDU_DEVICE_TYPE_MODEL = "AP8886"
RACK_NAMES = [f"{row}{n:02d}" for row in ("A", "B") for n in range(1, 9)]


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


def ensure_power_role(nb: pynetbox.api, counters: Counters) -> Record:
    """Get or create the "Power" DeviceRole."""
    fields = {"name": "Power", "color": "f44336"}
    role = nb.dcim.device_roles.get(slug=POWER_ROLE_SLUG)
    if role is None:
        role = nb.dcim.device_roles.create(slug=POWER_ROLE_SLUG, **fields)
        counters.created += 1
        print("  created DeviceRole Power")
    else:
        update_if_changed(role, fields, counters)
    return role


def ensure_fed_from_custom_field(nb: pynetbox.api, counters: Counters) -> Record:
    """Get or create the "fed_from" custom field on PowerPanel, pointing at Device."""
    field = nb.extras.custom_fields.get(name=FED_FROM_FIELD_NAME)
    if field is None:
        field = nb.extras.custom_fields.create(
            name=FED_FROM_FIELD_NAME,
            label="Fed From",
            type="object",
            object_types=["dcim.powerpanel"],
            related_object_type="dcim.device",
            description=(
                "Which Busway Device feeds this tap-off Power Panel - not a "
                "Cable, since a busway tap isn't a discrete terminable port."
            ),
        )
        counters.created += 1
        print("  created custom field fed_from on PowerPanel")
    else:
        counters.unchanged += 1
    return field


def ensure_device(
    nb: pynetbox.api,
    name: str,
    device_type: Record,
    role: Record,
    site: Record,
    counters: Counters,
    *,
    location: Record | None = None,
    rack: Record | None = None,
) -> Record:
    """Get or create a Device, reconciling it if it exists. `location` is for
    unracked site equipment; `rack` is for a device assigned to a rack."""
    fields: dict[str, Any] = {
        "device_type": device_type.id,
        "role": role.id,
        "site": site.id,
        "status": "active",
    }
    if location is not None:
        fields["location"] = location.id
    if rack is not None:
        fields["rack"] = rack.id

    device = nb.dcim.devices.get(name=name)
    if device is None:
        device = nb.dcim.devices.create(name=name, **fields)
        counters.created += 1
        print(f"  created Device {name}")
    else:
        update_if_changed(device, fields, counters)
    return device


def ensure_power_panel(
    nb: pynetbox.api,
    name: str,
    site: Record,
    location: Record,
    fed_from: Record,
    counters: Counters,
) -> Record:
    """Get or create a PowerPanel, with its fed_from custom field set."""
    panel = nb.dcim.power_panels.get(name=name)
    if panel is None:
        panel = nb.dcim.power_panels.create(
            name=name,
            site=site.id,
            location=location.id,
            custom_fields={FED_FROM_FIELD_NAME: fed_from.id},
        )
        counters.created += 1
        print(f"  created PowerPanel {name}")
        return panel

    fields: dict[str, Any] = {"site": site.id, "location": location.id}
    current_fed_from = (panel.custom_fields or {}).get(FED_FROM_FIELD_NAME) or {}
    changed = {
        key: value for key, value in fields.items() if current_value(panel, key) != value
    }
    if current_fed_from.get("id") != fed_from.id:
        changed["custom_fields"] = {FED_FROM_FIELD_NAME: fed_from.id}
    if changed:
        panel.update(changed)
        counters.updated += 1
    else:
        counters.unchanged += 1
    return panel


def ensure_power_feed(
    nb: pynetbox.api, name: str, power_panel: Record, counters: Counters
) -> Record:
    """Get or create the single PowerFeed under `power_panel`."""
    fields = {
        "power_panel": power_panel.id,
        "type": "primary",
        "supply": "ac",
        "phase": "three-phase",
        "voltage": 400,
        "amperage": 32,
        "max_utilization": 80,
    }
    feed = nb.dcim.power_feeds.get(name=name)
    if feed is None:
        feed = nb.dcim.power_feeds.create(name=name, **fields)
        counters.created += 1
        print(f"  created PowerFeed {name}")
    else:
        update_if_changed(feed, fields, counters)
    return feed


def main() -> None:
    """Build the full A/B power chain, idempotently."""
    nb = connect()
    role_counters = Counters()
    field_counters = Counters()
    device_counters = Counters()
    panel_counters = Counters()
    feed_counters = Counters()

    try:
        role = ensure_power_role(nb, role_counters)
        ensure_fed_from_custom_field(nb, field_counters)

        server_room = nb.dcim.locations.get(name=SERVER_ROOM_LOCATION_NAME)
        if server_room is None:
            fail(f"Location {SERVER_ROOM_LOCATION_NAME!r} not found")
        site = server_room.site

        ups_type = nb.dcim.device_types.get(slug=UPS_DEVICE_TYPE_SLUG)
        if ups_type is None:
            fail(f"DeviceType slug={UPS_DEVICE_TYPE_SLUG!r} not found - vendor it first")
        busway_type = nb.dcim.device_types.get(slug=BUSWAY_DEVICE_TYPE_SLUG)
        if busway_type is None:
            fail(f"DeviceType slug={BUSWAY_DEVICE_TYPE_SLUG!r} not found - vendor it first")
        pdu_type = nb.dcim.device_types.get(model=PDU_DEVICE_TYPE_MODEL)
        if pdu_type is None:
            fail(f"DeviceType model={PDU_DEVICE_TYPE_MODEL!r} not found - vendor it first")

        ensure_device(nb, "UPS-A", ups_type, role, site, device_counters, location=server_room)
        ensure_device(nb, "UPS-B", ups_type, role, site, device_counters, location=server_room)
        busway_a = ensure_device(
            nb, "Busway-A", busway_type, role, site, device_counters, location=server_room
        )
        busway_b = ensure_device(
            nb, "Busway-B", busway_type, role, site, device_counters, location=server_room
        )

        for rack_name in RACK_NAMES:
            rack = nb.dcim.racks.get(name=rack_name)
            if rack is None:
                fail(f"rack {rack_name!r} not found - run scripts/create_hierarchy.py first")

            ensure_device(
                nb, f"{rack_name}-left-PDU", pdu_type, role, site, device_counters, rack=rack
            )
            ensure_device(
                nb, f"{rack_name}-right-PDU", pdu_type, role, site, device_counters, rack=rack
            )

            left_panel = ensure_power_panel(
                nb,
                f"{rack_name}-TAP-OFF-left",
                site,
                rack.location,
                busway_a,
                panel_counters,
            )
            right_panel = ensure_power_panel(
                nb,
                f"{rack_name}-TAP-OFF-right",
                site,
                rack.location,
                busway_b,
                panel_counters,
            )

            ensure_power_feed(nb, f"{rack_name}-FEED-left", left_panel, feed_counters)
            ensure_power_feed(nb, f"{rack_name}-FEED-right", right_panel, feed_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    role_counters.report("DeviceRole")
    field_counters.report("CustomField")
    device_counters.report("Device")
    panel_counters.report("PowerPanel")
    feed_counters.report("PowerFeed")


if __name__ == "__main__":
    main()
