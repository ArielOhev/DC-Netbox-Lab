#!/usr/bin/env python3
"""Stage 5: assign management IPs to switches and rack servers.

Reads data/Inventory/DC1_ROW_A_B_Inventory_Plan-v1.xlsx (sheet
All_Devices_Master). For every row whose Role is exactly "Access Switch",
"Core Switch" or "Rack Server" and whose Management IP is a real value
(not "TBD", not "-"):

- Finds the Device by its Device Name (must already exist - run
  scripts/create_devices.py first if one's missing).
- Gets or creates a management Interface on it (Mgmt0 for switches,
  iDRAC for Dell rack servers, CIMC for Cisco rack servers), type
  1000base-t, with its mac_address set from the MAC Address column.
- Gets or creates an IP Address from the Management IP column in the
  "Mgmt" VRF (10.10.0.0/16), assigned to that Interface.
- Sets that IP as the device's oob_ip (out-of-band management IP,
  not primary_ip4 - these are dedicated mgmt interfaces, not the
  device's primary/production address).

Every other Role (Patch Panel, ODF, KVM Console, KVM Switch, Blade
Chassis, Blade) is skipped entirely.

Usage (from the repo root, with the venv active):
    python scripts/assign_management_ips.py
    python scripts/assign_management_ips.py --rack A01 --rack B03
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import openpyxl
import pynetbox
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
INVENTORY_XLSX = REPO_ROOT / "data" / "Inventory" / "DC1_ROW_A_B_Inventory_Plan-v1.xlsx"
SHEET_NAME = "All_Devices_Master"

MGMT_VRF_NAME = "Mgmt"
MGMT_PREFIX = "10.10.0.0/16"
TARGET_ROLES = {"Access Switch", "Core Switch", "Rack Server"}
NO_IP_VALUES = {"TBD", "—", "-", "", None}
INTERFACE_TYPE = "1000base-t"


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


def clean_rack_name(name: str) -> str:
    """Strip and upper-case a rack name for comparison."""
    return str(name).strip().upper()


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
            if raw_row and "Rack Name" in raw_row:
                header = raw_row
            continue
        if not raw_row or raw_row[0] in (None, "TOTAL"):
            continue
        rows.append(dict(zip(header, raw_row)))

    if header is None:
        fail(f"{path}: couldn't find the header row (expected a 'Rack Name' column)")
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


def ensure_mgmt_vrf(nb: pynetbox.api, counters: Counters) -> Record:
    """Get or create the "Mgmt" VRF."""
    vrf = nb.ipam.vrfs.get(name=MGMT_VRF_NAME)
    if vrf is None:
        vrf = nb.ipam.vrfs.create(name=MGMT_VRF_NAME)
        counters.created += 1
        print(f"  created VRF {MGMT_VRF_NAME}")
    else:
        counters.unchanged += 1
    return vrf


def ensure_mgmt_prefix(nb: pynetbox.api, vrf: Record, counters: Counters) -> Record:
    """Get or create the management Prefix, scoped to the "Mgmt" VRF."""
    prefix = nb.ipam.prefixes.get(prefix=MGMT_PREFIX, vrf_id=vrf.id)
    if prefix is None:
        prefix = nb.ipam.prefixes.create(prefix=MGMT_PREFIX, vrf=vrf.id)
        counters.created += 1
        print(f"  created Prefix {MGMT_PREFIX}")
    else:
        counters.unchanged += 1
    return prefix


def find_device(nb: pynetbox.api, name: str) -> Record:
    """Look up an existing Device by name - never create one here."""
    device = nb.dcim.devices.get(name=name)
    if device is None:
        fail(f"device {name!r} not found - run scripts/create_devices.py first")
    return device


def interface_name_for(role: str, manufacturer: str) -> str:
    """Determine the management interface name for a role/manufacturer pair."""
    if role in ("Access Switch", "Core Switch"):
        return "Mgmt0"
    if role == "Rack Server":
        if manufacturer == "Dell":
            return "iDRAC"
        if manufacturer == "Cisco":
            return "CIMC"
        fail(f"Rack Server with unhandled manufacturer {manufacturer!r}")
    fail(f"unexpected role {role!r} for a management interface")


def ensure_interface(
    nb: pynetbox.api, device: Record, name: str, mac_address: str, counters: Counters
) -> Record:
    """Get or create a management Interface on `device`, reconciling it if it exists."""
    fields: dict[str, Any] = {
        "type": INTERFACE_TYPE,
        "mac_address": str(mac_address).strip(),
    }
    interface = nb.dcim.interfaces.get(device_id=device.id, name=name)
    if interface is None:
        interface = nb.dcim.interfaces.create(device=device.id, name=name, **fields)
        counters.created += 1
        print(f"  created Interface {device.name}/{name}")
    else:
        update_if_changed(interface, fields, counters)
    return interface


def ensure_ip_address(
    nb: pynetbox.api,
    address: str,
    vrf: Record,
    interface: Record,
    counters: Counters,
) -> Record:
    """Get or create an IP Address in `vrf`, assigned to `interface`."""
    fields: dict[str, Any] = {
        "vrf": vrf.id,
        "status": "active",
        "assigned_object_type": "dcim.interface",
        "assigned_object_id": interface.id,
    }
    ip_address = nb.ipam.ip_addresses.get(address=address, vrf_id=vrf.id)
    if ip_address is None:
        ip_address = nb.ipam.ip_addresses.create(address=address, **fields)
        counters.created += 1
        print(f"  created IPAddress {address} ({vrf.name})")
    else:
        update_if_changed(ip_address, fields, counters)
    return ip_address


def ensure_oob_ip(
    device: Record, ip_address: Record, counters: Counters
) -> None:
    """Set `device`'s oob_ip to `ip_address`, unless it's already set."""
    current = device.oob_ip
    current_id = current.id if isinstance(current, Record) else current
    if current_id == ip_address.id:
        counters.unchanged += 1
        return
    device.update({"oob_ip": ip_address.id})
    counters.updated += 1
    print(f"  set oob_ip for {device.name} -> {ip_address.address}")


def main() -> None:
    """Assign management IPs for every eligible row, optionally filtered to
    one or more racks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rack",
        action="append",
        metavar="NAME",
        help=(
            "Only process this rack (matches the Excel's Rack Name column, "
            "e.g. A01 or B03 - case-insensitive). Repeatable. "
            "Default: every rack in the sheet."
        ),
    )
    args = parser.parse_args()

    if not INVENTORY_XLSX.exists():
        fail(f"{INVENTORY_XLSX} not found.")

    wanted_racks = (
        {clean_rack_name(name) for name in args.rack} if args.rack else None
    )

    rows = read_inventory_rows(INVENTORY_XLSX)
    if wanted_racks is not None:
        rows = [
            row for row in rows if clean_rack_name(row["Rack Name"]) in wanted_racks
        ]
        if not rows:
            fail(f"no inventory rows matched --rack {sorted(wanted_racks)}")

    nb = connect()
    setup_counters = Counters()
    interface_counters = Counters()
    ip_counters = Counters()
    device_counters = Counters()

    try:
        vrf = ensure_mgmt_vrf(nb, setup_counters)
        ensure_mgmt_prefix(nb, vrf, setup_counters)

        for row in rows:
            role = row["Role"]
            if role not in TARGET_ROLES:
                continue
            management_ip = row["Management IP"]
            if management_ip in NO_IP_VALUES or str(management_ip).strip() in (
                "TBD",
                "—",
                "-",
            ):
                continue

            device = find_device(nb, row["Device Name"])
            iface_name = interface_name_for(role, row["Manufacturer"])
            interface = ensure_interface(
                nb, device, iface_name, row["MAC Address"], interface_counters
            )
            ip_address = ensure_ip_address(
                nb, str(management_ip).strip(), vrf, interface, ip_counters
            )
            ensure_oob_ip(device, ip_address, device_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    setup_counters.report("VRF/Prefix")
    interface_counters.report("Interface")
    ip_counters.report("IPAddress")
    device_counters.report("Device oob_ip")


if __name__ == "__main__":
    main()
