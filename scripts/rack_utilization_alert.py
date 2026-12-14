import argparse
import csv
import os
import sys
import pynetbox

PDU_CAPACITY_KW = 22.00
SAFE_MAX_KW = PDU_CAPACITY_KW * 0.80  # 17.60 kW (80% of 22.00 kW)

IGNORE_ROLES = {
    "blade",
    "patch-panel",
    "odf",
    "kvm-console",
}

RACKS = [f"{row}{num:02d}" for row in ("A", "B") for num in range(1, 9)]


def get_location_hierarchy(nb, rack_obj):
    """
    Climb dynamically from rack's location up through parent locations and site.
    Returns (row, pod, room, site_name).
    """
    row_val = "N/A"
    pod_val = "N/A"
    room_val = "N/A"
    site_val = "N/A"

    if not rack_obj:
        return row_val, pod_val, room_val, site_val

    site = getattr(rack_obj, "site", None)
    if site:
        site_val = getattr(site, "name", None) or getattr(site, "slug", None) or "N/A"

    visited = set()
    curr_loc = getattr(rack_obj, "location", None)
    chain = []

    while curr_loc is not None:
        loc_id = getattr(curr_loc, "id", None)
        if loc_id in visited:
            break
        if loc_id is not None:
            visited.add(loc_id)

        full_loc = nb.dcim.locations.get(loc_id) if loc_id and not getattr(curr_loc, "parent", None) and not getattr(curr_loc, "name", None) else curr_loc
        if full_loc is None:
            full_loc = curr_loc

        chain.append(full_loc)
        parent = getattr(full_loc, "parent", None)
        if parent is None:
            break
        parent_id = getattr(parent, "id", None)
        curr_loc = nb.dcim.locations.get(parent_id) if parent_id else parent

    for loc in chain:
        name = (getattr(loc, "name", "") or "").strip()
        slug = (getattr(loc, "slug", "") or "").strip()
        haystack = f"{name.lower()} {slug.lower()}"
        display = name or slug or "N/A"

        if "row" in haystack and row_val == "N/A":
            row_val = display
        elif "pod" in haystack and pod_val == "N/A":
            pod_val = display
        elif "room" in haystack and room_val == "N/A":
            room_val = display

    return row_val, pod_val, room_val, site_val


def is_ignored_or_blade(dev) -> bool:
    if dev is None:
        return True
    role = getattr(dev, "role", None)
    slug = (getattr(role, "slug", "") or "").lower()
    if slug in IGNORE_ROLES:
        return True
    if getattr(dev, "parent_device", None) is not None:
        return True
    return False


def get_port_va(port):
    """Return (va_value, is_missing_or_zero) for a downstream device power port."""
    val = getattr(port, "allocated_draw", None)
    if val is None:
        val = getattr(port, "maximum_draw", None)
    if val is None or float(val) <= 0:
        return 0.0, True
    return float(val), False


def find_rack_pdus(nb, rack_obj, rack_name: str):
    """
    Find left and right PDUs for a rack.
    Primary convention: <rack>-left-PDU and <rack>-right-PDU.
    Fallback: devices in the rack with role 'pdu' matching left/right in name.
    """
    left_pdu = nb.dcim.devices.get(name=f"{rack_name}-left-PDU")
    right_pdu = nb.dcim.devices.get(name=f"{rack_name}-right-PDU")

    if not left_pdu or not right_pdu:
        if rack_obj:
            candidates = nb.dcim.devices.filter(rack_id=rack_obj.id, role="pdu")
            for dev in candidates:
                lname = (dev.name or "").lower()
                if not left_pdu and ("left" in lname or lname.endswith("-l")):
                    left_pdu = dev
                elif not right_pdu and ("right" in lname or lname.endswith("-r")):
                    right_pdu = dev

    return left_pdu, right_pdu


def get_pdu_input_port(nb, pdu):
    """Return the first power port (input/inlet) on the PDU device."""
    if not pdu:
        return None
    ports = list(nb.dcim.power_ports.filter(device_id=pdu.id))
    return ports[0] if ports else None


def find_upstream_ups_for_busway(nb, busway_dev):
    """
    Trace from a Busway device up its connected power cables/ports to find an upstream UPS device name.
    Returns UPS device name or None if not found.
    """
    if not busway_dev:
        return None

    bw_id = getattr(busway_dev, "id", None)
    if not bw_id:
        return None

    # Check power ports on the busway first (e.g., feed/input ports cabled to UPS outlets)
    for port in nb.dcim.power_ports.filter(device_id=bw_id):
        cable_id = getattr(getattr(port, "cable", None), "id", None)
        if not cable_id:
            continue
        cable = nb.dcim.cables.get(cable_id)
        if not cable:
            continue
        terms = (getattr(cable, "a_terminations", []) or []) + (
            getattr(cable, "b_terminations", []) or []
        )
        for term in terms:
            if term.object_type == "dcim.poweroutlet":
                outlet = nb.dcim.power_outlets.get(term.object_id)
                dev = getattr(outlet, "device", None) if outlet else None
                if dev and getattr(dev, "id", None) != bw_id:
                    dev_name = getattr(dev, "name", "") or ""
                    role_slug = (getattr(getattr(dev, "role", None), "slug", "") or "").lower()
                    if "ups" in dev_name.lower() or "ups" in role_slug:
                        return dev_name
            elif term.object_type == "dcim.powerport":
                other_port = nb.dcim.power_ports.get(term.object_id)
                dev = getattr(other_port, "device", None) if other_port else None
                if dev and getattr(dev, "id", None) != bw_id:
                    dev_name = getattr(dev, "name", "") or ""
                    role_slug = (getattr(getattr(dev, "role", None), "slug", "") or "").lower()
                    if "ups" in dev_name.lower() or "ups" in role_slug:
                        return dev_name

    # Fallback: check power outlets on the busway in case cabling was reversed
    for outlet in nb.dcim.power_outlets.filter(device_id=bw_id):
        cable_id = getattr(getattr(outlet, "cable", None), "id", None)
        if not cable_id:
            continue
        cable = nb.dcim.cables.get(cable_id)
        if not cable:
            continue
        terms = (getattr(cable, "a_terminations", []) or []) + (
            getattr(cable, "b_terminations", []) or []
        )
        for term in terms:
            if term.object_type == "dcim.powerport":
                other_port = nb.dcim.power_ports.get(term.object_id)
                dev = getattr(other_port, "device", None) if other_port else None
                if dev and getattr(dev, "id", None) != bw_id:
                    dev_name = getattr(dev, "name", "") or ""
                    role_slug = (getattr(getattr(dev, "role", None), "slug", "") or "").lower()
                    if "ups" in dev_name.lower() or "ups" in role_slug:
                        return dev_name

    return None


def trace_power_path(nb, pdu, rack_name: str, side: str) -> str:
    """
    Build informative power path string:
    e.g. A01-L -> Busway-A -> UPS-A, A01-L -> Busway-A -> —, or — if unconnected.
    Informational only; does not fail audit on its own.
    """
    tapoff_label = f"{rack_name}-{side}"
    if not pdu:
        return "—"

    in_port = get_pdu_input_port(nb, pdu)
    if not in_port:
        return "—"

    cable_id = getattr(getattr(in_port, "cable", None), "id", None)
    if not cable_id:
        return "—"

    cable = nb.dcim.cables.get(cable_id)
    if not cable:
        return "—"

    terms = (getattr(cable, "a_terminations", []) or []) + (
        getattr(cable, "b_terminations", []) or []
    )
    for term in terms:
        if term.object_type == "dcim.poweroutlet":
            outlet = nb.dcim.power_outlets.get(term.object_id)
            if outlet:
                outlet_name = getattr(outlet, "name", "") or tapoff_label
                bw_dev = getattr(outlet, "device", None)
                bw_id = getattr(bw_dev, "id", None) if bw_dev else None
                full_bw = nb.dcim.devices.get(bw_id) if bw_id else bw_dev
                bw_name = getattr(full_bw, "name", "") if full_bw else ""
                if not bw_name:
                    return "—"

                ups_name = find_upstream_ups_for_busway(nb, full_bw)
                if ups_name:
                    return f"{outlet_name} -> {bw_name} -> {ups_name}"
                return f"{outlet_name} -> {bw_name} -> —"

    return "—"


def collect_pdu_loads_kw(nb, pdu):
    """
    Sum draw (in kW) of active non-ignored downstream devices cabled to this PDU's outlets.
    Returns (total_kw, contributors, missing_draw_list).
    """
    if not pdu:
        return 0.0, [], []

    total_va = 0.0
    contributors = []
    missing_draw = []

    for outlet in nb.dcim.power_outlets.filter(device_id=pdu.id):
        cable_id = getattr(getattr(outlet, "cable", None), "id", None)
        if not cable_id:
            continue

        cable = nb.dcim.cables.get(cable_id)
        if not cable:
            continue

        terms = (getattr(cable, "a_terminations", []) or []) + (
            getattr(cable, "b_terminations", []) or []
        )
        for term in terms:
            if term.object_type == "dcim.poweroutlet" and term.object_id == outlet.id:
                continue
            if term.object_type == "dcim.powerport":
                port = nb.dcim.power_ports.get(term.object_id)
                if not port:
                    continue

                dev_id = getattr(getattr(port, "device", None), "id", None)
                dev = nb.dcim.devices.get(dev_id) if dev_id else None
                dev_name = getattr(dev, "name", f"device-{dev_id}")
                role_name = getattr(getattr(dev, "role", None), "name", "Unknown")
                port_name = getattr(port, "name", f"port-{port.id}")

                if is_ignored_or_blade(dev):
                    continue

                va, is_missing = get_port_va(port)
                kw = va / 1000.0
                total_va += va
                contributors.append({
                    "device_name": dev_name,
                    "role_name": role_name,
                    "port_name": port_name,
                    "kw": kw,
                })
                if is_missing:
                    missing_draw.append(f"{dev_name} ({role_name}) [{port_name}]")

    return total_va / 1000.0, contributors, missing_draw


FIELDNAMES = [
    "Rack",
    "Row",
    "Pod",
    "Room",
    "Site",
    "PDUs",
    "Left_kW",
    "Right_kW",
    "Total_kW",
    "Utilization_%",
    "Left_Power_Path",
    "Right_Power_Path",
    "Status",
]


def write_csv_report(csv_path: str, rows: list):
    parent_dir = os.path.dirname(csv_path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Audit DC1 rack power utilization in kW, 80% 2N threshold, and UPS power path."
    )
    parser.add_argument(
        "--csv",
        dest="csv_path",
        default=None,
        help="Optional path to write CSV report (e.g. reports/power_audit.csv)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Also exit with code 1 when NO REDUNDANCY is present",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    url = os.environ.get("NETBOX_API") or os.environ.get("NETBOX_URL")
    token = os.environ.get("NETBOX_TOKEN")
    if not url or not token:
        print("ERROR: NETBOX_API (or NETBOX_URL) and NETBOX_TOKEN must be set.", file=sys.stderr)
        sys.exit(2)

    verify_ssl = os.environ.get("NETBOX_SSL_VERIFY", "true").lower() not in ("0", "false", "no")
    nb = pynetbox.api(url, token=token)
    nb.http_session.verify = verify_ssl

    header = " | ".join([
        f"{'Rack':<5}",
        f"{'Row':<8}",
        f"{'Pod':<8}",
        f"{'Room':<14}",
        f"{'Site':<8}",
        f"{'PDUs':>4}",
        f"{'Left_kW':>8}",
        f"{'Right_kW':>9}",
        f"{'Total_kW':>9}",
        f"{'Utilization_%':>13}",
        f"{'Left_Power_Path':<28}",
        f"{'Right_Power_Path':<28}",
        f"{'Status'}",
    ])
    print(header)
    print("-" * len(header))

    overload_racks = []
    no_redundancy_racks = []
    missing_draw_notes = []
    table_rows = []

    for rack in RACKS:
        rack_obj = nb.dcim.racks.get(name=rack)
        row_val, pod_val, room_val, site_val = get_location_hierarchy(nb, rack_obj)

        left_pdu, right_pdu = find_rack_pdus(nb, rack_obj, rack)
        pdu_count = (1 if left_pdu else 0) + (1 if right_pdu else 0)

        left_path = trace_power_path(nb, left_pdu, rack, "L")
        right_path = trace_power_path(nb, right_pdu, rack, "R")

        left_kw, l_contrib, l_missing = collect_pdu_loads_kw(nb, left_pdu)
        right_kw, r_contrib, r_missing = collect_pdu_loads_kw(nb, right_pdu)
        total_kw = left_kw + right_kw

        if pdu_count == 0:
            util_pct = 0.00
        else:
            util_pct = (total_kw / PDU_CAPACITY_KW) * 100.0

        is_overload = (
            total_kw > SAFE_MAX_KW
            or left_kw > SAFE_MAX_KW
            or right_kw > SAFE_MAX_KW
        )
        is_no_redundancy = pdu_count < 2

        status_parts = []
        if is_overload:
            status_parts.append("OVERLOAD (>80%)")
        if is_no_redundancy:
            status_parts.append("NO REDUNDANCY")
        status_str = ", ".join(status_parts) if status_parts else "OK"

        if is_overload:
            overload_racks.append({
                "rack": rack,
                "left_kw": left_kw,
                "right_kw": right_kw,
                "total_kw": total_kw,
                "util_pct": util_pct,
                "status": status_str,
                "left_items": l_contrib,
                "right_items": r_contrib,
            })
        if is_no_redundancy:
            no_redundancy_racks.append((rack, pdu_count, status_str))

        for item in l_missing:
            missing_draw_notes.append(f"{rack} [Left PDU]: {item}")
        for item in r_missing:
            missing_draw_notes.append(f"{rack} [Right PDU]: {item}")

        row_dict = {
            "Rack": rack,
            "Row": row_val,
            "Pod": pod_val,
            "Room": room_val,
            "Site": site_val,
            "PDUs": pdu_count,
            "Left_kW": f"{left_kw:.2f}",
            "Right_kW": f"{right_kw:.2f}",
            "Total_kW": f"{total_kw:.2f}",
            "Utilization_%": f"{util_pct:.2f}",
            "Left_Power_Path": left_path,
            "Right_Power_Path": right_path,
            "Status": status_str,
        }
        table_rows.append(row_dict)

        print(" | ".join([
            f"{rack:<5}",
            f"{row_val:<8}",
            f"{pod_val:<8}",
            f"{room_val:<14}",
            f"{site_val:<8}",
            f"{pdu_count:>4}",
            f"{left_kw:>8.2f}",
            f"{right_kw:>9.2f}",
            f"{total_kw:>9.2f}",
            f"{util_pct:>12.2f}%",
            f"{left_path:<28}",
            f"{right_path:<28}",
            f"{status_str}",
        ]))

    if overload_racks:
        print("\n=== DRILL-DOWN: RACKS OVER 80% (17.60 kW) ===")
        for r in overload_racks:
            print(
                f"\nRack {r['rack']} | Total: {r['total_kw']:.2f} kW "
                f"(Left: {r['left_kw']:.2f} kW, Right: {r['right_kw']:.2f} kW) | "
                f"Util: {r['util_pct']:.2f}% | Status: {r['status']}"
            )
            print("  Left PDU consumers:")
            for c in r["left_items"]:
                print(f"    - {c['device_name']} ({c['role_name']}) [{c['port_name']}]: {c['kw']:.2f} kW")
            print("  Right PDU consumers:")
            for c in r["right_items"]:
                print(f"    - {c['device_name']} ({c['role_name']}) [{c['port_name']}]: {c['kw']:.2f} kW")

    if missing_draw_notes:
        print("\n=== [INFO / MISSING DRAW] ===")
        for note in missing_draw_notes:
            print(f"  - {note}")

    if args.csv_path:
        write_csv_report(args.csv_path, table_rows)
        print(f"\nCSV report written to: {args.csv_path}")

    if overload_racks:
        sys.exit(1)
    if args.strict and no_redundancy_racks:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()