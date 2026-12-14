#!/usr/bin/env python3
"""Stage 4: build the A/B power chain (UPS -> Busway -> Rack PDU), per
docs/design.md section 4.

A busway tap-off IS a discrete, cable-terminable connector in NetBox: it's
modeled as a PowerOutlet directly on the Busway Device, with its
power_port set to the Busway's own "Input" PowerPort. That makes the
Busway->PDU link a real Cable, like every other hop in the chain - no
custom field needed. (An earlier version of this script modeled the
tap-off as a separate PowerPanel Device object, linked to its Busway only
through a "fed_from" custom field, because a Cable needs a discrete
terminable port on both ends and a tap-off was assumed not to have one.
That assumption was wrong, and this script also tears down whatever's
left of that old model, so it's safe to re-run against a NetBox that
still has it.)

Idempotently creates, for the whole site:

- One DeviceRole "Power" (for UPS, Busway and Rack PDU Devices).
- 2 UPS Devices (UPS-A, UPS-B) and 2 Busway Devices (Busway-A, Busway-B),
  all assigned to Location "Server-Room-01" with no Rack (site equipment).
- 2 Rack PDU Devices per rack (<rack>-left-PDU, <rack>-right-PDU), for all
  16 racks, assigned to that Rack.
- 16 PowerOutlets on Busway-A (<rack>-L, one per rack - matches the
  existing "A feeds left" convention) and 16 on Busway-B (<rack>-R,
  matching "B feeds right"), each Device-level (not from the shared
  Busway DeviceType template, since the two Busways need different sets),
  type iec-60309-3p-n-e-9h (matching the Rack PDU's own power port, not
  the Busway's "Input" port's own type), power_port set to that Busway's
  "Input" PowerPort.

Also tears down the old model if it's still there: the 32 per-rack
PowerPanels, their 32 PowerFeeds (and the Cables terminated on them), and
the "fed_from" CustomField definition itself. The two building-level
panels Power-A/Power-B (BUILDING_PANEL_NAMES) and their feeds are created by
hand in the UI and are never deleted here.

No Cables are created here - UPS->Busway and Outlet->PDU cabling is
scripts/create_power_cables.py.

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
UPS_DEVICE_TYPE_SLUG = "apc-galaxy-vx-200kva"
BUSWAY_DEVICE_TYPE_SLUG = "starline-track-busway-400a"
PDU_DEVICE_TYPE_MODEL = "AP8886"
RACK_NAMES = [f"{row}{n:02d}" for row in ("A", "B") for n in range(1, 9)]

# Building-level main switchboards feeding UPS-A/UPS-B (docs/design.md
# section 4). Created by hand in the NetBox UI, never by this script - listed
# here only so the old-model teardown below leaves them alone.
BUILDING_PANEL_NAMES = {"Power-A", "Power-B"}

# Matches the Rack PDU's own power port type, not the Busway's "Input" port
PDU_OUTLET_TYPE = "iec-60309-3p-n-e-9h"


class Counters:
    """Tallies how many objects were created, updated, deleted or left unchanged."""

    def __init__(self) -> None:
        """Start every counter at zero."""
        self.created = 0
        self.updated = 0
        self.deleted = 0
        self.unchanged = 0

    def report(self, label: str) -> None:
        """Print the label and its created/updated/deleted/unchanged summary."""
        print(
            f"{label}: {self.created} created, {self.updated} updated, "
            f"{self.deleted} deleted, {self.unchanged} unchanged."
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


def teardown_old_tap_off_model(nb: pynetbox.api, counters: Counters) -> None:
    """Delete whatever's left of the old per-rack PowerPanel/PowerFeed/
    fed_from model: the Cables terminated on its PowerFeeds, the
    PowerFeeds, the PowerPanels, then the fed_from CustomField definition
    itself. A no-op once all of it is already gone.

    The building-level panels in BUILDING_PANEL_NAMES (and their feeds and
    cables) are created by hand in the NetBox UI, not by this script, and
    are never touched here - only panels outside that set are old ones."""
    old_panels = [
        panel
        for panel in nb.dcim.power_panels.all()
        if panel.name not in BUILDING_PANEL_NAMES
    ]
    old_panel_ids = [panel.id for panel in old_panels]
    feeds = (
        list(nb.dcim.power_feeds.filter(power_panel_id=old_panel_ids))
        if old_panel_ids
        else []
    )
    cable_ids = [feed.cable.id for feed in feeds if feed.cable]
    if cable_ids:
        nb.dcim.cables.filter(id=cable_ids).delete()
        counters.deleted += len(cable_ids)
        print(f"  deleted {len(cable_ids)} old Feed<->PDU Cable(s)")

    if feeds:
        nb.dcim.power_feeds.filter(id=[feed.id for feed in feeds]).delete()
        counters.deleted += len(feeds)
        print(f"  deleted {len(feeds)} old PowerFeed(s)")

    if old_panels:
        nb.dcim.power_panels.filter(id=old_panel_ids).delete()
        counters.deleted += len(old_panels)
        print(f"  deleted {len(old_panels)} old PowerPanel(s)")

    field = nb.extras.custom_fields.get(name=FED_FROM_FIELD_NAME)
    if field is not None:
        field.delete()
        counters.deleted += 1
        print("  deleted custom field fed_from")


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


def busway_input_port(nb: pynetbox.api, busway: Record) -> Record:
    """The Busway Device's own "Input" PowerPort - where power actually
    arrives from its UPS, and what every one of its per-rack tap-off
    PowerOutlets shares as their own power_port."""
    port = nb.dcim.power_ports.get(device_id=busway.id, name="Input")
    if port is None:
        fail(f"{busway.name} has no power-port named 'Input'")
    return port


def ensure_busway_outlet(
    nb: pynetbox.api,
    busway: Record,
    name: str,
    input_port: Record,
    counters: Counters,
) -> Record:
    """Get or create a Device-level PowerOutlet directly on `busway` for one
    rack's tap-off - not from the shared Busway DeviceType template, since
    Busway-A and Busway-B each need their own different set of 16."""
    fields: dict[str, Any] = {"type": PDU_OUTLET_TYPE, "power_port": input_port.id}
    outlet = nb.dcim.power_outlets.get(device_id=busway.id, name=name)
    if outlet is None:
        outlet = nb.dcim.power_outlets.create(device=busway.id, name=name, **fields)
        counters.created += 1
        print(f"  created PowerOutlet {busway.name}/{name}")
    else:
        update_if_changed(outlet, fields, counters)
    return outlet


def main() -> None:
    """Build the full A/B power chain, idempotently, tearing down the old
    PowerPanel/PowerFeed/fed_from model first if it's still there."""
    nb = connect()
    teardown_counters = Counters()
    role_counters = Counters()
    device_counters = Counters()
    outlet_counters = Counters()

    try:
        teardown_old_tap_off_model(nb, teardown_counters)

        role = ensure_power_role(nb, role_counters)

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
        busway_a_input = busway_input_port(nb, busway_a)
        busway_b_input = busway_input_port(nb, busway_b)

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

            # A feeds every rack's left PDU, B feeds every rack's right one
            ensure_busway_outlet(nb, busway_a, f"{rack_name}-L", busway_a_input, outlet_counters)
            ensure_busway_outlet(nb, busway_b, f"{rack_name}-R", busway_b_input, outlet_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    teardown_counters.report("Old tap-off model cleanup")
    role_counters.report("DeviceRole")
    device_counters.report("Device")
    outlet_counters.report("Busway PowerOutlet")


if __name__ == "__main__":
    main()
