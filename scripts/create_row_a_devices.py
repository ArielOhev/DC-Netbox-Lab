#!/usr/bin/env python3
"""Stage 4: create the Row A devices from the inventory plan spreadsheet.

Reads data/Inventory/DC1_ROW_A_Inventory_Plan.xlsx (sheet
All_Devices_Master) and creates/reconciles one NetBox Device per row:
DeviceType and DeviceRole are looked up (never created here - vendor the
type or run scripts/create_device_roles.py first if one's missing), and the
device is placed in its rack at the parsed position/face, or - for a row
whose Rack Face is "Child" (a blade) - installed into its parent chassis's
named device bay instead.

Rows are processed in two passes so a chassis is always created before the
blades that get installed into it, regardless of row order in the sheet.

Usage (from the repo root, with the venv active):
    python scripts/create_row_a_devices.py
    python scripts/create_row_a_devices.py --rack A1 --rack A03
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import openpyxl
import pynetbox
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
INVENTORY_XLSX = REPO_ROOT / "data" / "Inventory" / "DC1_ROW_A_Inventory_Plan.xlsx"
SHEET_NAME = "All_Devices_Master"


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


def normalize_rack_name(name: str) -> str:
    """Zero-pad a rack name's numeric suffix: "A1" and "A01" both -> "A01"."""
    text = str(name).strip().upper()
    match = re.match(r"^([A-Z]+)(\d+)$", text)
    if not match:
        return text
    letters, digits = match.groups()
    return f"{letters}{int(digits):02d}"


def read_inventory_rows(path: Path) -> list[dict[str, Any]]:
    """Read every device row from the inventory sheet, keyed by column header."""
    workbook = openpyxl.load_workbook(path, data_only=True)
    if SHEET_NAME not in workbook.sheetnames:
        fail(f"{path}: no {SHEET_NAME!r} sheet (found {workbook.sheetnames})")
    worksheet = workbook[SHEET_NAME]

    header: tuple[Any, ...] | None = None
    rows: list[dict[str, Any]] = []
    for raw_row in worksheet.iter_rows(values_only=True):
        if header is None:
            if raw_row and raw_row[0] == "Rack Name":
                header = raw_row
            continue
        if not raw_row or raw_row[0] in (None, "TOTAL"):
            continue
        rows.append(dict(zip(header, raw_row)))

    if header is None:
        fail(f"{path}: couldn't find the header row (expected 'Rack Name' in column A)")
    return rows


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


def find_rack(nb: pynetbox.api, rack_name: str, cache: dict[str, Record]) -> Record:
    """Look up an existing Rack by its (already-normalized) name."""
    if rack_name in cache:
        return cache[rack_name]
    rack = nb.dcim.racks.get(name=rack_name)
    if rack is None:
        fail(f"rack {rack_name!r} not found - run scripts/create_hierarchy.py first")
    cache[rack_name] = rack
    return rack


def find_device_role(
    nb: pynetbox.api, role_name: str, cache: dict[str, Record]
) -> Record:
    """Look up an existing DeviceRole by the Excel role name's slug."""
    if role_name in cache:
        return cache[role_name]
    slug = role_name.lower().replace(" ", "-")
    role = nb.dcim.device_roles.get(slug=slug)
    if role is None:
        fail(
            f"DeviceRole {role_name!r} (slug {slug!r}) not found - "
            "run scripts/create_device_roles.py first"
        )
    cache[role_name] = role
    return role


def find_device_type(
    nb: pynetbox.api,
    manufacturer_name: str,
    value: str,
    cache: dict[tuple[str, str], Record],
) -> Record:
    """Look up an existing DeviceType by manufacturer and model or part number.

    The sheet's "Device Type (Model)" column holds NetBox's `model` for some
    vendors (Fibernet, RiT, APC, Cisco UCS) and its `part_number` for others
    (Cisco Catalyst/Nexus, whose vendored `model` carries a display name like
    "Nexus 93180YC-FX3S" instead) - so both are tried.
    """
    key = (manufacturer_name, value)
    if key in cache:
        return cache[key]
    manufacturer_slug = manufacturer_name.lower().replace(" ", "-")
    manufacturer = nb.dcim.manufacturers.get(slug=manufacturer_slug)
    if manufacturer is None:
        fail(f"manufacturer {manufacturer_name!r} not found in NetBox")

    device_type = nb.dcim.device_types.get(manufacturer_id=manufacturer.id, model=value)
    if device_type is None:
        device_type = nb.dcim.device_types.get(
            manufacturer_id=manufacturer.id, part_number=value
        )
    if device_type is None:
        fail(
            f"no DeviceType for manufacturer={manufacturer_name!r} "
            f"model/part_number={value!r} - vendor it first"
        )
    cache[key] = device_type
    return device_type


def find_parent_device(
    nb: pynetbox.api, rack: Record, chassis_token: str, cache: dict[tuple[int, str], Record]
) -> Record:
    """Find the one device in `rack` whose name ends with `chassis_token`."""
    key = (rack.id, chassis_token)
    if key in cache:
        return cache[key]
    candidates = [
        device
        for device in nb.dcim.devices.filter(rack_id=rack.id)
        if device.name.endswith(chassis_token)
    ]
    if len(candidates) != 1:
        fail(
            f"expected exactly one device in rack {rack.name!r} ending in "
            f"{chassis_token!r}, found {len(candidates)}"
        )
    cache[key] = candidates[0]
    return candidates[0]


def parse_position(position_slot: str) -> int:
    """Parse the lowest rack unit out of a "U<n>" or "U<n>-U<m>" string."""
    matches = re.findall(r"U(\d+)", str(position_slot))
    if not matches:
        fail(f"couldn't parse a rack position from {position_slot!r}")
    return min(int(value) for value in matches)


def parse_child_ref(position_slot: str) -> tuple[str, str]:
    """Split a "Child" row's "<chassis token> / <bay name>" into its two parts."""
    chassis_token, _, bay_name = str(position_slot).partition("/")
    return chassis_token.strip(), bay_name.strip()


def ensure_device(
    nb: pynetbox.api,
    row: dict[str, Any],
    rack: Record,
    device_type: Record,
    role: Record,
    is_child: bool,
    counters: Counters,
) -> Record:
    """Get or create the Device described by `row`, reconciling it if it exists."""
    name = row["Device Name"]
    fields: dict[str, Any] = {
        "device_type": device_type.id,
        "role": role.id,
        "site": rack.site.id,
        "status": str(row["Status"]).strip().lower(),
    }
    serial = row.get("Serial Number")
    if serial and serial != "—":
        fields["serial"] = serial
    if not is_child:
        fields["rack"] = rack.id
        fields["position"] = parse_position(row["Position / Slot"])
        fields["face"] = str(row["Rack Face"]).strip().lower()

    device = nb.dcim.devices.get(name=name)
    if device is None:
        device = nb.dcim.devices.create(name=name, **fields)
        counters.created += 1
        print(f"  created Device {name}")
    else:
        update_if_changed(device, fields, counters)
    return device


def link_child_to_bay(
    nb: pynetbox.api,
    child_device: Record,
    parent_device: Record,
    bay_name: str,
    counters: Counters,
) -> None:
    """Install `child_device` into `parent_device`'s named device bay."""
    bay = nb.dcim.device_bays.get(device_id=parent_device.id, name=bay_name)
    if bay is None:
        fail(f"device bay {bay_name!r} not found on {parent_device.name!r}")
    if bay.installed_device and bay.installed_device.id == child_device.id:
        counters.unchanged += 1
        return
    bay.update({"installed_device": child_device.id})
    counters.updated += 1
    print(f"  installed {child_device.name} into {parent_device.name} bay {bay_name}")


def main() -> None:
    """Create/reconcile every Device in the inventory plan, optionally filtered
    to one or more racks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rack",
        action="append",
        metavar="NAME",
        help=(
            "Only process this rack (matches the Excel's unpadded Rack Name "
            "column, e.g. A1 or A01 - normalized before comparing). Repeatable. "
            "Default: every rack in the sheet."
        ),
    )
    args = parser.parse_args()

    if not INVENTORY_XLSX.exists():
        fail(f"{INVENTORY_XLSX} not found.")

    wanted_racks = (
        {normalize_rack_name(name) for name in args.rack} if args.rack else None
    )

    rows = read_inventory_rows(INVENTORY_XLSX)
    if wanted_racks is not None:
        rows = [
            row for row in rows if normalize_rack_name(row["Rack Name"]) in wanted_racks
        ]
        if not rows:
            fail(f"no inventory rows matched --rack {sorted(wanted_racks)}")

    started = time.perf_counter()
    nb = connect()
    device_counters = Counters()
    bay_counters = Counters()
    rack_cache: dict[str, Record] = {}
    role_cache: dict[str, Record] = {}
    device_type_cache: dict[tuple[str, str], Record] = {}
    parent_cache: dict[tuple[int, str], Record] = {}
    created_devices: list[Record] = []

    try:
        non_child_rows = [r for r in rows if str(r["Rack Face"]).strip() != "Child"]
        child_rows = [r for r in rows if str(r["Rack Face"]).strip() == "Child"]

        for row in non_child_rows:
            rack = find_rack(nb, normalize_rack_name(row["Rack Name"]), rack_cache)
            device_type = find_device_type(
                nb, row["Manufacturer"], row["Device Type (Model)"], device_type_cache
            )
            role = find_device_role(nb, row["Role"], role_cache)
            before = device_counters.created
            device = ensure_device(
                nb, row, rack, device_type, role, is_child=False, counters=device_counters
            )
            if device_counters.created > before:
                created_devices.append(device)

        for row in child_rows:
            rack = find_rack(nb, normalize_rack_name(row["Rack Name"]), rack_cache)
            device_type = find_device_type(
                nb, row["Manufacturer"], row["Device Type (Model)"], device_type_cache
            )
            role = find_device_role(nb, row["Role"], role_cache)
            before = device_counters.created
            device = ensure_device(
                nb, row, rack, device_type, role, is_child=True, counters=device_counters
            )
            if device_counters.created > before:
                created_devices.append(device)
            chassis_token, bay_name = parse_child_ref(row["Position / Slot"])
            parent = find_parent_device(nb, rack, chassis_token, parent_cache)
            link_child_to_bay(nb, device, parent, bay_name, bay_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    elapsed = time.perf_counter() - started
    device_counters.report("Device")
    bay_counters.report("DeviceBay link")
    print(f"Took {elapsed:.1f}s.")

    if created_devices:
        print("\nSpot-check a few of the newly created devices:")
        for device in created_devices[:3]:
            ui_url = device.url.replace("/api/dcim/devices/", "/dcim/devices/")
            print(f"  {device.name}  ->  {ui_url}")


if __name__ == "__main__":
    main()
