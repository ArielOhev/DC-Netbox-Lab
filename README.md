# DC-Netbox-Lab

> **Automated Data Center Infrastructure Management (DCIM) lab**
> NetBox as the Source of Truth for a small data center (`DC1`), provisioned with **Python (`pynetbox`)** and **Ansible (`netbox.netbox`)**, with live network discovery by NetBox's own **Diode** service against devices running in **EVE-NG**.

> 🚧 **Work in progress.** See the [roadmap](#roadmap) for what is built so far.
>
> 📐 Full design: [docs/design.md](docs/design.md) (hierarchy, naming, power chain, IP plan, stages and gates).

**Status as of this commit:** Stages 0–6 are built and verified against the real NetBox on `dc-lab-srv` — environment, hierarchy, all 16 rack elevations, the full A/B power chain (building switchboard → Power Feed → UPS → Busway → tap-off outlet → PDU → device), a dynamic Ansible inventory with 3 audit reports, and live network + SSH device discovery with NetBox Diode against `Switch_Test` (`192.168.1.99`) in EVE-NG. Stage 7 (final screenshots & demo video) is next. See [Known gaps](#known-gaps) for what's intentionally left open.

---

## Why this lab

In real data centers, inventory drifts: devices get racked, cabled and powered on, but the DCIM system is never updated. This lab shows an end-to-end workflow that keeps NetBox accurate:

1. **NetBox as the single Source of Truth.** One data center, `DC01`, modeled the way a DC engineer sees it: one server room, 2 PODs with 8 racks each, rack elevations, full A/B power chain, uplink cabling and management IPAM.
2. **Idempotent bulk provisioning with Python.** `pynetbox` scripts load the whole of `DC1` from YAML files. A second run reports `0 created, 0 updated`.
3. **Day-2 operations with Ansible.** The `netbox.netbox` collection handles VLANs, prefixes, management IPs and single-device onboarding, and `nb_inventory` builds a dynamic inventory for audit reports.
4. **Discovery of undocumented devices.** NetBox's own Diode service (server + Orb agent) scans the lab range and finds any live device that is missing (like `Switch_Test`), then pulls its real facts straight into NetBox over SSH — no third-party scanner.
5. **A custom NetBox image.** Diode and Topology View are plugins, so this lab builds its own NetBox image (`docker/Dockerfile-Plugins`) on top of the pinned upstream one, instead of just pulling it as-is.

---

## DC1 at a glance

| Item | Design |
| :--- | :--- |
| Hierarchy | Region `Israel` → Site `Tel Aviv` → Location `DC01` → `Server-Room-01` → `POD-1`, `POD-2` → rows `ROW-A`/`ROW-B` (no separate electrical room, no building/floor layer) |
| Racks | 2 PODs × 2 rows × 4 racks = 16 racks. A rack is just named by its own number (`A01`–`A08`, `B01`–`B08`, sequential site-wide) — the Row/POD it's in is tracked by NetBox's own Location field, not baked into the name |
| Per rack | 1 ToR switch, 2–3 placeholder servers, 2 rack PDUs (`<rack>-left-PDU` / `<rack>-right-PDU`, 0U, rear, vertical) |
| Network | Core pair, one in the first rack of each POD. Each ToR has 2 uplinks, one to each Core — 32 uplink cables in total. |
| Power | Two fully separate, Active-Active sides, modeled on a real busway tap-off: **Building switchboard (Power Panel) → Power Feed → UPS → Busway → tap-off PowerOutlet (one per rack per side) → Rack PDU**, every hop a real Cable. The A side always feeds each rack's left-side gear, the B side its right-side gear. |

Full naming conventions are in [docs/design.md](docs/design.md).

### Power chain

Matching how a real track busway (e.g. Starline) feeds racks through tap-off boxes, every hop is modeled as a real, cable-terminable NetBox object - no custom field bridging a gap:

- **Building supply:** two separate main switchboards, `Power-A`/`Power-B` (Power Panels at building level), each with one Power Feed cabled into its UPS's `Input` port - no single point of failure above the UPS.
- **UPS** and **Busway** are Devices (with power ports and outlets), connected by real power cables. Both live in the server room — there is no separate electrical room in this lab.
- **Busway → tap-off** is a Device-level PowerOutlet directly on the Busway (one per rack per side, `<rack>-L`/`<rack>-R`), not from its shared DeviceType template, since Busway-A and Busway-B each need a different 16-outlet set. Cabled straight to that rack's PDU.
- Both sides are Active-Active, not primary/redundant — each side's UPS/Busway/PDU chain is fully independent and active at all times.

---

## Lab environment

Everything runs on one desktop in VMware Workstation, bridged onto the home LAN `192.168.1.0/24`. Lab devices use fixed addresses in a reserved range, **`192.168.1.80`–`192.168.1.99`**, so home devices are never part of the lab data.

```text
+--------------------------------------------------------------------------+
|                 Desktop host - VMware Workstation (VMnet0 bridged)       |
|                                                                          |
|  +------------------------------+    +--------------------------------+  |
|  | EVE-NG  192.168.1.81         |    | dc-lab-srv  192.168.1.80       |  |
|  |                              |    | Ubuntu Server 26.04 LTS        |  |
|  |  Core pair       .91 / .92   |    |                                |  |
|  |  POD1 ToR pair   .93 / .94   |    |  Docker:                       |  |
|  |  Switch_Test     .99         |    |   - NetBox (netbox-docker)     |  |
|  |  (Vlan197 -> Cloud0/pnet0)   |    |   - NetBox Diode (discovery)   |  |
|  +--------------+---------------+    |  Python (pynetbox) + Ansible   |  |
|                 |                    +---------------+----------------+  |
|                 +----------- Bridged LAN ------------+                   |
+--------------------------------------|-----------------------------------+
                                       |
                          Home router / gateway 192.168.1.1
```

| Component | Platform | IP |
| :--- | :--- | :--- |
| Home router | Physical | `192.168.1.1` (gateway) |
| `dc-lab-srv` | Ubuntu Server 26.04 LTS VM, Docker | `192.168.1.80` |
| EVE-NG | VM | `192.168.1.81` |
| `CORE-01` (rack `A01`) / `CORE-02` (rack `A05`) | Cisco IOSvL2 in EVE-NG, VLAN 197 | `192.168.1.91` / `.92` |
| `TOR-01` (rack `A01`) / `TOR-02` (rack `A02`) | Cisco IOSvL2 in EVE-NG, VLAN 197 | `192.168.1.93` / `.94` |
| `Switch_Test` | Cisco IOSvL2 in EVE-NG, VLAN 197 | `192.168.1.99` (intentionally **not** in NetBox, the discovery target) |

Only these 5 switches actually run in EVE-NG. The rest of `DC1` exists only in NetBox, as in a real data center where most documented gear is rarely touched.

Diode's Network Discovery is scoped to `192.168.1.80`–`.99` only, so it never touches the rest of the home `/24`.

---

## Python vs. Ansible

| Task | Tool |
| :--- | :--- |
| Build all of `DC1` from YAML (sites, racks, devices, power, cables) | Python (`pynetbox`) |
| Reconcile what Diode discovered into `DC1` | Python / NetBox UI |
| VLANs, prefixes, management IPs | Ansible (`netbox.netbox`) |
| Onboard a single device from a template | Ansible |
| Dynamic inventory and audit reports | Ansible (`nb_inventory`) |

Both read the same files in `data/` and the same token from `.env`.

---

## Repository structure

```text
DC-Netbox-Lab/
├── docker/            # netbox.sh + diode.sh + compose override for netbox-docker (pinned); Dockerfile-Plugins builds in Diode + Topology View
├── data/              # DC1 source data: sites.yml, racks.yml, power.yml, devices.yml, cables.yml
├── scripts/           # Idempotent Python (pynetbox) provisioning & power-audit scripts
├── playbooks/         # Ansible playbooks: NetBox API checks, audit reports (+ filter_plugins/), live SSH facts
├── inventory/         # Ansible nb_inventory configuration
├── reports/           # Report CSV output (git-ignored) - see docs/examples/ for samples
├── discovery/         # Stage 6: Orb Agent config (agent.yaml, ssh_config, run_orb.sh) + gap/reconciliation check
├── docs/
│   ├── design.md      # DC1 design reference
│   ├── examples/      # Committed sample report CSVs (reports/ itself is git-ignored)
│   └── images/        # Screenshots and diagrams
├── .env.example       # Environment variable template (no real secrets)
├── requirements.txt   # Python dependencies
├── requirements.yml   # Ansible collections (netbox.netbox)
└── README.md
```

---

## Roadmap

Each stage is closed only after its gate check passes on the lab server. Full gate checklists are in [docs/design.md](docs/design.md#7-stages-and-gates).

- [x] **Stage 0 — Environment & repo:** reserve `192.168.1.80`–`.99` on the router, install `dc-lab-srv` (bridged, `.80`) with Docker and git, set EVE-NG to `.81`, create this repo. *Check:* `dc-lab-srv` pings `192.168.1.1` and `192.168.1.99`.
- [x] **Stage 1 — NetBox & API:** NetBox 4.x in Docker, API token v2, Python venv, `netbox.netbox` collection. *Check:* UI at `http://192.168.1.80:8000`, Python and Ansible both reach the API.
- [x] **Stage 2 — Hierarchy & racks:** region, site, nested locations and 16 racks from YAML via Python. *Check:* second run reports 0 changes.
- [x] **Stage 3 — Devices:** manufacturers, device types, roles, ToR, Core and servers at exact U positions. *Check:* all 16 rack elevations populated.
- [x] **Stage 4 — Power & cabling:** full building switchboard→Feed→UPS→Busway→tap-off PowerOutlet→PDU→device power chain, every hop a real Cable, Active-Active (no VLAN/uplink cabling in this lab). *Check:* power trace from every device's power port reaches its rack's left/right PDU and from there its feeding Busway's tap-off outlet; all 4 scripts idempotent.
- [x] **Stage 5 — Ansible inventory & reports:** `nb_inventory` grouped by site/location/rack/role/manufacturer/tag (no live devices - Stage 6 does that), plus 3 REST-API-only audit reports (power redundancy, rack weight, data quality). *Check:* `ansible-inventory --graph` shows NetBox groups and real `ansible_host` values; all 3 reports run with correct pass/fail behavior.
- [x] **Stage 6 — Discovery with NetBox Diode:** self-hosted Diode server + Orb Agent (`network_discovery` on `192.168.1.80-99` + `device_discovery` `ios` driver over SSH), detecting `Switch_Test` (`.99`) in EVE-NG and pulling its real facts into NetBox. *Check:* `check_discovery_gaps.py` reports 0 undocumented gaps, and `gather_switch_facts.yml` pulls live IOS facts via `nb_inventory`.
- [ ] **Stage 7 — Documentation & demo video:** screenshots, power diagram and a 3–4 minute demo video.

---

## Getting started

### Prerequisites

- Ubuntu Server 26.04 LTS on the bridged lab network
- Docker Engine with Docker Compose v2
- Python 3.10+ and git

### Setup

```bash
git clone https://github.com/ArielOhev/DC-Netbox-Lab.git
cd DC-Netbox-Lab
```

### 1. Run NetBox in Docker

NetBox runs from the official [netbox-docker](https://github.com/netbox-community/netbox-docker) project, pinned to release `5.1.2` (NetBox v4.7). The upstream code is downloaded into `docker/netbox-docker/`, which is git-ignored, and this repo only keeps its own [`docker-compose.override.yml`](docker/docker-compose.override.yml) (port `8000`, auto-restart).

```bash
./docker/netbox.sh install     # download netbox-docker and generate random passwords/keys
./docker/netbox.sh build       # build our NetBox image with its plugins (Topology View, Diode)
./docker/netbox.sh up          # pull/start, wait until healthy
./docker/netbox.sh superuser   # create the admin user
```

`install` replaces every default password and key in netbox-docker's `env/*.env` files with random values, because the upstream defaults are public. `build` installs our plugins into a custom image (see [`docker/Dockerfile-Plugins`](docker/Dockerfile-Plugins)) because a plugin has to be baked into the image before NetBox starts — it can't be added to the plain upstream image at runtime.

Other commands: `./docker/netbox.sh status | logs | down | backup | restore <file>`.

### 2. Create an API token (v2)

In the NetBox UI (`http://192.168.1.80:8000`): user menu → **API Tokens** → **Add a Token** → keep **Version v2** → **Create**, then copy the token. It is shown only once and starts with `nbt_`.

### 3. Python and Ansible environment

```bash
cp .env.example .env        # then set NETBOX_TOKEN in .env

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ansible-galaxy collection install -r requirements.yml
```

### 4. Check

```bash
python scripts/check_netbox.py             # Python (pynetbox) reaches the API
ansible-playbook playbooks/check_netbox.yml  # Ansible reaches the API
```

### 5. Live discovery with NetBox Diode (Stage 6)

```bash
./docker/diode.sh install       # download Diode quickstart into /opt/diode & generate OAuth2 secrets
./docker/diode.sh up            # start Diode server on port 8080
./docker/diode.sh wire-netbox   # store netbox-to-diode secret in netbox.env (git-ignored) and recreate NetBox
```

Then in NetBox UI → **Diode → Client Credentials → + Add a Credential**, create Orb Agent credentials and paste `DIODE_CLIENT_ID`, `DIODE_CLIENT_SECRET`, `SWITCH_USERNAME`, and `SWITCH_PASSWORD` into `.env`:

```bash
./discovery/run_orb.sh                                 # scan 192.168.1.80-99 + SSH discover Switch_Test (.99)
python discovery/check_discovery_gaps.py --reconcile-oob  # verify 0 undocumented gaps in .80-.99
source scripts/load_env.sh
ansible-playbook playbooks/gather_switch_facts.yml     # gather live IOS facts over SSH via nb_inventory
```

---

## Known gaps

Left open on purpose, not blocking any stage:

- MAC addresses and management IPs for Blades, Blade Chassis and KVM Console/Switch are not assigned yet (deferred by choice, to be handled separately).
- Two DeviceTypes (`UCSB-5108-AC2`, `UCSB-B200-M5`) are still missing a final weight value.
- One orphaned duplicate DeviceType ("STAR400 2U High Density ODF", 0 Devices) needs a manual delete in the NetBox UI.
- A handful of DeviceTypes are still missing or have mismatched catalog images (APC AP5719, Cisco UCS C240-M4S front, Cisco WS-C2960XR rear, Cisco UCSB-B200-M5 rear).
- VLANs and network segmentation are out of scope for this lab entirely.

---

## Security

This repository is public:

- Tokens and passwords live only in `.env`, which is git-ignored. Only `.env.example` with placeholders is committed.
- Discovery output (`discovery/output/`) is git-ignored, and the diff is filtered to the lab range so no home-network devices are published.
