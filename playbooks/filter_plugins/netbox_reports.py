"""Stage 5: Jinja filters that turn raw NetBox REST API JSON (already
fetched by each report playbook's `uri` tasks) into a ready CSV string and
a pass/fail verdict. No device connections happen here or anywhere in
Stage 5 - this only reshapes data NetBox already has.
"""

from __future__ import annotations

import csv
import io


def _to_csv(header: list[str], rows: list[list]) -> str:
    """Render `header` + `rows` as RFC-4180 CSV text."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def _location_ancestry(locations_by_id: dict[int, dict], location: dict | None) -> list[str]:
    """Walk `location`'s parent chain up to the root, returning names
    root-first (e.g. ["DC01", "Server-Room-01", "POD-1", "ROW-A"])."""
    names = []
    location_id = location["id"] if location else None
    while location_id is not None:
        found = locations_by_id.get(location_id)
        if found is None:
            break
        names.append(found["name"])
        parent = found.get("parent")
        location_id = parent["id"] if parent else None
    names.reverse()
    return names


LOCATION_COLUMNS = ["Site", "DC", "Server Room", "POD", "Row", "Rack"]


def _location_columns(
    locations_by_id: dict[int, dict],
    site: dict | None,
    location: dict | None,
    rack_name: str | None = None,
) -> list[str]:
    """One value per level of docs/design.md section 2's hierarchy - Site,
    DC, Server Room, POD, Row, Rack - for a Device or Rack. This lab's
    Location tree is a fixed 4-deep nesting under Site (DC01 ->
    Server-Room-01 -> POD-n -> ROW-x), so ancestry position maps directly
    to a column; a Device with no rack (the UPS/Busway site equipment) or
    whose Location sits above ROW level is blank from that column on."""
    ancestry = _location_ancestry(locations_by_id, location)
    ancestry += [""] * (4 - len(ancestry))
    return [(site or {}).get("name", ""), *ancestry[:4], rack_name or ""]


def power_redundancy_report(devices: list[dict], power_ports: list[dict], locations: list[dict]) -> dict:
    """Flag Devices whose power ports aren't split evenly across the rack's
    left/right PDU, or that have only one power port at all (no redundancy).
    Only Devices with at least one power port are considered; a Device with
    none isn't meant to be dual-corded and is out of scope for this report.
    The Power role itself (UPS/Busway/Rack PDU) is also out of scope - each
    side's PDU is deliberately single-fed from its own side's Power Feed,
    not split across two PDUs (see docs/design.md section 4)."""
    locations_by_id = {location["id"]: location for location in locations}
    ports_by_device: dict[int, list[dict]] = {}
    for port in power_ports:
        ports_by_device.setdefault(port["device"]["id"], []).append(port)

    rows = []
    for device in devices:
        role = device.get("role") or {}
        if role.get("slug") == "power":
            continue

        ports = ports_by_device.get(device["id"], [])
        if not ports:
            continue

        left = right = 0
        for port in ports:
            peers = port.get("link_peers") or []
            peer_device = peers[0].get("device") if peers else None
            peer_name = peer_device["name"] if peer_device else ""
            if peer_name.endswith("-left-PDU"):
                left += 1
            elif peer_name.endswith("-right-PDU"):
                right += 1

        total = len(ports)
        issues = []
        if total == 1:
            issues.append("no redundancy (single power port)")
        elif left != right:
            issues.append(f"uneven PDU split ({left} left / {right} right)")
        if left + right != total:
            issues.append(f"{total - left - right} port(s) not cabled to a recognized PDU")

        if issues:
            rack = device.get("rack") or {}
            location_columns = _location_columns(
                locations_by_id, device.get("site"), device.get("location"), rack.get("name")
            )
            rows.append(
                [
                    device["name"],
                    *location_columns,
                    role.get("name", ""),
                    "; ".join(issues),
                    total,
                    left,
                    right,
                ]
            )

    rows.sort(key=lambda row: row[0])
    header = ["Device", *LOCATION_COLUMNS, "Role", "Issue", "Power Ports", "Left Count", "Right Count"]
    return {"csv": _to_csv(header, rows), "problem_count": len(rows)}


def rack_weight_report(
    racks: list[dict], devices: list[dict], device_types: list[dict], locations: list[dict]
) -> dict:
    """Sum each rack's equipment weight (DeviceType.weight, not NetBox's own
    rack.weight which adds the rack's self-weight) against the rack's own
    max_weight (resolved from its RackType), and flag racks at/over 80% or
    with any Device whose DeviceType has no weight at all."""
    locations_by_id = {location["id"]: location for location in locations}
    weight_by_type_id = {dt["id"]: dt.get("weight") for dt in device_types}

    devices_by_rack: dict[int, list[dict]] = {}
    for device in devices:
        rack = device.get("rack")
        if rack:
            devices_by_rack.setdefault(rack["id"], []).append(device)

    rows = []
    for rack in racks:
        rack_devices = devices_by_rack.get(rack["id"], [])
        total_weight = 0.0
        missing = []
        for device in rack_devices:
            weight = weight_by_type_id.get(device["device_type"]["id"])
            if weight is None:
                missing.append(device["name"])
            else:
                total_weight += float(weight)

        max_weight = rack.get("max_weight")
        percent = (total_weight / max_weight * 100) if max_weight else None
        over_threshold = percent is not None and percent >= 80

        if over_threshold or missing:
            location_columns = _location_columns(
                locations_by_id, rack.get("site"), rack.get("location"), rack["name"]
            )
            rows.append(
                [
                    *location_columns,
                    round(total_weight, 2),
                    max_weight if max_weight is not None else "",
                    round(percent, 1) if percent is not None else "",
                    len(missing),
                    "; ".join(sorted(missing)),
                ]
            )

    rows.sort(key=lambda row: row[LOCATION_COLUMNS.index("Rack")])
    header = [
        *LOCATION_COLUMNS,
        "Equipment Weight (kg)",
        "Max Weight (kg)",
        "Percent",
        "Devices Missing Weight (count)",
        "Devices Missing Weight (list)",
    ]
    return {"csv": _to_csv(header, rows), "problem_count": len(rows)}


def data_quality_report(devices: list[dict], rules: dict, locations: list[dict]) -> dict:
    """One row per active Device, OK/MISSING for each required field that
    applies to its DeviceRole (per `rules`, keyed by role slug), N/A for a
    field that role doesn't require. Fails if any required field anywhere
    is MISSING, even though every Device - passing or not - gets a row."""
    locations_by_id = {location["id"]: location for location in locations}
    default_fields = (rules.get("default") or {}).get("requires", ["serial"])
    role_rules = rules.get("roles") or {}

    all_fields: list[str] = list(default_fields)
    for config in role_rules.values():
        for field in config.get("requires", []):
            if field not in all_fields:
                all_fields.append(field)

    rows = []
    problem_count = 0
    for device in devices:
        role = device.get("role") or {}
        required = role_rules.get(role.get("slug"), {}).get("requires", default_fields)
        rack = device.get("rack") or {}
        location_columns = _location_columns(
            locations_by_id, device.get("site"), device.get("location"), rack.get("name")
        )

        row = [
            device["name"],
            *location_columns,
            device.get("position") if device.get("position") is not None else "",
            role.get("name", ""),
        ]
        for field in all_fields:
            if field not in required:
                row.append("N/A")
                continue
            ok = bool(device.get(field))
            row.append("OK" if ok else "MISSING")
            if not ok:
                problem_count += 1
        rows.append(row)

    rows.sort(key=lambda row: row[0])
    header = ["Device", *LOCATION_COLUMNS, "Position (U)", "Role"] + [
        field.replace("_", " ").title() for field in all_fields
    ]
    return {"csv": _to_csv(header, rows), "problem_count": problem_count}


class FilterModule:
    """Ansible filter plugin entry point."""

    def filters(self):
        """Register this module's Jinja filters."""
        return {
            "power_redundancy_report": power_redundancy_report,
            "rack_weight_report": rack_weight_report,
            "data_quality_report": data_quality_report,
        }
