#!/usr/bin/env python3
"""Stage 7: configure NetBox Topology Views icons, A/B cable colors and layouts.

Idempotently prepares clean, engineering-grade power-distribution views in the
`netbox_topology_views` plugin without manual dragging or external icon uploads:

1. Maps every DC1 DeviceRole (plus PowerPanel and PowerFeed) to the built-in
   SVG icons shipped in `netbox_topology_views/img/` via the plugin's
   `/api/plugins/netbox_topology_views/images/save/` endpoint.
2. Colors power cables by feed side so Side A renders in Blue (`#2196f3`) and
   Side B renders in Green (`#4caf50`) on the topology canvas.
3. Builds two pixel-aligned Coordinate Groups via the plugin's REST API:
   - `DC1-Rack-A02-2N-Power` (or `--rack <NAME>`): 6-tier end-to-end 2N power
     path from `Power-A`/`Power-B` -> `Power-To-UPS-A/B` -> `UPS-A/B` ->
     `BUSWAY-A/B` -> `<rack>-left/right-PDU` -> every powered device in that rack.
   - `DC1-Power-Backbone`: facility-wide 2N backbone across all 16 racks
     (`A01`-`A08`, `B01`-`B08`), Side A on top and Side B on bottom.
4. Prints two direct one-click URLs with all filter parameters pre-filled.

Usage (from the repo root, with the venv active):
    python scripts/configure_topology_views.py
    python scripts/configure_topology_views.py --rack A01
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pynetbox
import requests
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

SIDE_A_COLOR = "2196f3"  # Blue
SIDE_B_COLOR = "4caf50"  # Green

# DeviceRole slug -> built-in SVG filename in netbox_topology_views/img/
ROLE_ICON_MAP = {
    "power": "ups.svg",
    "core-switch": "core-switch.svg",
    "access-switch": "access-switch.svg",
    "rack-server": "server.svg",
    "blade-chassis": "storage.svg",
    "blade": "server.svg",
    "odf": "fo-patch-panel.svg",
    "patch-panel": "patch-panel.svg",
    "kvm-switch": "kvm-over-ip.svg",
    "kvm-console": "kvm.svg",
}

# ContentType (app_label, model) -> built-in SVG filename
MODEL_ICON_MAP = {
    ("dcim", "powerpanel"): "power-panel.svg",
    ("dcim", "powerfeed"): "power-units.svg",
}


class Counters:
    """Tallies how many objects were created, updated or left unchanged."""

    def __init__(self) -> None:
        self.created = 0
        self.updated = 0
        self.unchanged = 0

    def report(self, label: str) -> None:
        print(
            f"{label}: {self.created} created, {self.updated} updated, "
            f"{self.unchanged} unchanged."
        )


def fail(message: str) -> None:
    """Print a one-line failure reason and exit non-zero."""
    print(f"[FAIL] {message}")
    sys.exit(1)


def connect() -> tuple[pynetbox.api, requests.Session, str]:
    """Build both a pynetbox client and a raw REST session from .env."""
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

    session = requests.Session()
    session.verify = verify
    auth_scheme = "Bearer" if token.startswith("nbt_") else "Token"
    session.headers.update(
        {
            "Authorization": f"{auth_scheme} {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
    )
    return nb, session, url


def classify_cable_side(cable: Any) -> str | None:
    """Return 'A', 'B', or None if `cable` is not part of the A/B power chain."""
    endpoints: list[str] = []
    for attr in ("a_terminations", "b_terminations"):
        terms = getattr(cable, attr, None) or []
        for term in terms:
            name = getattr(term, "name", "") or ""
            endpoints.append(name)
            dev = getattr(term, "device", None)
            if dev is not None:
                endpoints.append(getattr(dev, "name", "") or "")

    joined = " ".join(endpoints)
    side_a_markers = ("Power-To-UPS-A", "UPS-A", "BUSWAY-A", "Busway-A", "-left-PDU")
    side_b_markers = ("Power-To-UPS-B", "UPS-B", "BUSWAY-B", "Busway-B", "-right-PDU")

    if any(marker in joined for marker in side_a_markers):
        return "A"
    if any(marker in joined for marker in side_b_markers):
        return "B"
    return None


def color_power_cables(nb: pynetbox.api, counters: Counters) -> None:
    """Color Side-A power cables Blue and Side-B power cables Green."""
    for cable in nb.dcim.cables.all():
        side = classify_cable_side(cable)
        if side is None:
            continue
        wanted_color = SIDE_A_COLOR if side == "A" else SIDE_B_COLOR
        current_color = (getattr(cable, "color", "") or "").lower()
        if current_color == wanted_color:
            counters.unchanged += 1
        else:
            cable.update({"color": wanted_color})
            counters.updated += 1


def find_content_type_id(
    session: requests.Session, base_url: str, app_label: str, model: str
) -> int | None:
    """Look up Django ContentType PK via NetBox 4.x `/api/core/object-types/`."""
    for endpoint in ("/api/core/object-types/", "/api/extras/object-types/"):
        resp = session.get(
            f"{base_url}{endpoint}",
            params={"app_label": app_label, "model": model},
            timeout=15,
        )
        if resp.ok:
            results = resp.json().get("results", [])
            if results:
                return int(results[0]["id"])
    return None


def configure_role_icons(
    nb: pynetbox.api, session: requests.Session, base_url: str
) -> None:
    """Map DC1 DeviceRoles + PowerPanel/PowerFeed to built-in plugin SVG icons."""
    payload: dict[str, str] = {}
    for role in nb.dcim.device_roles.all():
        icon = ROLE_ICON_MAP.get(role.slug)
        if icon:
            payload[str(role.id)] = f"/static/netbox_topology_views/img/{icon}"

    for (app_label, model), icon in MODEL_ICON_MAP.items():
        ct_id = find_content_type_id(session, base_url, app_label, model)
        if ct_id is not None:
            payload[f"ct{ct_id}"] = f"/static/netbox_topology_views/img/{icon}"

    resp = session.post(
        f"{base_url}/api/plugins/netbox_topology_views/images/save/",
        json=payload,
        timeout=15,
    )
    if not resp.ok:
        print(
            f"[WARN] Could not save role icons ({resp.status_code}: {resp.text}). "
            "Did you restart NetBox after updating static_image_directory in plugins.py?"
        )
        return
    print(f"Role icons: mapped {len(payload)} roles/models to built-in SVG icons.")


def ensure_coord_group(
    session: requests.Session,
    base_url: str,
    name: str,
    description: str,
    counters: Counters,
) -> int:
    """Get or create a Topology Views CoordinateGroup by name and return its ID."""
    api = f"{base_url}/api/plugins/netbox_topology_views/coordinate-groups/"
    resp = session.get(api, params={"name": name}, timeout=15)
    resp.raise_for_status()
    results = [row for row in resp.json().get("results", []) if row["name"] == name]
    if results:
        group = results[0]
        if (group.get("description") or "") != description:
            patch = session.patch(
                f"{api}{group['id']}/", json={"description": description}, timeout=15
            )
            patch.raise_for_status()
            counters.updated += 1
        else:
            counters.unchanged += 1
        return int(group["id"])

    create = session.post(
        api, json={"name": name, "description": description}, timeout=15
    )
    create.raise_for_status()
    counters.created += 1
    return int(create.json()["id"])


def upsert_coord(
    session: requests.Session,
    base_url: str,
    endpoint_slug: str,
    group_id: int,
    entity_id: int,
    x: int,
    y: int,
    counters: Counters,
) -> None:
    """Create or update (x, y) in `coordinate`, `powerpanelcoordinate`, or `powerfeedcoordinate`."""
    api = f"{base_url}/api/plugins/netbox_topology_views/{endpoint_slug}/"
    resp = session.get(
        api, params={"group": group_id, "device": entity_id}, timeout=15
    )
    resp.raise_for_status()
    results = resp.json().get("results", [])
    if results:
        row = results[0]
        if int(row["x"]) == x and int(row["y"]) == y:
            counters.unchanged += 1
            return
        patch = session.patch(
            f"{api}{row['id']}/", json={"x": x, "y": y}, timeout=15
        )
        patch.raise_for_status()
        counters.updated += 1
        return

    create = session.post(
        api,
        json={"group": group_id, "device": entity_id, "x": x, "y": y},
        timeout=15,
    )
    create.raise_for_status()
    counters.created += 1


def find_first_by_names(endpoint: Any, names: tuple[str, ...]) -> Any:
    """Look up a NetBox object trying a list of case variants."""
    for candidate in names:
        obj = endpoint.get(name=candidate)
        if obj is not None:
            return obj
    fail(f"Required NetBox object not found (tried {names})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rack",
        default="A02",
        help="Rack name for the single-rack end-to-end 2N power topology view (default: A02)",
    )
    args = parser.parse_args()
    rack_name = args.rack.strip().upper()

    nb, session, base_url = connect()

    cable_counters = Counters()
    group_counters = Counters()
    coord_counters = Counters()

    # 1. Map built-in SVG icons + color Side A (blue) / Side B (green) cables
    configure_role_icons(nb, session, base_url)
    color_power_cables(nb, cable_counters)
    cable_counters.report("Power cable A/B colors")

    # Resolve core A/B power objects
    panel_a = find_first_by_names(nb.dcim.power_panels, ("Power-A",))
    panel_b = find_first_by_names(nb.dcim.power_panels, ("Power-B",))
    feed_a = find_first_by_names(nb.dcim.power_feeds, ("Power-To-UPS-A",))
    feed_b = find_first_by_names(nb.dcim.power_feeds, ("Power-To-UPS-B",))
    ups_a = find_first_by_names(nb.dcim.devices, ("UPS-A",))
    ups_b = find_first_by_names(nb.dcim.devices, ("UPS-B",))
    busway_a = find_first_by_names(nb.dcim.devices, ("BUSWAY-A", "Busway-A"))
    busway_b = find_first_by_names(nb.dcim.devices, ("BUSWAY-B", "Busway-B"))
    power_role = nb.dcim.device_roles.get(slug="power")
    if power_role is None:
        fail("DeviceRole 'power' not found.")

    # ------------------------------------------------------------------
    # Layout 1: Single-rack end-to-end 2N power chain (e.g. Rack A02)
    # ------------------------------------------------------------------
    rack_obj = nb.dcim.racks.get(name=rack_name)
    if rack_obj is None:
        fail(f"Rack {rack_name!r} not found in NetBox.")

    left_pdu = find_first_by_names(nb.dcim.devices, (f"{rack_name}-left-PDU",))
    right_pdu = find_first_by_names(nb.dcim.devices, (f"{rack_name}-right-PDU",))

    # Include only rack devices that actually have power ports (skip passive ODF/patch panels/child blades)
    powered_roles = {
        "core-switch",
        "access-switch",
        "rack-server",
        "blade-chassis",
        "kvm-switch",
        "kvm-console",
    }
    rack_devices = [
        dev
        for dev in nb.dcim.devices.filter(rack_id=rack_obj.id, status="active")
        if getattr(getattr(dev, "role", None), "slug", "") in powered_roles
        and getattr(dev, "parent_device", None) is None
    ]
    rack_devices.sort(key=lambda d: -(float(getattr(d, "position", 0) or 0)))

    rack_group_name = f"DC1-Rack-{rack_name}-2N-Power"
    rack_group_id = ensure_coord_group(
        session,
        base_url,
        rack_group_name,
        f"End-to-end 2N Active-Active power chain from Power-A/B to Rack {rack_name} devices",
        group_counters,
    )

    y_side_a = -220
    y_side_b = 220
    upsert_coord(session, base_url, "powerpanelcoordinate", rack_group_id, panel_a.id, -650, y_side_a, coord_counters)
    upsert_coord(session, base_url, "powerpanelcoordinate", rack_group_id, panel_b.id, -650, y_side_b, coord_counters)
    upsert_coord(session, base_url, "powerfeedcoordinate", rack_group_id, feed_a.id, -410, y_side_a, coord_counters)
    upsert_coord(session, base_url, "powerfeedcoordinate", rack_group_id, feed_b.id, -410, y_side_b, coord_counters)
    upsert_coord(session, base_url, "coordinate", rack_group_id, ups_a.id, -170, y_side_a, coord_counters)
    upsert_coord(session, base_url, "coordinate", rack_group_id, ups_b.id, -170, y_side_b, coord_counters)
    upsert_coord(session, base_url, "coordinate", rack_group_id, busway_a.id, 70, y_side_a, coord_counters)
    upsert_coord(session, base_url, "coordinate", rack_group_id, busway_b.id, 70, y_side_b, coord_counters)
    upsert_coord(session, base_url, "coordinate", rack_group_id, left_pdu.id, 320, y_side_a, coord_counters)
    upsert_coord(session, base_url, "coordinate", rack_group_id, right_pdu.id, 320, y_side_b, coord_counters)

    count = max(len(rack_devices), 1)
    spacing = 115
    start_y = -int(((count - 1) * spacing) / 2)
    for idx, dev in enumerate(rack_devices):
        upsert_coord(
            session,
            base_url,
            "coordinate",
            rack_group_id,
            dev.id,
            660,
            start_y + idx * spacing,
            coord_counters,
        )

    # ------------------------------------------------------------------
    # Layout 2: Full DC1 2N Power Backbone (all 32 Rack PDUs across 16 racks)
    # ------------------------------------------------------------------
    backbone_group_id = ensure_coord_group(
        session,
        base_url,
        "DC1-Power-Backbone",
        "Facility-wide 2N power distribution: Power-A/B -> Feeds -> UPS-A/B -> Busway-A/B -> 32 Rack PDUs",
        group_counters,
    )

    # Vertical top-to-bottom spine for Side A (top) and Side B (bottom)
    upsert_coord(session, base_url, "powerpanelcoordinate", backbone_group_id, panel_a.id, -700, -340, coord_counters)
    upsert_coord(session, base_url, "powerfeedcoordinate", backbone_group_id, feed_a.id, -470, -340, coord_counters)
    upsert_coord(session, base_url, "coordinate", backbone_group_id, ups_a.id, -240, -340, coord_counters)
    upsert_coord(session, base_url, "coordinate", backbone_group_id, busway_a.id, 0, -340, coord_counters)

    upsert_coord(session, base_url, "powerpanelcoordinate", backbone_group_id, panel_b.id, -700, 340, coord_counters)
    upsert_coord(session, base_url, "powerfeedcoordinate", backbone_group_id, feed_b.id, -470, 340, coord_counters)
    upsert_coord(session, base_url, "coordinate", backbone_group_id, ups_b.id, -240, 340, coord_counters)
    upsert_coord(session, base_url, "coordinate", backbone_group_id, busway_b.id, 0, 340, coord_counters)

    rack_names = [f"{row}{num:02d}" for row in ("A", "B") for num in range(1, 9)]
    col_spacing = 155
    x_offset_start = -int((7 * col_spacing) / 2) + 260
    for idx, rname in enumerate(rack_names):
        col = idx % 8
        subrow = idx // 8  # 0 for Row A (A01..A08), 1 for Row B (B01..B08)
        x_pos = x_offset_start + col * col_spacing

        lpdu = nb.dcim.devices.get(name=f"{rname}-left-PDU")
        rpdu = nb.dcim.devices.get(name=f"{rname}-right-PDU")
        if lpdu is not None:
            upsert_coord(
                session,
                base_url,
                "coordinate",
                backbone_group_id,
                lpdu.id,
                x_pos,
                -220 + subrow * 115,
                coord_counters,
            )
        if rpdu is not None:
            upsert_coord(
                session,
                base_url,
                "coordinate",
                backbone_group_id,
                rpdu.id,
                x_pos,
                220 - subrow * 115,
                coord_counters,
            )

    group_counters.report("CoordinateGroup")
    coord_counters.report("Node coordinates")

    # Build direct one-click Topology Views URLs
    rack_view_device_ids = [
        ups_a.id,
        ups_b.id,
        busway_a.id,
        busway_b.id,
        left_pdu.id,
        right_pdu.id,
        *[d.id for d in rack_devices],
    ]
    rack_query = urlencode(
        [
            *[("id", str(did)) for did in rack_view_device_ids],
            ("group", str(rack_group_id)),
            ("show_cables", "True"),
            ("show_power", "True"),
            ("show_neighbors", "False"),
            ("show_unconnected", "False"),
            ("straight_cables", "True"),
            ("node_label_items", "devicename"),
        ]
    )
    backbone_query = urlencode(
        [
            ("role_id", str(power_role.id)),
            ("group", str(backbone_group_id)),
            ("show_cables", "True"),
            ("show_power", "True"),
            ("show_neighbors", "False"),
            ("show_unconnected", "False"),
            ("straight_cables", "True"),
            ("node_label_items", "devicename"),
        ]
    )

    print("\n======================================================================")
    print("Open either ready-made 2N Power Topology View in your browser:")
    print(f"\n1. End-to-End 2N Power Chain (Power-A/B -> UPS -> Busway -> PDU -> Rack {rack_name}):")
    print(f"   {base_url}/plugins/netbox_topology_views/topology/?{rack_query}")
    print("\n2. Facility-Wide DC1 Power Backbone (All 16 Racks / 32 PDUs):")
    print(f"   {base_url}/plugins/netbox_topology_views/topology/?{backbone_query}")
    print("======================================================================")


if __name__ == "__main__":
    main()
