#!/usr/bin/env bash
# Stage 7 (bonus 3D viewer): run net3d against DC-Netbox-Lab's NetBox v4.7.
#
# Upstream project: https://github.com/hervehildenbrand/net3d
# Customized automatically for DC-Netbox-Lab:
#   1. Starts on a clean, watermark-free map of Israel centered on Tel Aviv.
#   2. Zooms into DC01 -> Server-Room-01 with labeled 3D floor zones & overhead
#      signs for POD-1 (ROW-A: A01-A04, ROW-B: B01-B04) and POD-2 (ROW-A: A05-A08,
#      ROW-B: B05-B08), plus full location paths in every rack's side panel.
#   3. Supports NetBox v4.7 API Token v2 (`Bearer nbt_...`) and LAN HTTP IPs.
#
# Usage (from the repo root):
#   ./docker/net3d.sh install   # clone net3d (git-ignored) and configure Israel map + DC01/POD 3D floor plan
#   ./docker/net3d.sh up        # build & start net3d on http://192.168.1.80:9000
#   ./docker/net3d.sh status    # show container status
#   ./docker/net3d.sh logs      # follow net3d container logs
#   ./docker/net3d.sh down      # stop net3d
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
NET3D_DIR="${SCRIPT_DIR}/net3d"
NET3D_PORT="${NET3D_PORT:-9000}"
NET3D_REPO="https://github.com/hervehildenbrand/net3d.git"

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

compose() {
  (cd "${NET3D_DIR}" && "${DOCKER[@]}" compose "$@")
}

need_install() {
  if [[ ! -f "${NET3D_DIR}/docker-compose.yml" ]]; then
    echo "net3d is not installed yet. Run: ./docker/net3d.sh install" >&2
    exit 1
  fi
}

read_env_var() {
  local key="$1"
  if [[ ! -f "${REPO_ROOT}/.env" ]]; then
    echo ""
    return
  fi
  grep -E "^${key}=" "${REPO_ROOT}/.env" | cut -d= -f2- | tr -d '"'"'"'' || true
}

patch_net3d_for_lab() {
  python3 - "${NET3D_DIR}" << 'PY'
import pathlib
import sys

repo = pathlib.Path(sys.argv[1])
srv = repo / "packages" / "server" / "src"
web = repo / "packages" / "web" / "src"
shared = repo / "packages" / "shared" / "src"

patched = 0

# 1. NetBox v4.7 API Token v2 (`Bearer nbt_...`) support
expr = "(token.startsWith('nbt_') || token.startsWith('Bearer ') ? `Bearer ${token.replace(/^Bearer\\s+/, '')}` : `Token ${token}`)"
for fname in ("netbox.ts", "connection-check.ts"):
    path = srv / fname
    if path.exists():
        text = path.read_text(encoding="utf-8")
        # guard on the replacement's own marker, not just the substring it
        # ends with - otherwise this patch matches its own output and nests
        # deeper every run instead of being a no-op the second time
        if "`Token ${token}`" in text and "startsWith('nbt_')" not in text:
            path.write_text(text.replace("`Token ${token}`", expr), encoding="utf-8")
            patched += 1

# 2. Allow plain HTTP over LAN IP (disable Helmet upgrade-insecure-requests & HSTS)
app_ts = srv / "app.ts"
if app_ts.exists():
    app_text = app_ts.read_text(encoding="utf-8")
    changed = False
    if "upgradeInsecureRequests: null" not in app_text and "defaultSrc: [\"'self'\"]," in app_text:
        app_text = app_text.replace(
            "defaultSrc: [\"'self'\"],",
            "defaultSrc: [\"'self'\"],\n        upgradeInsecureRequests: null,",
            1,
        )
        changed = True
    if "strictTransportSecurity: false" not in app_text and "crossOriginEmbedderPolicy: false," in app_text:
        app_text = app_text.replace(
            "crossOriginEmbedderPolicy: false,",
            "crossOriginEmbedderPolicy: false,\n    crossOriginOpenerPolicy: false,\n    originAgentCluster: false,\n    strictTransportSecurity: false,",
            1,
        )
        changed = True
    if changed:
        app_ts.write_text(app_text, encoding="utf-8")
        patched += 1

# 3. Clean watermark-free Israel map tiles (Esri World Street Map when VITE_CARTO_KEY is unset)
tile_ts = web / "map" / "tileUrl.ts"
if tile_ts.exists():
    new_tile_ts = """export function cartoTileUrl(key: string | undefined): string {
  if (key) return `https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=${key}`
  return 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}'
}
"""
    if tile_ts.read_text(encoding="utf-8") != new_tile_ts:
        tile_ts.write_text(new_tile_ts, encoding="utf-8")
        patched += 1

# 4. Frame the full map of Israel (Eilat to Galilee) on startup when Tel Aviv is the active site
maparcs_ts = shared / "maparcs.ts"
if maparcs_ts.exists():
    mtext = maparcs_ts.read_text(encoding="utf-8")
    target = "return { south: south - PAD_DEG, north: north + PAD_DEG, west: west - PAD_DEG, east: east + PAD_DEG }"
    israel_frame = (
        "if (pts.length === 1 && south > 29 && north < 34 && west > 34 && east < 36) {\n"
        "    return { south: 29.45, west: 33.8, north: 33.4, east: 35.95 }\n"
        "  }\n  " + target
    )
    if "south: 29.45" not in mtext and target in mtext:
        maparcs_ts.write_text(mtext.replace(target, israel_frame, 1), encoding="utf-8")
        patched += 1

# 5. Fetch full NetBox Location hierarchy (DC01 / Server-Room-01 / POD-1 / ROW-A) instead of leaf-only ROW-A
#    Two queries (siteRacksQuery and sitePowerQuery) each have their own
#    "location { name }" selection - replace every occurrence, not just the
#    first, or the second query's stays unpatched for one extra install run.
gql_ts = srv / "graphql-dialect.ts"
if gql_ts.exists():
    gtext = gql_ts.read_text(encoding="utf-8")
    if "location { name }" in gtext:
        gql_ts.write_text(
            gtext.replace(
                "location { name }",
                "location { name parent { name parent { name parent { name } } } }",
            ),
            encoding="utf-8",
        )
        patched += 1

nb_ts = srv / "netbox.ts"
if nb_ts.exists():
    ntext = nb_ts.read_text(encoding="utf-8")
    if "formatLocationPath" not in ntext and "location: r.location?.name ?? null," in ntext:
        helper = """function formatLocationPath(loc: unknown): string | null {
  const parts: string[] = []
  let cur = loc as { name?: unknown; parent?: unknown } | null | undefined
  while (cur && typeof cur.name === 'string') {
    parts.push(cur.name)
    cur = cur.parent as { name?: unknown; parent?: unknown } | null | undefined
  }
  return parts.length ? parts.reverse().join(' / ') : null
}

export function normalizeRawRacks"""
        ntext = ntext.replace("export function normalizeRawRacks", helper, 1)
        ntext = ntext.replace("location: r.location?.name ?? null,", "location: formatLocationPath(r.location),", 1)
        nb_ts.write_text(ntext, encoding="utf-8")
        patched += 1

# 6. Float 3D Room / POD / Row billboard signs at y=2.45m (above 1.87m 42U racks) so they are always visible
rooms_tsx = web / "scene" / "Rooms.tsx"
if rooms_tsx.exists():
    rtext = rooms_tsx.read_text(encoding="utf-8")
    if "position={[r.bounds.x, 0.55, r.bounds.z]}" in rtext:
        rtext = rtext.replace(
            "position={[r.bounds.x, 0.55, r.bounds.z]}",
            "position={[r.bounds.x, 2.45, r.bounds.z]}",
            1,
        ).replace("fontSize={0.3}", "fontSize={0.34}", 1)
        rooms_tsx.write_text(rtext, encoding="utf-8")
        patched += 1

# 7. Display-only Site alias: show NetBox's real Site "Tel Aviv" as "DC01"
#    everywhere in the UI, without renaming anything in NetBox. The alias is
#    applied once, at the client-facing edge (the Site list the UI reads its
#    name from) - every title/menu/tooltip/marker already renders that same
#    field, so none of them need their own patch. The reverse map is applied
#    at the three leaf functions that take a client-supplied site name back
#    into a real NetBox GraphQL/REST query, so NetBox itself is still asked
#    about "Tel Aviv", never the alias.
if nb_ts.exists():
    atext = nb_ts.read_text(encoding="utf-8")
    if "SITE_DISPLAY_ALIAS" not in atext and "export function normalizeRawSites" in atext:
        alias_helpers = """// Cosmetic Site-name alias for this lab: NetBox's real Site is "Tel Aviv"
// (seed data), shown in the UI as "DC01" to match the lab's own naming.
// NetBox itself (and the generated floor-plan layout file) still only ever
// knows "Tel Aviv" - translate back via realSiteName() before any query.
const SITE_DISPLAY_ALIAS: Record<string, string> = { 'Tel Aviv': 'DC01' }
const SITE_REAL_NAME: Record<string, string> = Object.fromEntries(
  Object.entries(SITE_DISPLAY_ALIAS).map(([real, display]) => [display, real]),
)
function displaySiteName(name: string): string {
  return SITE_DISPLAY_ALIAS[name] ?? name
}
function realSiteName(name: string): string {
  return SITE_REAL_NAME[name] ?? name
}

export function normalizeRawSites"""
        atext = atext.replace("export function normalizeRawSites", alias_helpers, 1)
        atext = atext.replace("      name: s.name,\n", "      name: displaySiteName(s.name),\n", 1)
        for fn_sig in ("getSiteRacks(site) {", "getSiteCables(site) {", "getSitePower(site) {"):
            atext = atext.replace(
                f"async {fn_sig}\n",
                f"async {fn_sig}\n      site = realSiteName(site)\n",
                1,
            )
        nb_ts.write_text(atext, encoding="utf-8")
        patched += 1

# 8. formatLocationPath (patch 5) should skip the "Server-Room-01" level, so
#    a row reads "DC01 / POD-2 / ROW-B", not "DC01 / Server-Room-01 / POD-2 / ROW-B"
if nb_ts.exists():
    ltext = nb_ts.read_text(encoding="utf-8")
    old_push = "  while (cur && typeof cur.name === 'string') {\n    parts.push(cur.name)\n    cur = cur.parent"
    if old_push in ltext:
        ltext = ltext.replace(
            old_push,
            "  while (cur && typeof cur.name === 'string') {\n"
            "    if (cur.name !== 'Server-Room-01') parts.push(cur.name)\n"
            "    cur = cur.parent",
            1,
        )
        nb_ts.write_text(ltext, encoding="utf-8")
        patched += 1

# 9. Shorten + tighten the per-row floating stats label ("<row> — N racks ·
#    M/N devices active") so it no longer overlaps the room/POD billboard
#    signs (patch 6) or neighboring row labels in the top-down view - it
#    sits in a ~1.2m gap between them, so both a shorter string and a
#    smaller font matter.
site_level_tsx = web / "scene" / "SiteLevel.tsx"
if site_level_tsx.exists():
    stext = site_level_tsx.read_text(encoding="utf-8")
    old_text_line = (
        "          text: `${location || 'unassigned'} — ${s.rackCount} racks · "
        "${s.activeDeviceCount}/${s.deviceCount} devices active`,"
    )
    if old_text_line in stext:
        stext = stext.replace(
            old_text_line,
            "          text: `${s.activeDeviceCount}/${s.deviceCount} active`,",
            1,
        ).replace(
            '<Text fontSize={0.22} color={theme.text.secondary} anchorX="center" anchorY="bottom">',
            '<Text fontSize={0.15} color={theme.text.secondary} anchorX="center" anchorY="bottom">',
            1,
        )
        site_level_tsx.write_text(stext, encoding="utf-8")
        patched += 1

# 10. Recognize our lab's PDUs in the Power overlay: net3d's own isPdu()/
#     pduSide() only match DeviceRole "pdu" and a trailing "-A"/"-B" (its own
#     showcase data). Our lab uses the shared "Power" role (also UPS/Busway)
#     and names PDUs "<rack>-left-PDU"/"<rack>-right-PDU" (left=A, right=B,
#     per docs/design.md section 4) - OR in that pattern rather than
#     replacing the original checks, so net3d's own demo data still works.
power_overlay_ts = web / "lib" / "powerOverlay.ts"
if power_overlay_ts.exists():
    ptext = power_overlay_ts.read_text(encoding="utf-8")
    if "-left-pdu" not in ptext.lower():
        ptext = ptext.replace(
            "export function isPdu(d: SiteDevice): boolean {\n  return d.roleName.toLowerCase() === 'pdu'\n}",
            "export function isPdu(d: SiteDevice): boolean {\n"
            "  return d.roleName.toLowerCase() === 'pdu' || /-(left|right)-pdu$/i.test(d.name)\n"
            "}",
            1,
        )
        ptext = ptext.replace(
            "export function pduSide(name: string): FeedSide | null {\n"
            "  const m = /-([ab])$/i.exec(name)\n"
            "  return m ? (m[1]!.toUpperCase() as FeedSide) : null\n"
            "}",
            "export function pduSide(name: string): FeedSide | null {\n"
            "  const m = /-([ab])$/i.exec(name)\n"
            "  if (m) return m[1]!.toUpperCase() as FeedSide\n"
            "  if (/-left-pdu$/i.test(name)) return 'A'\n"
            "  if (/-right-pdu$/i.test(name)) return 'B'\n"
            "  return null\n"
            "}",
            1,
        )
        power_overlay_ts.write_text(ptext, encoding="utf-8")
        patched += 1

# 11. Widen the Power Legend panel and fix its "feed spec" row's spacing.
#     That row's value (e.g. "400V three-phase · 630A") is long enough to
#     nearly fill the panel's old 230px width, so the inherited row style's
#     justifyContent: 'space-between' left the label and value touching
#     with no visible gap. Overriding only `gap` wasn't enough - with
#     space-between still active, widening the panel just pushed the value
#     flush to the right edge. Override justifyContent to 'flex-start' too,
#     so label and value sit together on the left with a small fixed gap.
#     Handles both a fresh clone (pre-patch text) and an existing clone
#     left in that intermediate gap-only state by an earlier, incomplete
#     version of this patch.
power_legend_tsx = web / "components" / "PowerLegend.tsx"
if power_legend_tsx.exists():
    ltext = power_legend_tsx.read_text(encoding="utf-8")
    feed_spec_new = (
        "<div style={{ ...row, color: theme.text.primary, justifyContent: 'flex-start', gap: 8 }}>\n"
        "          <span>feed spec</span>"
    )
    if feed_spec_new not in ltext:
        if "width: 230," in ltext:
            ltext = ltext.replace("width: 230,", "width: 260,", 1)
        for old in (
            "<div style={{ ...row, color: theme.text.primary }}>\n          <span>feed spec</span>",
            "<div style={{ ...row, color: theme.text.primary, gap: 8 }}>\n          <span>feed spec</span>",
        ):
            if old in ltext:
                ltext = ltext.replace(old, feed_spec_new, 1)
                break
        power_legend_tsx.write_text(ltext, encoding="utf-8")
        patched += 1

# 12. Feed real per-device power draw into the Power overlay's "load" row
#     and A/B balance bar: our lab has no power_draw_w custom field, only
#     each device's real PowerPort allocated_draw/maximum_draw, which the
#     siteRacksQuery GraphQL query never selected, so specs.powerDrawW was
#     always 0 and the "load" row/bar never appeared.
if gql_ts.exists():
    gtext2 = gql_ts.read_text(encoding="utf-8")
    old_devices_block = """    devices {
      id
      name
      position
      face
      status
      serial
      asset_tag
      description
      platform { name }
      primary_ip4 { address }
      oob_ip { address }
      role { name color }
      device_type { u_height model is_full_depth manufacturer { name } custom_fields }
    }"""
    new_devices_block = """    devices {
      id
      name
      position
      face
      status
      serial
      asset_tag
      description
      platform { name }
      primary_ip4 { address }
      oob_ip { address }
      role { name color }
      device_type { u_height model is_full_depth manufacturer { name } custom_fields }
      powerports { maximum_draw allocated_draw }
    }"""
    if old_devices_block in gtext2 and "powerports { maximum_draw allocated_draw }" not in gtext2:
        gql_ts.write_text(gtext2.replace(old_devices_block, new_devices_block, 1), encoding="utf-8")
        patched += 1

if nb_ts.exists():
    ntext2 = nb_ts.read_text(encoding="utf-8")
    old_rack_device_type = """    device_type: {
      u_height: string | number
      model: string
      is_full_depth: boolean
      manufacturer: { name: string } | null
      custom_fields?: Record<string, unknown> | null
    }
  }[]"""
    new_rack_device_type = """    device_type: {
      u_height: string | number
      model: string
      is_full_depth: boolean
      manufacturer: { name: string } | null
      custom_fields?: Record<string, unknown> | null
    }
    powerports?: { maximum_draw: number | null; allocated_draw: number | null }[]
  }[]"""
    old_specs_line = "      specs: parseSpecs(d.device_type.custom_fields),"
    new_specs_line = (
        "      specs: mergePowerDraw(parseSpecs(d.device_type.custom_fields), d.powerports),"
    )
    old_parse_specs_end = """  const power = num(cf.power_draw_w)
  if (power !== undefined) specs.powerDrawW = power
  return Object.keys(specs).length ? specs : undefined
}"""
    new_parse_specs_end = """  const power = num(cf.power_draw_w)
  if (power !== undefined) specs.powerDrawW = power
  return Object.keys(specs).length ? specs : undefined
}

/** OR real PowerPort draw (sum of allocated_draw ?? maximum_draw ?? 0, in watts)
 * onto `specs.powerDrawW` whenever it's positive, alongside the custom-field
 * path above - our lab's devices have no power_draw_w custom field, only real
 * PowerPort templates/instances. */
function mergePowerDraw(
  specs: DeviceSpecs | undefined,
  powerPorts: { maximum_draw: number | null; allocated_draw: number | null }[] | undefined,
): DeviceSpecs | undefined {
  const portSum = (powerPorts ?? []).reduce(
    (sum, p) => sum + (p.allocated_draw ?? p.maximum_draw ?? 0),
    0,
  )
  if (portSum <= 0) return specs
  return { ...specs, powerDrawW: portSum }
}"""
    if (
        old_rack_device_type in ntext2
        and old_specs_line in ntext2
        and "function mergePowerDraw" not in ntext2
    ):
        ntext2 = ntext2.replace(old_rack_device_type, new_rack_device_type, 1)
        ntext2 = ntext2.replace(old_specs_line, new_specs_line, 1)
        ntext2 = ntext2.replace(old_parse_specs_end, new_parse_specs_end, 1)
        nb_ts.write_text(ntext2, encoding="utf-8")
        patched += 1

print(f"   Applied Israel map, DC01/POD hierarchy & LAN HTTP patches across {patched} file(s).")
PY
}

sync_net3d_env_and_compose() {
  local nb_url nb_token
  nb_url="$(read_env_var NETBOX_URL)"
  nb_token="$(read_env_var NETBOX_TOKEN)"
  nb_token="${nb_token#Bearer }"
  nb_token="${nb_token# }"

  if [[ -z "${nb_url}" || -z "${nb_token}" || "${nb_token}" == *"replace_with"* ]]; then
    echo "[FAIL] NETBOX_URL or NETBOX_TOKEN is missing/placeholder in ${REPO_ROOT}/.env" >&2
    exit 1
  fi

  if [[ "${nb_url}" == *"localhost"* || "${nb_url}" == *"127.0.0.1"* ]]; then
    local host_ip
    host_ip="$(hostname -I | awk '{print $1}')"
    nb_url="http://${host_ip}:8000"
  fi

  cat > "${NET3D_DIR}/.env" << EOF
NET3D_PORT=${NET3D_PORT}
NETBOX_URL=${nb_url%/}
NETBOX_TOKEN=${nb_token}
NETBOX_TLS_VERIFY=false
PREWARM=1
EOF
  chmod 600 "${NET3D_DIR}/.env"

  mkdir -p "${NET3D_DIR}/layouts"
  cat > "${NET3D_DIR}/docker-compose.override.yml" << 'EOF'
services:
  net3d:
    environment:
      LAYOUT_DIR: /app/layouts
      LAYOUT_EDIT: "1"
    volumes:
      - ./layouts:/app/layouts
EOF
}

geocode_and_build_dc1_floorplan() {
  local py_bin="python3"
  if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    py_bin="${REPO_ROOT}/.venv/bin/python"
  fi

  "${py_bin}" - "${REPO_ROOT}" "${NET3D_DIR}/layouts" << 'PY'
import datetime
import json
import os
import pathlib
import sys
import urllib.parse
import pynetbox
from dotenv import load_dotenv

repo = pathlib.Path(sys.argv[1])
layouts_dir = pathlib.Path(sys.argv[2])
layouts_dir.mkdir(parents=True, exist_ok=True)

load_dotenv(repo / ".env")
url = os.getenv("NETBOX_URL", "").rstrip("/")
token = os.getenv("NETBOX_TOKEN", "").strip().removeprefix("Bearer ").strip()
verify = os.getenv("NETBOX_SSL_VERIFY", "false").lower() == "true"

nb = pynetbox.api(url, token=token)
nb.http_session.verify = verify

site = nb.dcim.sites.get(slug="tel-aviv") or nb.dcim.sites.get(name="Tel Aviv")
if site is None:
    print("   [WARN] Site 'Tel Aviv' not found in NetBox yet; skipping floor plan.")
    sys.exit(0)

# 1. Ensure Tel Aviv has GPS coordinates so it sits on Israel on the opening map
lat, lon = 32.0853, 34.7818
cur_lat = float(site.latitude) if site.latitude is not None else None
cur_lon = float(site.longitude) if site.longitude is not None else None
if cur_lat != lat or cur_lon != lon:
    site.update({"latitude": lat, "longitude": lon})
    print(f"   Set GPS coordinates on Site '{site.name}' -> ({lat}, {lon})")

# 2. Generate 3D floor plan separating DC01 -> Server-Room-01 into POD-1 and POD-2
racks_by_name = {r.name.upper(): str(r.id) for r in nb.dcim.racks.filter(site_id=site.id)}

# Pitch = 0.80m between adjacent racks in a 4-rack row; 2.4m aisle between POD-1 and POD-2
pod1_xs = [-4.0, -3.2, -2.4, -1.6]
pod2_xs = [1.6, 2.4, 3.2, 4.0]
z_row_a = -1.75
z_row_b = 1.75

rack_overrides = []
for idx, rname in enumerate(("A01", "A02", "A03", "A04")):
    if rname in racks_by_name:
        rack_overrides.append({"rackId": racks_by_name[rname], "x": pod1_xs[idx], "z": z_row_a, "rotationDeg": 0})
for idx, rname in enumerate(("B01", "B02", "B03", "B04")):
    if rname in racks_by_name:
        rack_overrides.append({"rackId": racks_by_name[rname], "x": pod1_xs[idx], "z": z_row_b, "rotationDeg": 180})
for idx, rname in enumerate(("A05", "A06", "A07", "A08")):
    if rname in racks_by_name:
        rack_overrides.append({"rackId": racks_by_name[rname], "x": pod2_xs[idx], "z": z_row_a, "rotationDeg": 0})
for idx, rname in enumerate(("B05", "B06", "B07", "B08")):
    if rname in racks_by_name:
        rack_overrides.append({"rackId": racks_by_name[rname], "x": pod2_xs[idx], "z": z_row_b, "rotationDeg": 180})

rooms = [
    {
        "id": "dc01-pod-1",
        "name": "POD-1",
        "bounds": {"x": -2.8, "z": 0.0, "width": 3.8, "depth": 5.2},
        "color": "#2563eb",
    },
    {
        "id": "dc01-pod-1-row-a",
        "name": "ROW-A (A01-A04)",
        "bounds": {"x": -2.8, "z": -2.95, "width": 3.4, "depth": 0.65},
        "color": "#3b82f6",
    },
    {
        "id": "dc01-pod-1-row-b",
        "name": "ROW-B (B01-B04)",
        "bounds": {"x": -2.8, "z": 2.95, "width": 3.4, "depth": 0.65},
        "color": "#3b82f6",
    },
    {
        "id": "dc01-pod-2",
        "name": "POD-2",
        "bounds": {"x": 2.8, "z": 0.0, "width": 3.8, "depth": 5.2},
        "color": "#059669",
    },
    {
        "id": "dc01-pod-2-row-a",
        "name": "ROW-A (A05-A08)",
        "bounds": {"x": 2.8, "z": -2.95, "width": 3.4, "depth": 0.65},
        "color": "#10b981",
    },
    {
        "id": "dc01-pod-2-row-b",
        "name": "ROW-B (B05-B08)",
        "bounds": {"x": 2.8, "z": 2.95, "width": 3.4, "depth": 0.65},
        "color": "#10b981",
    },
]

layout_doc = {
    "version": 1,
    "updatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "racks": rack_overrides,
    "rooms": rooms,
    "floor": {"width": 12.6, "depth": 9.4},
}

# Saved under the UI's displayed Site name (see patch_net3d_for_lab's Site
# alias), not the real NetBox name, since that's what the viewer requests the
# layout as. Clean up a stale file under the real name from before this alias.
display_name = "DC01" if site.name == "Tel Aviv" else site.name
stale_file = layouts_dir / f"{urllib.parse.quote(site.name, safe='')}.json"
out_file = layouts_dir / f"{urllib.parse.quote(display_name, safe='')}.json"
if stale_file != out_file and stale_file.exists():
    stale_file.unlink()
out_file.write_text(json.dumps(layout_doc, indent=2), encoding="utf-8")
print(f"   Generated 3D floor plan ({len(rack_overrides)} racks across POD-1 & POD-2) -> {out_file.name}")
PY
}

install() {
  if [[ ! -d "${NET3D_DIR}" ]]; then
    echo ">> Cloning net3d into ${NET3D_DIR} (git-ignored)"
    git clone --depth 1 "${NET3D_REPO}" "${NET3D_DIR}"
  else
    echo ">> Already cloned: ${NET3D_DIR}"
  fi

  echo ">> Customizing net3d for Israel map + DC01 / POD-1 & POD-2 3D layout"
  patch_net3d_for_lab
  sync_net3d_env_and_compose
  geocode_and_build_dc1_floorplan

  echo ">> Done. Next: ./docker/net3d.sh up"
}

up() {
  need_install
  patch_net3d_for_lab
  sync_net3d_env_and_compose
  geocode_and_build_dc1_floorplan
  echo ">> Rebuilding and starting net3d on port ${NET3D_PORT}"
  compose up -d --build --force-recreate
  compose ps
  echo ""
  echo ">> net3d 3D Data Center Viewer is up: http://$(hostname -I | awk '{print $1}'):${NET3D_PORT}"
}

case "${1:-}" in
  install) install ;;
  up)      up ;;
  layout)  need_install; geocode_and_build_dc1_floorplan ;;
  down)    need_install; compose down ;;
  status)  need_install; compose ps ;;
  logs)    need_install; compose logs -f --tail 100 ;;
  *)
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
