#!/usr/bin/env python3
"""Stage 2: idempotently build DC1's Region/Site/Location/Rack hierarchy.

Reads the hierarchy from data/sites.yml and NETBOX_URL/NETBOX_TOKEN from
.env, then creates whatever is missing in NetBox. Existing objects are
looked up by slug and left alone unless a tracked field has drifted, so a
second run reports 0 created, 0 updated.

Usage (from the repo root, with the venv active):
    python scripts/create_hierarchy.py
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pynetbox
import yaml
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent


class HierarchyError(Exception):
    """Base for failures building DC1's hierarchy from config or NetBox."""


class ConfigError(HierarchyError):
    """.env or data/sites.yml is missing or malformed."""


@dataclass(frozen=True, slots=True)
class LocationNode:
    """One Location in the hierarchy, with its racks and child Locations."""

    # name is the NetBox Location name (no POD/Row prefix; see sites.yml).
    name: str
    # slug carries the full path, so same-named Locations under different
    # parents (e.g. ROW-A under POD-1 and under POD-2) never collide.
    slug: str
    # racks are the names of Racks that live directly in this Location.
    racks: tuple[str, ...]
    # children are nested Locations one level down.
    children: tuple["LocationNode", ...]


@dataclass(frozen=True, slots=True)
class RackDefaults:
    """Physical defaults applied to every Stage 2 rack."""

    status: str
    # form_factor is NetBox's rack frame/cabinet choice field, e.g. "4-post-frame"
    # (not to be confused with Rack.rack_type, a separate FK to a type template).
    form_factor: str
    width: int
    u_height: int


@dataclass(slots=True)
class Summary:
    """Tally of create/update/unchanged outcomes for one object type."""

    created: int = field(default=0)
    updated: int = field(default=0)
    unchanged: int = field(default=0)

    def record(self, outcome: str) -> None:
        """Increment the counter named by outcome ("created"/"updated"/"unchanged")."""
        setattr(self, outcome, getattr(self, outcome) + 1)


def fail(message: str) -> None:
    """Print a one-line failure and exit, matching scripts/check_netbox.py."""
    print(f"[FAIL] {message}")
    sys.exit(1)


def load_config() -> tuple[str, str, bool]:
    """Return (url, token, ssl_verify) from .env, failing on anything unusable."""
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
        fail("NETBOX_TOKEN in .env is still the placeholder. Paste the token you created in NetBox.")
    return url, token, verify


def _parse_location(raw: dict[str, Any]) -> LocationNode:
    """Recursively build a LocationNode tree from one data/sites.yml mapping."""
    children = tuple(_parse_location(child) for child in raw.get("children", []))
    racks = tuple(raw.get("racks", []))
    return LocationNode(name=raw["name"], slug=raw["slug"], racks=racks, children=children)


def load_hierarchy(path: Path) -> tuple[dict[str, str], dict[str, str], RackDefaults, tuple[LocationNode, ...]]:
    """Parse data/sites.yml into (region, site, rack_defaults, top-level locations)."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError) as exc:
        raise ConfigError(f"could not read {path}: {exc}") from exc

    try:
        region = raw["region"]
        site = raw["site"]
        rack_defaults = RackDefaults(**raw["rack_defaults"])
        locations = tuple(_parse_location(node) for node in raw["locations"])
    except KeyError as exc:
        raise ConfigError(f"{path} is missing required key {exc}") from exc
    return region, site, rack_defaults, locations


def apply_fields(existing: Record, desired: dict[str, Any], summary: Summary) -> Record:
    """Update any field on existing that differs from desired; record the outcome."""
    changed = False
    for key, value in desired.items():
        current: Any = getattr(existing, key)
        if hasattr(current, "value"):  # choice field, e.g. status
            current = current.value
        elif hasattr(current, "id"):  # related object, e.g. region/site/parent
            current = current.id
        if current != value:
            setattr(existing, key, value)
            changed = True
    if changed:
        existing.save()
    summary.record("updated" if changed else "unchanged")
    return existing


def ensure_region(nb: pynetbox.api, name: str, slug: str, summary: Summary) -> Record:
    """Create the Region if it's missing, else leave it (or fix a renamed field)."""
    desired = {"name": name, "slug": slug}
    existing = nb.dcim.regions.get(slug=slug)
    if existing is None:
        summary.record("created")
        return nb.dcim.regions.create(**desired)
    return apply_fields(existing, desired, summary)


def ensure_site(nb: pynetbox.api, name: str, slug: str, status: str, region_id: int, summary: Summary) -> Record:
    """Create the Site under region_id if it's missing, else reconcile its fields."""
    desired = {"name": name, "slug": slug, "status": status, "region": region_id}
    existing = nb.dcim.sites.get(slug=slug)
    if existing is None:
        summary.record("created")
        return nb.dcim.sites.create(**desired)
    return apply_fields(existing, desired, summary)


def ensure_location(
    nb: pynetbox.api, name: str, slug: str, site_id: int, parent_id: int | None, summary: Summary
) -> Record:
    """Create the Location under parent_id if it's missing, else reconcile its fields."""
    desired: dict[str, Any] = {"name": name, "slug": slug, "site": site_id, "status": "active", "parent": parent_id}
    existing = nb.dcim.locations.get(slug=slug)
    if existing is None:
        summary.record("created")
        return nb.dcim.locations.create(**desired)
    return apply_fields(existing, desired, summary)


def ensure_rack(
    nb: pynetbox.api, name: str, site_id: int, location_id: int, defaults: RackDefaults, summary: Summary
) -> Record:
    """Create the Rack (looked up by site + name) if it's missing, else reconcile it."""
    desired = {
        "name": name,
        "site": site_id,
        "location": location_id,
        "status": defaults.status,
        "form_factor": defaults.form_factor,
        "width": defaults.width,
        "u_height": defaults.u_height,
    }
    existing = nb.dcim.racks.get(site_id=site_id, name=name)
    if existing is None:
        summary.record("created")
        return nb.dcim.racks.create(**desired)
    return apply_fields(existing, desired, summary)


def provision_locations(
    nb: pynetbox.api,
    nodes: tuple[LocationNode, ...],
    site_id: int,
    parent_id: int | None,
    defaults: RackDefaults,
    location_summary: Summary,
    rack_summary: Summary,
) -> None:
    """Recursively create/reconcile every Location and Rack under parent_id."""
    for node in nodes:
        location = ensure_location(nb, node.name, node.slug, site_id, parent_id, location_summary)
        for rack_name in node.racks:
            ensure_rack(nb, rack_name, site_id, location.id, defaults, rack_summary)
        provision_locations(nb, node.children, site_id, location.id, defaults, location_summary, rack_summary)


def print_summary(summaries: dict[str, Summary]) -> None:
    """Print a created/updated/unchanged table, then repo-wide totals."""
    print(f"\n{'Object':<10} {'Created':>8} {'Updated':>8} {'Unchanged':>10}")
    totals = Summary()
    for label, summary in summaries.items():
        print(f"{label:<10} {summary.created:>8} {summary.updated:>8} {summary.unchanged:>10}")
        totals.created += summary.created
        totals.updated += summary.updated
        totals.unchanged += summary.unchanged
    print(f"{'TOTAL':<10} {totals.created:>8} {totals.updated:>8} {totals.unchanged:>10}")
    print(f"\n{totals.created} created, {totals.updated} updated, {totals.unchanged} unchanged.")


def main() -> None:
    """Build DC1's Region/Site/Location/Rack hierarchy from data/sites.yml."""
    url, token, verify = load_config()
    region_cfg, site_cfg, rack_defaults, locations = load_hierarchy(REPO_ROOT / "data" / "sites.yml")

    nb = pynetbox.api(url, token=token)
    nb.http_session.verify = verify

    region_summary = Summary()
    site_summary = Summary()
    location_summary = Summary()
    rack_summary = Summary()

    try:
        region = ensure_region(nb, region_cfg["name"], region_cfg["slug"], region_summary)
        site = ensure_site(nb, site_cfg["name"], site_cfg["slug"], site_cfg["status"], region.id, site_summary)
        provision_locations(nb, locations, site.id, None, rack_defaults, location_summary, rack_summary)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    print_summary(
        {
            "Region": region_summary,
            "Site": site_summary,
            "Location": location_summary,
            "Rack": rack_summary,
        }
    )


if __name__ == "__main__":
    main()
