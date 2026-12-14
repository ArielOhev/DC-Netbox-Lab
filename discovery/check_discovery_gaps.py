#!/usr/bin/env python3
"""Stage 6: audit Diode-discovered IPs in the lab range and reconcile gaps.

Checks every IP Address recorded in NetBox inside LAB_RANGE (default
192.168.1.80-192.168.1.99, where Diode's Network Discovery scans) and
classifies it into one of three buckets:

1. Known lab infrastructure host (LAB_INFRA_HOSTS, default 192.168.1.80
   `dc-lab-srv` and 192.168.1.81 `EVE-NG`) - expected to answer NMAP without
   being modeled as a DCIM rack Device in DC1.
2. Documented NetBox Device (assigned to a Device's Interface, e.g.
   `Switch_Test` at 192.168.1.99 after Diode's `ios` Device Discovery runs).
3. GAP - a live IP discovered in the lab range that is NOT assigned to any
   NetBox Device and is not a known lab infrastructure host.

This directly implements the Stage 6 gate check:
- Before Device Discovery runs (only Network Discovery): 192.168.1.99 is
  flagged as an undocumented live device (1 gap, exit code 1).
- After Device Discovery (`ios` driver) ingests `Switch_Test` with real
  hostname/serial/interfaces: 0 gaps (exit code 0).

Optional `--reconcile-oob`: if a Diode-discovered switch has `primary_ip4`
set (how NAPALM/Diode records an in-band SVI login IP like `Vlan197`) but
`oob_ip` is still empty, idempotently mirrors `primary_ip4` onto `oob_ip` so
DC1's `oob_ip` convention (`inventory/netbox.yml` and
`playbooks/report_data_quality.yml`) is satisfied too.

Usage (from the repo root, with the venv active):
    python discovery/check_discovery_gaps.py
    python discovery/check_discovery_gaps.py --reconcile-oob
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import sys
from pathlib import Path

import pynetbox
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LAB_RANGE = "192.168.1.80-192.168.1.99"
DEFAULT_INFRA_HOSTS = {
    "192.168.1.80": "dc-lab-srv (Docker / NetBox / Diode host)",
    "192.168.1.81": "EVE-NG (network emulation host)",
}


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


def parse_ip_range(spec: str) -> tuple[ipaddress.IPv4Address, ipaddress.IPv4Address]:
    """Parse '192.168.1.80-192.168.1.99' or '192.168.1.80-99' into (start, end)."""
    raw = spec.strip()
    if "-" not in raw:
        addr = ipaddress.IPv4Address(raw)
        return addr, addr

    left, right = [part.strip() for part in raw.split("-", 1)]
    start = ipaddress.IPv4Address(left)
    if "." not in right:
        prefix = ".".join(left.split(".")[:3])
        end = ipaddress.IPv4Address(f"{prefix}.{right}")
    else:
        end = ipaddress.IPv4Address(right)

    if int(end) < int(start):
        fail(f"invalid LAB_RANGE {spec!r}: end {end} is before start {start}")
    return start, end


def parse_infra_hosts(raw: str | None) -> dict[str, str]:
    """Build an IP -> label mapping for known non-DCIM lab hosts."""
    if not raw:
        return dict(DEFAULT_INFRA_HOSTS)
    hosts: dict[str, str] = {}
    for item in raw.split(","):
        ip_str = item.strip()
        if not ip_str:
            continue
        hosts[ip_str] = DEFAULT_INFRA_HOSTS.get(ip_str, "lab infrastructure host")
    return hosts


def resolve_assigned_device(nb: pynetbox.api, ip_record: Record) -> Record | None:
    """Return the NetBox Device owning `ip_record`'s assigned Interface, if any."""
    assigned_obj = getattr(ip_record, "assigned_object", None)
    if assigned_obj is None:
        return None

    device_ref = getattr(assigned_obj, "device", None)
    if device_ref is not None and getattr(device_ref, "id", None) is not None:
        return nb.dcim.devices.get(device_ref.id)

    assigned_id = getattr(ip_record, "assigned_object_id", None)
    assigned_type = getattr(ip_record, "assigned_object_type", None)
    if assigned_type == "dcim.interface" and assigned_id is not None:
        iface = nb.dcim.interfaces.get(assigned_id)
        if iface and getattr(iface, "device", None):
            return nb.dcim.devices.get(iface.device.id)
    return None


def reconcile_oob_if_requested(
    device: Record, ip_record: Record, reconcile_oob: bool
) -> str:
    """Optionally mirror `ip_record` onto `device.oob_ip` when `oob_ip` is unset."""
    current_oob = getattr(device, "oob_ip", None)
    if current_oob is not None:
        return ""
    if not reconcile_oob:
        return " (note: oob_ip unset; pass --reconcile-oob to mirror primary_ip4 -> oob_ip)"
    device.update({"oob_ip": ip_record.id})
    return f" [reconciled oob_ip -> {ip_record.address}]"


def main() -> None:
    """Check all NetBox IPs inside LAB_RANGE and fail if any undocumented host remains."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--range",
        dest="lab_range",
        default=None,
        help=f"IPv4 range to audit (default: LAB_RANGE from .env or {DEFAULT_LAB_RANGE})",
    )
    parser.add_argument(
        "--reconcile-oob",
        action="store_true",
        help=(
            "Idempotently copy a discovered device's IP onto oob_ip when "
            "oob_ip is empty, matching DC1's management-IP convention."
        ),
    )
    args = parser.parse_args()

    nb = connect()
    range_spec = args.lab_range or os.getenv("LAB_RANGE", DEFAULT_LAB_RANGE)
    start_ip, end_ip = parse_ip_range(range_spec)
    infra_hosts = parse_infra_hosts(os.getenv("LAB_INFRA_HOSTS"))

    try:
        # Parent /24 query narrows the API response before exact range filtering.
        parent_cidr = f"{'.'.join(str(start_ip).split('.')[:3])}.0/24"
        candidates = list(nb.ipam.ip_addresses.filter(parent=parent_cidr))
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    in_range: dict[ipaddress.IPv4Address, list[Record]] = {}
    for record in candidates:
        host_ip = ipaddress.IPv4Interface(record.address).ip
        if int(start_ip) <= int(host_ip) <= int(end_ip):
            in_range.setdefault(host_ip, []).append(record)

    print(f"Auditing lab discovery range: {start_ip} - {end_ip}")
    if not in_range:
        fail(
            f"No IP addresses found in NetBox for {start_ip}-{end_ip}. "
            "Run './discovery/run_orb.sh' first so Diode ingests the lab scan."
        )

    documented_count = 0
    infra_count = 0
    gaps: list[str] = []

    for host_ip in sorted(in_range):
        ip_str = str(host_ip)
        records = in_range[host_ip]

        assigned_device: Record | None = None
        assigned_record: Record | None = None
        for rec in records:
            dev = resolve_assigned_device(nb, rec)
            if dev is not None:
                assigned_device = dev
                assigned_record = rec
                break

        if assigned_device is not None and assigned_record is not None:
            documented_count += 1
            serial = getattr(assigned_device, "serial", "") or "no-serial"
            dtype = getattr(getattr(assigned_device, "device_type", None), "model", "unknown-model")
            oob_note = reconcile_oob_if_requested(
                assigned_device, assigned_record, args.reconcile_oob
            )
            print(
                f"  [OK]    {ip_str:<15} -> Device {assigned_device.name!r} "
                f"(model={dtype}, serial={serial}){oob_note}"
            )
        elif ip_str in infra_hosts:
            infra_count += 1
            print(f"  [INFRA] {ip_str:<15} -> {infra_hosts[ip_str]}")
        else:
            gaps.append(ip_str)
            descriptions = ", ".join(
                sorted({(getattr(r, "description", "") or "unassigned") for r in records})
            )
            print(
                f"  [GAP]   {ip_str:<15} -> LIVE in NetBox IPAM ({descriptions}), "
                "not assigned to any DCIM Device!"
            )

    print(
        f"\nSummary ({start_ip}-{end_ip}): "
        f"{documented_count} documented device(s), "
        f"{infra_count} known lab infra host(s), "
        f"{len(gaps)} undocumented gap(s)."
    )

    if gaps:
        print(
            f"[FAIL] {len(gaps)} undocumented live host(s) in lab range: {', '.join(gaps)}"
        )
        sys.exit(1)

    print("[OK]   0 undocumented gaps in the lab discovery range.")


if __name__ == "__main__":
    main()
