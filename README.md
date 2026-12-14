# DC-Netbox-Lab

> **Automated Data Center Infrastructure Management (DCIM) & Network Source-of-Truth Lab**
> Full-lifecycle model of a 16-rack Tier-III/IV data center (`DC1` in Tel Aviv) built idempotently in **NetBox v4.7** with **Python (`pynetbox`)** and **Ansible (`netbox.netbox`)**, complete with a **2N Active-Active busway power chain**, automated compliance reports, **NetBox Diode** live network/SSH discovery against **EVE-NG**, and **2D/3D visual topologies**.

> 📐 **Full engineering design:** [`docs/design.md`](docs/design.md) · 🎬 **Demo run-of-show:** [`docs/demo-script.md`](docs/demo-script.md)

![DC-Netbox-Lab Architecture & Automated Discovery Pipeline](docs/images/lab-architecture.svg)

---

## DC1 in 60 Seconds

In real data centers, inventory drifts: gear gets racked, cabled, and powered on without updating DCIM. **DC-Netbox-Lab** solves that end-to-end across five pillars:

1. **NetBox v4.7 as the Single Source of Truth:** Region `Israel` → Site `Tel Aviv` → `DC01` → `Server-Room-01` → `POD-1` & `POD-2` → `ROW-A` & `ROW-B` → **16 racks (`A01`–`A08`, `B01`–`B08`)** populated with 170+ switches, rack servers, UCS blade chassis/blades, ODFs, KVMs, and 0U vertical PDUs.
2. **Idempotent Bulk Provisioning (`pynetbox`):** Python scripts build the entire hierarchy, device catalog, elevation images, rack equipment, management IPs (`Mgmt` VRF), and 216 power cables from YAML & Excel. Re-running any script reports **`0 created, 0 updated`**.
3. **True 2N Active-Active Power Chain (Every Hop a Real `Cable`):** Modeled after a real Starline track busway — **Building Switchboard (`Power-A/B`) → Power Feed (`Power-To-UPS-A/B`, 400V 3-Ph 63A) → `UPS-A/B` → `BUSWAY-A/B` → 32 Tap-Off `PowerOutlet`s (`<rack>-L/R`) → 32 Rack PDUs (`AP8886` 22 kW) → Dual-PSU Devices**, aggregating ~34.5 kVA per side.
4. **Day-2 Auditing with Ansible (`nb_inventory`):** Dynamic inventory directly from NetBox (zero static hosts files) powering automated CSV compliance audits for **2N power redundancy**, **per-rack 80% power capacity (`17.6 kW`)**, **rack weight limits**, and **data quality**.
5. **Zero-Gap Live Discovery (`NetBox Diode` + `Orb Agent`):** Scans the isolated lab block (`192.168.1.80`–`.99`) via NMAP, detects an undocumented Cisco IOSvL2 switch (`Switch_Test` at `.99`) running in **EVE-NG**, pulls its real hostname, serial (`91DM0YWWKFC`), interfaces, and IP into NetBox over SSH (`ios` NAPALM driver), and immediately exposes it to Ansible SSH automation.

---

## 2N Active-Active Power Chain

![DC1 2N Active-Active Power Chain](docs/images/dc1-power-chain.svg)

- **Zero custom-field shortcuts:** every link from `Power-A` / `Power-B` down to `PSU1` / `PSU2` is a discrete, cable-terminable NetBox object.
- **Per-PSU power draw:** each device's rated wattage is split evenly across `PSU1` (Side A / Left PDU) and `PSU2` (Side B / Right PDU) on `allocated_draw` and `maximum_draw`, enabling live upstream utilization rollups on `UPS-A/B` and `Power-To-UPS-A/B`.

---

## Visual Tour (Live NetBox Screenshots)

### 1. Location Hierarchy & 16-Rack Footprint (`DC01 → Server-Room-01 → POD-1/2 → ROW-A/B`)
![NetBox Location Hierarchy](docs/images/01-location-hierarchy.png)

### 2. Full Front & Rear Rack Elevation (`Rack A02`)
![Rack A02 Front and Rear Elevation](docs/images/02-rack-elevation.png)

### 3. Dual-Corded A/B Server Power Split (`PSU1 → Left PDU`, `PSU2 → Right PDU`)
![Dual-PSU Power Ports and Draw](docs/images/03-dual-pdu-power-ports.png)

### 4. Automated 2N Power Topology Views (Blue = Side A, Green = Side B)
**End-to-End Rack `A02` Power Path (`Power-A/B → Feeds → UPS-A/B → Busway-A/B → A02 PDUs → Rack Gear`):**
*(Notice single-corded KVM console `dc1-p1-a2-lcd01` visibly receiving only Side-A blue power — automatically flagged by `report_power_redundancy.yml`!)*
![Rack A02 2N Power Topology View](docs/images/04a-topology-rack-2n-power.png)

**Facility-Wide `DC1` 2N Power Backbone (All 16 Racks / 32 Rack PDUs):**
![DC1 Facility Power Backbone Topology View](docs/images/04b-topology-dc1-power-backbone.png)

### 5. Live Undocumented Switch Onboarded Automatically by NetBox Diode (`Switch_Test` `.99`)
![Diode Discovered Switch_Test in NetBox](docs/images/05-diode-switch-test.png)

### 6. Interactive 3D Data Center Floor Plan (`net3d`: `DC01 → POD-1 & POD-2 → ROW-A / ROW-B`)
![3D Data Center POD-1 and POD-2 View in net3d](docs/images/06-net3d-dc01-pods.png)

---

## Lab Network & Components

Everything runs on VMware Workstation bridged (`VMnet0`) onto `192.168.1.0/24` using a reserved block **`192.168.1.80`–`192.168.1.99`** (outside home DHCP). Diode's Network Discovery is strictly scoped to `.80`–`.99` so home devices are never scanned.

| Component | Platform | Role | IP |
| :--- | :--- | :--- | :--- |
| Home router | Physical | Default gateway | `192.168.1.1` |
| `dc-lab-srv` | Ubuntu Server 26.04 LTS | Docker (NetBox `:8000`, Diode `:8080`, net3d `:9000`), Python & Ansible | `192.168.1.80` |
| `EVE-NG` | VM (`Cloud0` / `pnet0` bridged) | Cisco IOSvL2 network emulation (`VLAN 197`) | `192.168.1.81` |
| `CORE-01` / `CORE-02` | Cisco IOSvL2 in EVE-NG | Core switch pair (Racks `A01` & `A05`) | `192.168.1.91` / `.92` |
| `TOR-01` / `TOR-02` | Cisco IOSvL2 in EVE-NG | POD-1 ToR switches (Racks `A01` & `A02`) | `192.168.1.93` / `.94` |
| `Switch_Test` | Cisco IOSvL2 in EVE-NG | **Undocumented live target** discovered & onboarded by Diode | `192.168.1.99` |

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
├── reports/           # Dated CSV audit output (git-ignored) — committed samples live in docs/examples/
├── docs/
│   ├── design.md      # Full DC1 architecture, modeling decisions, stages & gates
│   ├── demo-script.md # 3–4 minute demo video cue sheet
│   ├── examples/      # Sample CSV outputs from the 3 Stage 5 audit playbooks
│   └── images/        # SVG architecture/power diagrams & live NetBox screenshots
├── .env.example       # Environment variable template (zero real secrets in Git)
├── requirements.txt   # Python dependencies (pynetbox, ansible-core, openpyxl, requests, PyYAML, python-dotenv)
└── requirements.yml   # Ansible Galaxy collection (netbox.netbox)
```

---

## Getting Started & Reproducing `DC1` End-to-End

### 1. Start Custom NetBox v4.7 (with Topology Views & Diode Plugins)

```bash
git clone https://github.com/ArielOhev/DC-Netbox-Lab.git
cd DC-Netbox-Lab

./docker/netbox.sh install     # clone pinned netbox-docker 5.1.2 & randomize all env secrets
./docker/netbox.sh build       # bake netbox-topology-views + netboxlabs-diode-netbox-plugin into image
./docker/netbox.sh up          # launch NetBox on http://192.168.1.80:8000 and wait until healthy
./docker/netbox.sh superuser   # create admin account
```

Create a **v2 API Token** (`nbt_...`) in NetBox UI (**User Menu → API Tokens → Add a Token**), then set up Python & Ansible:

```bash
cp .env.example .env           # paste NETBOX_TOKEN into .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ansible-galaxy collection install -r requirements.yml

python scripts/check_netbox.py
ansible-playbook playbooks/check_netbox.yml
```

### 2. Provision All of `DC1` Idempotently (Stages 2–4)

*(Note: create the two building-level switchboards `Power-A` / `Power-B` and feeds `Power-To-UPS-A` / `Power-To-UPS-B` in NetBox UI per [`docs/design.md` §4](docs/design.md#4-power-chain), then run:)*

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

### 3. Run Dynamic Inventory & Compliance Audits (Stage 5)

```bash
source scripts/load_env.sh
ansible-inventory --graph
python scripts/rack_utilization_alert.py --csv reports/rack_power_audit.csv
ansible-playbook playbooks/report_power_redundancy.yml
ansible-playbook playbooks/report_rack_weight.yml
ansible-playbook playbooks/report_data_quality.yml
```

### 4. Live Network & SSH Device Discovery with NetBox Diode (Stage 6)

```bash
./docker/diode.sh install       # bootstrap self-hosted Diode Server in /opt/diode
./docker/diode.sh up            # start Diode Server on :8080
./docker/diode.sh wire-netbox   # inject netbox-to-diode secret into git-ignored netbox.env & recreate NetBox
```

Generate Orb Agent credentials in NetBox UI (**Diode → Client Credentials → + Add a Credential**), add `DIODE_CLIENT_ID`, `DIODE_CLIENT_SECRET`, `SWITCH_USERNAME`, and `SWITCH_PASSWORD` to `.env`, and run:

```bash
./discovery/run_orb.sh                                    # NMAP .80-99 + SSH ios discovery of Switch_Test (.99)
python discovery/check_discovery_gaps.py --reconcile-oob  # verify 0 undocumented gaps in 192.168.1.80-99
source scripts/load_env.sh
ansible-playbook playbooks/gather_switch_facts.yml        # pull live IOS facts over SSH via nb_inventory
```

### 5. Optional 3D Data Center Visualization (`net3d` on `:9000`)

Explore `Site: DC01` (net3d's display name for NetBox's real Site "Tel Aviv" - cosmetic only, nothing is renamed in NetBox) → 3D glass server room → all 16 racks at true U-positions using [net3d](https://github.com/hervehildenbrand/net3d):

```bash
./docker/net3d.sh install       # clone net3d, enable NetBox v4.7 Bearer token v2 & geocode the site
./docker/net3d.sh up            # build & launch on http://192.168.1.80:9000
```

---

## Roadmap

- [x] **Stage 0 — Environment & repo:** reserved `192.168.1.80`–`.99`, `dc-lab-srv` (`.80`) + `EVE-NG` (`.81`).
- [x] **Stage 1 — NetBox & API:** custom NetBox v4.7 Docker image, API token v2, Python `.venv` & `netbox.netbox`.
- [x] **Stage 2 — Hierarchy & racks:** idempotent Region, Site, nested Locations & 16 racks (`0 created, 0 updated` on rerun).
- [x] **Stage 3 — Devices:** vendored DeviceTypes, elevation images, roles, tags & all 16 front/rear rack elevations.
- [x] **Stage 4 — Power & cabling:** full 2N Active-Active `Panel → Feed → UPS → Busway → Tap-Off → PDU → PSU` cable chain with live wattage rollups.
- [x] **Stage 5 — Ansible inventory & reports:** `nb_inventory` + 3 REST-API CSV audit playbooks + per-rack 2N kW utilization audit.
- [x] **Stage 6 — Discovery with NetBox Diode:** self-hosted Diode + Orb Agent discovering `Switch_Test` (`.99`) over SSH (`0 gaps`) + live Ansible SSH facts.
- [x] **Stage 7 — Documentation, Topology Views, 3D viewer & demo guide:** SVG power/architecture diagrams, automated 2N Topology Views, `net3d` integration & demo run-of-show.

---

## Known Gaps (Intentional Scope Boundaries)

- MAC addresses and `oob_ip`s for Blades, Blade Chassis, KVM gear, and Power devices are deferred on purpose (and intentionally surfaced by `report_data_quality.yml`, while single-corded `AP5719` KVM consoles are surfaced by `report_power_redundancy.yml`).
- Two DeviceTypes (`UCSB-5108-AC2`, `UCSB-B200-M5`) have unset catalog weights (surfaced by `report_rack_weight.yml`).
- VLAN segmentation and L2 ToR↔Core data cabling are out of scope for this power- and discovery-focused DCIM lab.

---

## Security

- All tokens, OAuth2 client credentials, and switch SSH passwords live strictly in git-ignored `.env`, `docker/netbox-docker/env/*.env`, and `/opt/diode/` — never in Git.
- Diode Network Discovery is restricted to `192.168.1.80-99` so personal home-LAN devices are never scanned or published.
