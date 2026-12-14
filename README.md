# DC-Netbox-Lab

<p align="center">
  <img src="https://img.shields.io/badge/NetBox-v4.7-3B6DBF?style=flat-square&logo=netbox&logoColor=white" alt="NetBox v4.7">
  <img src="https://img.shields.io/badge/Python-pynetbox-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python / pynetbox">
  <img src="https://img.shields.io/badge/Ansible-netbox.netbox-EE0000?style=flat-square&logo=ansible&logoColor=white" alt="Ansible">
  <a href="https://github.com/ArielOhev/DC-Netbox-Lab/commits/main"><img src="https://img.shields.io/github/last-commit/ArielOhev/DC-Netbox-Lab?style=flat-square" alt="Last commit"></a>
</p>

<p align="center"><strong>An automated DCIM & network source-of-truth lab: a 16-rack data center modeled end-to-end in NetBox, with a real 2N power chain, idempotent provisioning, compliance auditing, and live network discovery.</strong></p>

> **Full design reference:** [`docs/design.md`](docs/design.md) · **Demo run-of-show:** [`docs/demo-script.md`](docs/demo-script.md)

---

`DC-Netbox-Lab` models `DC01`, a 16-rack facility under Site `Tel Aviv`, in **NetBox v4.7** as a single source of truth, built and audited with **Python (`pynetbox`)** and **Ansible (`netbox.netbox`)**. It demonstrates idempotent infrastructure provisioning, an end-to-end 2N power chain traced hop-by-hop as real NetBox cables, automated compliance reporting, and live network/SSH discovery via **NetBox Diode** and **Orb** against an **EVE-NG** emulated switch.

<details>
<summary>Table of Contents</summary>

- [Architecture & 2N Power Chain](#architecture--2n-power-chain)
- [Visual Walkthrough](#visual-walkthrough)
- [Core Capabilities](#core-capabilities)
- [Quick Start](#quick-start)
- [Full Setup: Reproducing DC1 End-to-End](#full-setup-reproducing-dc1-end-to-end)
- [Repository Structure](#repository-structure)
- [Roadmap](#roadmap)
- [Known Gaps](#known-gaps)
- [Security](#security)

</details>

## Architecture & 2N Power Chain

![DC-Netbox-Lab Architecture](docs/images/lab-architecture.svg)

![DC1 2N Power Chain](docs/images/dc1-power-chain.svg)

---

## Visual Walkthrough

### Location Hierarchy (`Tel Aviv` → `DC01` → `Server-Room-01` → `POD-1/2` → `ROW-A/B`)
![NetBox Location Hierarchy](docs/images/01-location-hierarchy.png)

### Rack Elevation & Dual-Corded A/B Power Split
![Rack A02 Front and Rear Elevation](docs/images/02-rack-elevation.png)
![Dual-PSU Power Ports and Draw](docs/images/03-dual-pdu-power-ports.png)

### 2N Power Topology Views (`Busway-A` / `Busway-B` & Facility Backbone)
![Rack A02 2N Power Topology View](docs/images/04a-topology-rack-2n-power.png)
![DC1 Facility Power Backbone Topology View](docs/images/04b-topology-dc1-power-backbone.png)

### Live Discovery (`Switch_Test`) & 3D Hall View (`net3d`)
![Diode Discovered Switch_Test in NetBox](docs/images/05-diode-switch-test.png)
![3D Data Center POD-1 and POD-2 View in net3d](docs/images/06-net3d-dc01-pods.png)

---

## Core Capabilities

- **Source of truth in NetBox v4.7** — models `Site: Tel Aviv` and its nested locations (`DC01` → `Server-Room-01` → `POD-1/2` → `ROW-A/B`) across 16 racks (`A01`–`A08`, `B01`–`B08`) with every piece of active rack equipment.
- **Idempotent provisioning (`pynetbox`)** — populates the location hierarchy, racks, device types, roles, tags, management IPs, and power cabling with repeatable `0 created, 0 updated` runs.
- **2N power chain & utilization audits** — traces every cable hop from `Power-A/B` and `Power-To-UPS-A/B`, through `UPS-A/B` and `Busway-A/B`, to each rack's PDUs and device PSUs, backed by a Python audit (`scripts/rack_utilization_alert.py`) and three Ansible compliance reports (`playbooks/report_*.yml`).
- **Automated discovery (`NetBox Diode` + `Orb`)** — detects live hosts in `192.168.1.80`–`.99`, ingests SSH device facts with the `ios` NAPALM driver, and reconciles any undocumented gap into NetBox.

---

## Quick Start

> [!IMPORTANT]
> Assumes `DC1` is already provisioned (see [Full Setup](#full-setup-reproducing-dc1-end-to-end) below for a clean environment).

```bash
source scripts/load_env.sh
ansible-inventory --graph
python3 scripts/rack_utilization_alert.py --csv reports/rack_power_audit.csv
ansible-playbook playbooks/report_power_redundancy.yml
ansible-playbook playbooks/report_rack_weight.yml
ansible-playbook playbooks/report_data_quality.yml
```

---

## Full Setup: Reproducing DC1 End-to-End

<details>
<summary><strong>1. Start NetBox v4.7 (with Topology Views & Diode plugins)</strong></summary>

```bash
git clone https://github.com/ArielOhev/DC-Netbox-Lab.git
cd DC-Netbox-Lab

./docker/netbox.sh install     # clone pinned netbox-docker 5.1.2 & randomize all env secrets
./docker/netbox.sh build       # bake netbox-topology-views + netboxlabs-diode-netbox-plugin into image
./docker/netbox.sh up          # launch NetBox on http://192.168.1.80:8000 and wait until healthy
./docker/netbox.sh superuser   # create admin account
```

Create a **v2 API Token** (`nbt_...`) in the NetBox UI (**User Menu → API Tokens → Add a Token**), then set up Python and Ansible:

```bash
cp .env.example .env           # paste NETBOX_TOKEN into .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ansible-galaxy collection install -r requirements.yml

python scripts/check_netbox.py
ansible-playbook playbooks/check_netbox.yml
```

</details>

<details>
<summary><strong>2. Provision all of DC1 idempotently (Stages 2-4)</strong></summary>

> [!NOTE]
> Create the two building-level switchboards `Power-A` / `Power-B` and their feeds `Power-To-UPS-A` / `Power-To-UPS-B` in the NetBox UI first (see [`docs/design.md` §4](docs/design.md#4-power-chain--audit-model)), then run:

```bash
python scripts/create_hierarchy.py              # Region, Site, nested Locations & 16 Racks
python scripts/import_device_types.py           # Vendored DeviceTypes, ModuleTypes & PSU draw templates
python scripts/upload_device_type_images.py     # Front & rear elevation catalog images
python scripts/create_device_roles.py           # 9 DC1 DeviceRoles with color coding
python scripts/assign_rack_types.py             # APC AR3350 / AR3150 rack models & max weights
python scripts/assign_tia942_tags.py            # TIA-942 MDA / HDA / EDA cabling-area tags
python scripts/create_devices.py                # All racked devices + child blades from Excel plan
python scripts/sync_device_components.py        # Backfill ODF ports & per-PSU allocated/maximum draw
python scripts/create_power_infrastructure.py   # Power role, UPS-A/B, Busway-A/B (32 tap-offs), 32 Rack PDUs
python scripts/create_power_cables.py           # UPS <-> Busway (2) and Busway tap-off <-> PDU (32) cables
python scripts/create_server_power_cables.py    # 180 PDU <-> Device PSU1/PSU2 cables
python scripts/assign_management_ips.py         # Mgmt VRF (10.10.0.0/16), Mgmt0/iDRAC/CIMC & oob_ip
python scripts/configure_topology_views.py      # Map SVG icons, color A/B cables & create 2N topology layouts
```

</details>

<details>
<summary><strong>3. Run dynamic inventory & compliance audits (Stage 5)</strong></summary>

```bash
source scripts/load_env.sh
ansible-inventory --graph
python scripts/rack_utilization_alert.py --csv reports/rack_power_audit.csv
ansible-playbook playbooks/report_power_redundancy.yml
ansible-playbook playbooks/report_rack_weight.yml
ansible-playbook playbooks/report_data_quality.yml
```

</details>

<details>
<summary><strong>4. Live network & SSH device discovery with NetBox Diode (Stage 6)</strong></summary>

```bash
./docker/diode.sh install       # bootstrap self-hosted Diode Server in /opt/diode
./docker/diode.sh up            # start Diode Server on :8080
./docker/diode.sh wire-netbox   # inject netbox-to-diode secret into git-ignored netbox.env & recreate NetBox
```

Generate Orb Agent credentials in the NetBox UI (**Diode → Client Credentials → + Add a Credential**), add `DIODE_CLIENT_ID`, `DIODE_CLIENT_SECRET`, `SWITCH_USERNAME`, and `SWITCH_PASSWORD` to `.env`, then run:

```bash
./discovery/run_orb.sh                                    # NMAP .80-99 + SSH ios discovery of Switch_Test (.99)
python discovery/check_discovery_gaps.py --reconcile-oob  # verify 0 undocumented gaps in 192.168.1.80-99
source scripts/load_env.sh
ansible-playbook playbooks/gather_switch_facts.yml        # pull live IOS facts over SSH via nb_inventory
```

</details>

<details>
<summary><strong>5. Optional 3D data center visualization (net3d on :9000)</strong></summary>

Explore `Site: DC01` (net3d's display name for NetBox's real Site "Tel Aviv"; cosmetic only, nothing is renamed in NetBox) as a 3D glass server room with all 16 racks at true U-positions, using [net3d](https://github.com/hervehildenbrand/net3d):

```bash
./docker/net3d.sh install       # clone net3d, enable NetBox v4.7 Bearer token v2 & geocode the site
./docker/net3d.sh up            # build & launch on http://192.168.1.80:9000
```

</details>

---

## Repository Structure

```text
DC-Netbox-Lab/
├── docker/            # netbox.sh, diode.sh, net3d.sh + Dockerfile-Plugins (NetBox v4.7 + Diode + Topology Views)
├── data/              # DC1 source data: sites.yml, rack_types.yml, tia942_tags.yml, report_rules.yml, Inventory/*.xlsx, device-types/
├── scripts/           # Idempotent Python (pynetbox) provisioning, power audit & Topology Views auto-layout scripts
├── playbooks/         # Ansible playbooks: API check, 3 CSV compliance reports (+ filter_plugins/), live SSH IOS facts
├── inventory/         # Ansible dynamic inventory (netbox.netbox.nb_inventory)
├── discovery/         # Stage 6 Orb Agent config (agent.yaml, ssh_config, run_orb.sh) + 0-gap audit script
├── reports/           # Dated CSV audit output (git-ignored; committed samples live in docs/examples/)
├── docs/
│   ├── design.md      # Full DC1 architecture, modeling decisions, stages & gates
│   ├── demo-script.md # 3-4 minute demo video cue sheet
│   ├── examples/      # Sample CSV outputs from the 3 Stage 5 audit playbooks
│   └── images/        # SVG architecture/power diagrams & live NetBox screenshots
├── .env.example       # Environment variable template (zero real secrets in Git)
├── requirements.txt   # Python dependencies (pynetbox, ansible-core, openpyxl, requests, PyYAML, python-dotenv)
└── requirements.yml   # Ansible Galaxy collection (netbox.netbox)
```

---

## Roadmap

- [x] **Stage 0: Environment & repo** — reserved `192.168.1.80`–`.99`, `dc-lab-srv` (`.80`) + `EVE-NG` (`.81`).
- [x] **Stage 1: NetBox & API** — custom NetBox v4.7 Docker image, API token v2, Python `.venv` & `netbox.netbox`.
- [x] **Stage 2: Hierarchy & racks** — idempotent Region, Site, nested Locations & 16 racks (`0 created, 0 updated` on rerun).
- [x] **Stage 3: Devices** — vendored DeviceTypes, elevation images, roles, tags & all 16 front/rear rack elevations.
- [x] **Stage 4: Power & cabling** — full 2N Active-Active `Panel → Feed → UPS → Busway → Tap-Off → PDU → PSU` cable chain with live wattage rollups.
- [x] **Stage 5: Ansible inventory & reports** — `nb_inventory` + 3 REST-API CSV audit playbooks + per-rack 2N kW utilization audit.
- [x] **Stage 6: Discovery with NetBox Diode** — self-hosted Diode + Orb Agent discovering `Switch_Test` (`.99`) over SSH (`0 gaps`) + live Ansible SSH facts.
- [x] **Stage 7: Documentation, Topology Views, 3D viewer & demo guide** — SVG power/architecture diagrams, automated 2N Topology Views, `net3d` integration & demo run-of-show.

---

## Known Gaps

Intentional scope boundaries, not bugs:

- MAC addresses and `oob_ip`s for blades, blade chassis, KVM gear, and Power-role devices are deferred on purpose, and surfaced by `report_data_quality.yml`; single-corded `AP5719` KVM consoles are likewise surfaced by `report_power_redundancy.yml`.
- Two DeviceTypes (`UCSB-5108-AC2`, `UCSB-B200-M5`) have unset catalog weights, surfaced by `report_rack_weight.yml`.
- VLAN segmentation and L2 ToR-to-Core data cabling are out of scope for this power- and discovery-focused DCIM lab.

---

## Security

- All tokens, OAuth2 client credentials, and switch SSH passwords live strictly in git-ignored `.env`, `docker/netbox-docker/env/*.env`, and `/opt/diode/`: none are ever committed to Git.
- Diode's Network Discovery is restricted to `192.168.1.80-99`, so personal home-LAN devices are never scanned or published.
