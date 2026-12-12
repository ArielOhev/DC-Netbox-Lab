#!/usr/bin/env python3
"""Stage 3: create the TIA-942 cabling-area tags and apply them to the racks.

Reads data/tia942_tags.yml for which rack gets MDA, HDA or EDA, creates
whichever tags are missing in NetBox, and adds the right one to each rack's
tag list (existing tags on a rack are left alone). Safe to run more than
once.

Usage (from the repo root, with the venv active):
    python scripts/assign_tia942_tags.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pynetbox
import yaml
from dotenv import load_dotenv
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
TAGS_CONFIG = REPO_ROOT / "data" / "tia942_tags.yml"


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


def ensure_tag(
    nb: pynetbox.api, slug: str, spec: dict[str, Any], counters: Counters
) -> Record:
    """Get or create the Tag described by `spec`."""
    tag = nb.extras.tags.get(slug=slug)
    fields = {"name": spec["name"], "description": spec["description"]}
    if tag is None:
        tag = nb.extras.tags.create(slug=slug, **fields)
        counters.created += 1
        print(f"  created Tag {spec['name']}")
    else:
        changed = {
            key: value for key, value in fields.items() if getattr(tag, key) != value
        }
        if changed:
            tag.update(changed)
            counters.updated += 1
        else:
            counters.unchanged += 1
    return tag


def add_tag_to_rack(
    nb: pynetbox.api, rack_name: str, tag: Record, counters: Counters
) -> None:
    """Add `tag` to the named rack's tag list, keeping any tags already there."""
    rack = nb.dcim.racks.get(name=rack_name)
    if rack is None:
        fail(f"rack {rack_name!r} not found - run scripts/create_hierarchy.py first")

    current_slugs = {t.slug for t in rack.tags}
    if tag.slug in current_slugs:
        counters.unchanged += 1
        return

    rack.update({"tags": [{"slug": t.slug} for t in rack.tags] + [{"slug": tag.slug}]})
    counters.updated += 1


def main() -> None:
    """Create the MDA/HDA/EDA tags and apply each to its racks."""
    if not TAGS_CONFIG.exists():
        fail(f"{TAGS_CONFIG} not found.")
    config = yaml.safe_load(TAGS_CONFIG.read_text(encoding="utf-8"))

    nb = connect()
    tag_counters = Counters()
    rack_counters = Counters()

    try:
        for slug, spec in config["tags"].items():
            tag = ensure_tag(nb, slug, spec, tag_counters)
            for rack_name in spec["racks"]:
                add_tag_to_rack(nb, rack_name, tag, rack_counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    tag_counters.report("Tag")
    rack_counters.report("Rack")


if __name__ == "__main__":
    main()
