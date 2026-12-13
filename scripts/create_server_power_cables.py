#!/usr/bin/env python3
"""Stage 4: cable every server/switch/chassis Device to its rack PDUs,
per data/Inventory/DC1_ROW_A_B_Inventory_Plan-v1.xlsx's "Left PDU Outlet"
and "Right PDU Outlet" columns (rows with "-" in both are skipped - those
are Devices with no power cords to model, e.g. Patch Panels and ODFs).

For each row with a real outlet value, cables the Device's power port(s)
to the named outlet on its rack's left/right PDU:

- A dual-corded Device (power ports PSU1 + PSU2, or the PowerEdge R640's
  own Power 1 + Power 2) gets 2 cables: PSU1/Power 1 <-> Left PDU Outlet,
  PSU2/Power 2 <-> Right PDU Outlet.
- A single-corded Device (just one power port, e.g. the AP5719 KVM
  Console's "PSU") gets 1 cable, to the Left PDU Outlet only - there's no
  second cord for the Right Outlet column's (identical) value.

PDU outlets are looked up by the exact name in the sheet (e.g.
"Bank1-C13-1") on "<rack>-left-PDU"/"<rack>-right-PDU".

Usage (from the repo root, with the venv active):
    python scripts/create_server_power_cables.py
"""

from __future__ import annotations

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
NO_OUTLET_VALUES = {None, "—", "-", "", "TBD"}


class Counters:
    """Tallies how many cables were created vs. already in place."""

    def __init__(self) -> None:
        """Start both counters at zero."""
        self.created = 0
        self.unchanged = 0

    def report(self, label: str) -> None:
        """Print the label and its created/unchanged summary."""
        print(f"{label}: {self.created} created, {self.unchanged} unchanged.")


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
    """Strip and upper-case a rack name for comparison (already zero-padded in the sheet)."""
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


def psu_ports(device: Record, nb: pynetbox.api) -> tuple[Record, Record | None]:
    """Return (left-side port, right-side port or None) for `device`,
    resolving its actual power-port names: PSU1/PSU2 is the usual case,
    the PowerEdge R640's own Power 1/Power 2 is treated the same way, and
    a single-ported Device (e.g. the AP5719 KVM Console's "PSU") only
    gets a left-side port."""
    by_name = {port.name: port for port in nb.dcim.power_ports.filter(device_id=device.id)}

    if "PSU1" in by_name and "PSU2" in by_name:
        return by_name["PSU1"], by_name["PSU2"]
    if "Power 1" in by_name and "Power 2" in by_name:
        return by_name["Power 1"], by_name["Power 2"]
    if len(by_name) == 1:
        return next(iter(by_name.values())), None

    fail(f"{device.name}: can't resolve its power ports from {sorted(by_name)!r}")
    raise AssertionError("unreachable")


def power_outlet(nb: pynetbox.api, pdu: Record, name: str) -> Record:
    """Get a PDU's PowerOutlet by name, or fail."""
    outlet = nb.dcim.power_outlets.get(device_id=pdu.id, name=name)
    if outlet is None:
        fail(f"{pdu.name} has no power-outlet named {name!r}")
    return outlet


def ensure_cable(
    nb: pynetbox.api,
    port: Record,
    outlet: Record,
    counters: Counters,
) -> None:
    """Get or create the Cable between a Device's power port and a PDU's
    power outlet, identified by whether the port already has a Cable."""
    if port.cable is not None:
        counters.unchanged += 1
        return
    nb.dcim.cables.create(
        a_terminations=[{"object_type": "dcim.powerport", "object_id": port.id}],
        b_terminations=[{"object_type": "dcim.poweroutlet", "object_id": outlet.id}],
        status="connected",
    )
    counters.created += 1
    print(f"  created cable {port.device.name}/{port.name} <-> {outlet.device.name}/{outlet.name}")


def main() -> None:
    """Cable every Device with a real PDU outlet to its rack's PDUs."""
    nb = connect()
    counters = Counters()

    for row in read_inventory_rows(INVENTORY_XLSX):
        left_outlet_name = row.get("Left PDU Outlet")
        right_outlet_name = row.get("Right PDU Outlet")
        if left_outlet_name in NO_OUTLET_VALUES and right_outlet_name in NO_OUTLET_VALUES:
            continue

        device_name = row["Device Name"]
        device = nb.dcim.devices.get(name=device_name)
        if device is None:
            fail(f"Device {device_name!r} not found - run create_devices.py first")

        rack_name = clean_rack_name(row["Rack Name"])
        left_pdu = nb.dcim.devices.get(name=f"{rack_name}-left-PDU")
        right_pdu = nb.dcim.devices.get(name=f"{rack_name}-right-PDU")
        if left_pdu is None or right_pdu is None:
            fail(
                f"{rack_name}-left-PDU or {rack_name}-right-PDU not found - "
                "run create_power_infrastructure.py first"
            )

        left_port, right_port = psu_ports(device, nb)

        if left_outlet_name not in NO_OUTLET_VALUES:
            ensure_cable(nb, left_port, power_outlet(nb, left_pdu, left_outlet_name), counters)

        if right_outlet_name not in NO_OUTLET_VALUES and right_port is not None:
            ensure_cable(nb, right_port, power_outlet(nb, right_pdu, right_outlet_name), counters)

    counters.report("Cable")


if __name__ == "__main__":
    main()
