#!/usr/bin/env python3
"""Stage 4: cable the real Cable links in the power chain, per
docs/design.md section 4 (UPS -> Busway -> Rack PDU -> server).

Creates, idempotently:

- 2 cables, UPS's "Output" power-outlet <-> its side's Busway's "Input"
  power-port (UPS-A <-> Busway-A, UPS-B <-> Busway-B).
- 32 cables, one per rack per side: that rack's tap-off PowerOutlet on
  the feeding Busway (Busway-A's "<rack>-L", Busway-B's "<rack>-R",
  created by scripts/create_power_infrastructure.py) <-> the matching
  "<rack>-<left/right>-PDU"'s power port (looked up by querying the
  PDU's own power-ports, not hardcoded, since AP8886's single port isn't
  named "Input"/"Output").

PDU -> server cabling is a later step, once Stage 4 inventory decides
server power-port assignments.

Usage (from the repo root, with the venv active):
    python scripts/create_power_cables.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pynetbox
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
RACK_NAMES = [f"{row}{n:02d}" for row in ("A", "B") for n in range(1, 9)]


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


def power_outlet(nb: pynetbox.api, device: Record, name: str) -> Record:
    """Get a Device's PowerOutlet by name, or fail."""
    outlet = nb.dcim.power_outlets.get(device_id=device.id, name=name)
    if outlet is None:
        fail(f"{device.name} has no power-outlet named {name!r}")
    return outlet


def power_port(nb: pynetbox.api, device: Record, name: str | None = None) -> Record:
    """Get a Device's PowerPort by name, or its one PowerPort if name is
    omitted - for device types like AP8886 whose port isn't named a fixed
    string. Fails if there isn't exactly one match."""
    if name is not None:
        port = nb.dcim.power_ports.get(device_id=device.id, name=name)
        if port is None:
            fail(f"{device.name} has no power-port named {name!r}")
        return port

    ports = list(nb.dcim.power_ports.filter(device_id=device.id))
    if len(ports) != 1:
        fail(f"{device.name} has {len(ports)} power-ports, expected exactly 1")
    return ports[0]


def endpoint_label(side: Record) -> str:
    """Describe a termination endpoint for logging: a Device-owned
    component is "<device>/<name>"; anything without a Device is just its
    own name."""
    device = getattr(side, "device", None)
    return f"{device.name}/{side.name}" if device is not None else side.name


def ensure_cable(
    nb: pynetbox.api,
    a_side: Record,
    a_type: str,
    b_side: Record,
    b_type: str,
    counters: Counters,
) -> None:
    """Get or create the Cable between `a_side` and `b_side`, identified by
    whether `a_side` already has a Cable attached."""
    if a_side.cable is not None:
        counters.unchanged += 1
        return
    nb.dcim.cables.create(
        a_terminations=[{"object_type": a_type, "object_id": a_side.id}],
        b_terminations=[{"object_type": b_type, "object_id": b_side.id}],
        status="connected",
    )
    counters.created += 1
    print(f"  created cable {endpoint_label(a_side)} <-> {endpoint_label(b_side)}")


def main() -> None:
    """Cable UPS<->Busway and Outlet<->PDU, idempotently."""
    nb = connect()
    counters = Counters()

    try:
        busways: dict[str, Record] = {}
        for side in ("A", "B"):
            ups = nb.dcim.devices.get(name=f"UPS-{side}")
            busway = nb.dcim.devices.get(name=f"Busway-{side}")
            if ups is None or busway is None:
                fail(f"UPS-{side} or Busway-{side} not found - run create_power_infrastructure.py first")
            busways[side] = busway
            ensure_cable(
                nb,
                power_outlet(nb, ups, "Output"),
                "dcim.poweroutlet",
                power_port(nb, busway, "Input"),
                "dcim.powerport",
                counters,
            )

        # A feeds every rack's left PDU (outlet suffix "L"), B feeds right ("R")
        for rack_name in RACK_NAMES:
            for side, letter in (("A", "L"), ("B", "R")):
                pdu_side = "left" if letter == "L" else "right"
                busway = busways[side]
                outlet = nb.dcim.power_outlets.get(device_id=busway.id, name=f"{rack_name}-{letter}")
                pdu = nb.dcim.devices.get(name=f"{rack_name}-{pdu_side}-PDU")
                if outlet is None or pdu is None:
                    fail(
                        f"{busway.name}/{rack_name}-{letter} or {rack_name}-{pdu_side}-PDU "
                        "not found - run create_power_infrastructure.py first"
                    )
                ensure_cable(
                    nb,
                    outlet,
                    "dcim.poweroutlet",
                    power_port(nb, pdu),
                    "dcim.powerport",
                    counters,
                )
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    counters.report("Cable")


if __name__ == "__main__":
    main()
