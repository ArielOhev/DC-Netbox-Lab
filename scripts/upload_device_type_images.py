#!/usr/bin/env python3
"""Stage 3: upload vendored elevation images to their DeviceType.

For every DeviceType already in NetBox (created by scripts/import_device_types.py),
looks for a matching <slug>.front.* / <slug>.rear.* file under
data/device-types/elevation-images/<Manufacturer>/, and uploads whichever
exists to that side's image field - but only if the field isn't already set,
so a second run uploads nothing new.

Usage (from the repo root, with the venv active):
    python scripts/upload_device_type_images.py
"""

from __future__ import annotations

import mimetypes
import os
import sys
from pathlib import Path

import pynetbox
from dotenv import load_dotenv
from pynetbox.core.query import Request
from pynetbox.core.response import Record

REPO_ROOT = Path(__file__).resolve().parent.parent
ELEVATION_IMAGES_DIR = REPO_ROOT / "data" / "device-types" / "elevation-images"

# DeviceType image field, keyed by the vendored filename's side suffix
# (<slug>.front.png / <slug>.rear.png, matching upstream's own convention).
IMAGE_FIELDS = {"front": "front_image", "rear": "rear_image"}


class Counters:
    """Tallies, per image side, how an upload attempt was resolved."""

    def __init__(self) -> None:
        """Start every bucket at zero."""
        self.uploaded = {"front": 0, "rear": 0}
        self.no_file = 0
        self.already_set = 0

    def report(self) -> None:
        """Print the four counts: uploaded per side, skipped, and unmatched."""
        print(f"Front image uploaded  : {self.uploaded['front']}")
        print(f"Rear image uploaded   : {self.uploaded['rear']}")
        print(f"No matching image file: {self.no_file}")
        print(f"Already set (skipped) : {self.already_set}")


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


def find_image(manufacturer_dir: Path, slug: str, side: str) -> Path | None:
    """Return the vendored <slug>.<side>.* file under manufacturer_dir, if any."""
    if not manufacturer_dir.is_dir():
        return None
    matches = sorted(manufacturer_dir.glob(f"{slug}.{side}.*"))
    return matches[0] if matches else None


def upload_image(nb: pynetbox.api, device_type: Record, field: str, path: Path) -> None:
    """PATCH device_type's image field with path's contents as a multipart upload.

    Goes around Record.save()'s JSON-only diff/serialize path - which doesn't
    handle file objects - and reuses pynetbox's own multipart support one
    level down, the same Request.patch() save() calls for ordinary fields.
    """
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    with path.open("rb") as handle:
        request = Request(
            key=device_type.id,
            base=nb.dcim.device_types.url,
            token=nb.token,
            http_session=nb.http_session,
        )
        request.patch({field: (path.name, handle, mime_type)})


def process_device_type(nb: pynetbox.api, device_type: Record, counters: Counters) -> None:
    """Upload whichever of device_type's front/rear images are missing and vendored."""
    manufacturer_dir = ELEVATION_IMAGES_DIR / device_type.manufacturer.name
    for side, field in IMAGE_FIELDS.items():
        if getattr(device_type, field):
            counters.already_set += 1
            continue
        image_path = find_image(manufacturer_dir, device_type.slug, side)
        if image_path is None:
            counters.no_file += 1
            continue
        upload_image(nb, device_type, field, image_path)
        counters.uploaded[side] += 1
        print(f"  uploaded {side} image for {device_type.manufacturer.name} {device_type.model}")


def main() -> None:
    """Upload vendored elevation images to every DeviceType missing one."""
    if not ELEVATION_IMAGES_DIR.exists():
        fail(f"{ELEVATION_IMAGES_DIR} not found.")

    nb = connect()
    counters = Counters()
    try:
        for device_type in nb.dcim.device_types.all():
            process_device_type(nb, device_type, counters)
    except pynetbox.RequestError as exc:
        fail(f"NetBox API error: {exc}")

    counters.report()


if __name__ == "__main__":
    main()
