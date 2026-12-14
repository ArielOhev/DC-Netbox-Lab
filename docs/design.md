# DC1 Lab Design

Engineering reference for `DC-Netbox-Lab`: facility hierarchy, rack and device model, the end-to-end 2N power chain, tooling roles, lab addressing, and the verification stages used to build `DC01` under Site `Tel Aviv`.

---

## 1. Scope

`DC-Netbox-Lab` models `DC01` in `Tel Aviv` with NetBox v4.7 as the Source of Truth:

- **Site & Location tree:** `Site: Tel Aviv` → `Location: DC01` → `Server-Room-01` → `POD-1` & `POD-2` → `ROW-A` & `ROW-B`, across **16 racks** (`A01`–`A08`, `B01`–`B08`).
- **Facility layout:** a single server room (`Server-Room-01`) housing the racks, UPS units, busways, and all distribution gear. There is no separate electrical room, as in many small/edge data centers.
- **2N power architecture:** two fully independent paths (A and B), from building switchboards and feeds through UPS units and busways down to rack PDUs and dual-PSU devices.
- **Automation & discovery:** Python (`pynetbox`) for bulk provisioning and power utilization auditing, Ansible (`netbox.netbox`) for dynamic inventory, compliance reports and SSH fact checks, and **NetBox Diode** + **Orb** for live discovery against `EVE-NG`.
- **Out of scope:** VLAN segmentation and L2 ToR-to-Core data cabling (see [section 4](#4-power-chain--audit-model)); this lab is focused on DCIM modeling, power, and discovery, not network routing.

---

## 2. Location Hierarchy

A Rack's name is just its own number (`A01`, `B05`, …): it does not repeat the Row or POD name, because NetBox already records that through the Rack's own Location field. The same applies one level up: a Row is named just `ROW-A` / `ROW-B`, and which POD it belongs to is its parent Location, not part of its name.

```mermaid
graph TD
    S[Site: Tel Aviv] --> DC[Location: DC01]
    DC --> SR[Location: Server-Room-01]
    SR --> P1[Location: POD-1]
    SR --> P2[Location: POD-2]
    P1 --> P1A[Location: ROW-A]
    P1 --> P1B[Location: ROW-B]
    P2 --> P2A[Location: ROW-A]
    P2 --> P2B[Location: ROW-B]
    P1A --> R1["Rack: A01..A04"]
    P1B --> R2["Rack: B01..B04"]
    P2A --> R3["Rack: A05..A08"]
    P2B --> R4["Rack: B05..B08"]
```

A larger, multi-building site would add `BLD-A` → `FL-01` locations between the Site and the rooms; `DC01` is small enough that one Location directly under the Site holds everything.

---

## 3. Racks, Devices & Naming

- **16 racks total:** `POD-1` holds `A01`–`A04` and `B01`–`B04`; `POD-2` holds `A05`–`A08` and `B05`–`B08`. Rack numbers are sequential across the whole site, not reset per POD.
- **Equipment layout:** a Top-of-Rack switch (U42, front), 2–3 rack servers (U10–U20), and two vertical 0U rack PDUs (left and right, rear) in every rack; Core switches only in `A01` (POD-1) and `A05` (POD-2), so losing one POD never takes down both Cores. Every ToR has two uplinks, one to each Core (32 uplink cables total), giving full redundancy without a spine layer.
- **TIA-942 tags:** `MDA` on the two Core racks, `EDA` on all the others (Tags on the Rack, not separate Locations).

| Object | Naming Pattern | Example |
| :--- | :--- | :--- |
| Site | City name | `Tel Aviv` |
| Facility / Room / POD / Row | Nested `Location` objects | `DC01` → `Server-Room-01` → `POD-1` → `ROW-A` |
| Rack | `<A/B><01-08>`, sequential site-wide | `A01`, `B05` |
| Rack PDU | `<rack>-<left/right>-PDU` | `A01-left-PDU`, `A01-right-PDU` |
| Power Panel | `Power-<A/B>` | `Power-A`, `Power-B` |
| Power Feed | `Power-To-UPS-<A/B>` | `Power-To-UPS-A`, `Power-To-UPS-B` |
| UPS | `UPS-<A/B>` | `UPS-A`, `UPS-B` |
| Busway | `Busway-<A/B>` | `Busway-A`, `Busway-B` |
| Busway Tap-Off (`PowerOutlet`) | `<rack>-<L/R>` | `A01-L`, `A01-R` |

---

## 4. Power Chain & Audit Model

Side A (`Power-A` → `Power-To-UPS-A` → `UPS-A` → `Busway-A` → `<rack>-L` → `<rack>-left-PDU`) feeds the left side of every rack; Side B (`Power-B` → `Power-To-UPS-B` → `UPS-B` → `Busway-B` → `<rack>-R` → `<rack>-right-PDU`) feeds the right side. This follows how a real track busway (e.g. Starline) distributes power: the busway is a continuous Device, and each rack gets its own tap-off box clipped onto it, modeled as a **PowerOutlet directly on the Busway Device** (one per rack per side, 16 each) so the Busway → PDU link is a real Cable like every other hop in the chain.

```mermaid
graph LR
    PA[Power-A] --> PFA[Power-To-UPS-A] --> UPSA[UPS-A] --> BWA[Busway-A] --> TLA["&lt;rack&gt;-L"] --> PDUL["&lt;rack&gt;-left-PDU"] --> PSUL[Device PSUs L]
    PB[Power-B] --> PFB[Power-To-UPS-B] --> UPSB[UPS-B] --> BWB[Busway-B] --> TRR["&lt;rack&gt;-R"] --> PDUR["&lt;rack&gt;-right-PDU"] --> PSUR[Device PSUs R]
```

### Modeling decisions

- **Building supply is a Power Panel + Power Feed, separate from the UPS.** Each side has its own main switchboard (`Power-A`, `Power-B`) at Location `DC01` (building level, not the server room), each with exactly one Power Feed cabled into its UPS's `Input` power port. Two separate switchboards, rather than one panel with two feeds, means there is no single point of failure above the UPS, as in a real 2N / Tier III-IV design. The building panels, feeds and their 2 cables are set up by hand in the NetBox UI, not by a script; `scripts/create_power_infrastructure.py` knows their names only so its old-model teardown never deletes them.
- **Feed spec:** AC, 3-phase, 400V, 630A breaker. The `UPS-A/B` DeviceType (Galaxy VL 200kVA) draws ~289A at 400V three-phase (200,000W / (400V × √3)), so the breaker is sized with roughly 2.2x headroom over that draw, to cover battery charging and inrush, at a max utilization of 80%. NetBox requires a feed type: A is `primary`, B is `redundant`, which is only NetBox's label; both sides stay Active-Active.
- **Feed utilization comes from `allocated_draw`.** NetBox 4.7 shows a feed's load by walking the chain down from the UPS `Input` port and summing each device power port's `allocated_draw` (any port with its own draw values set stops the walk there). Until the end devices' power ports have `allocated_draw` set, the feeds show 0VA, which is missing data, not a broken chain.
- **Device power draw** is split evenly across each device's power ports (one value per PSU for dual-PSU devices) and set on both `maximum_draw` and `allocated_draw`. Passive gear (ODFs, patch panels, KVM consoles) and blade servers (which draw through their chassis, not their own port) stay at 0/unset.
- **UPS and Busway are Devices**, giving them a device type, power ports, and power outlets, so the UPS → Busway link is a real power cable. NetBox has no dedicated busway object, so the busway is a Device with role `busway`.
- **Each tap-off is a Device-level PowerOutlet** on the Busway (not from the shared Busway DeviceType template, since `Busway-A` and `Busway-B` each need their own different set of 16 outlets), with `power_port` set to that Busway's own `Input` port.

### Audit model (`scripts/rack_utilization_alert.py`)

- **Per-PSU draw & exclusions:** active device power draw (`allocated_draw`, with `maximum_draw` as fallback) is summed per PDU in kW. Blades (`blade`/`parent_device`) and passive/console roles (`patch-panel`, `odf`, `kvm-console`) are excluded from load totals; an active device missing draw data is reported as an informational note, not an error.
- **2N capacity & threshold:** single-PDU reference capacity is `22.00 kW`, with an 80% overload threshold of `17.60 kW`. `NO REDUNDANCY` is flagged when fewer than two PDUs are present on a rack, and `OVERLOAD (>80%)` sets a non-zero exit code (`--strict` also fails on `NO REDUNDANCY`).
- **Dynamic hierarchy & power path tracing:** the script climbs each rack's real `Location` chain (row, pod, room, with `N/A` fallback) and Site, traces power paths up to the connected UPS (showing a partial chain, or an empty value, when unconnected), and writes the full report to `--csv`.

### Quantities

| Component | Qty | Split |
| :--- | :--- | :--- |
| Building main switchboard (Power Panel) | 2 | One per side (`Power-A`, `Power-B`), at Location `DC01` |
| Building feed (Power Feed) | 2 | One per switchboard, cabled to its UPS's `Input` |
| UPS | 2 | One per side, in `Server-Room-01` |
| Busway | 2 | One per side, spans the whole server room |
| Busway tap-off (PowerOutlet) | 32 | One per rack per side (16 racks × 2), 16 on each Busway |
| Rack PDU | 32 | Two per rack, 32A 3-phase (16 racks × 2) |

---

## 5. Lab Environment & Addressing

The full lab runs on one desktop in VMware Workstation, bridged (`VMnet0`) onto the home LAN `192.168.1.0/24`. There is no live demo; the deliverable is this repository and a recorded demo video.

All lab components use fixed addresses in **`192.168.1.80`–`192.168.1.99`**, reserved on the home router (outside the DHCP pool) so no home device can take a lab address. Diode's Network Discovery is scoped to the same range only, so home phones and PCs are never scanned or reach NetBox.

| Component | Platform | Resources | Network | IP |
| :--- | :--- | :--- | :--- | :--- |
| Home router | Physical | – | Gateway | `192.168.1.1` |
| `dc-lab-srv` | Ubuntu Server 26.04 LTS | Docker host (NetBox `:8000`, Diode `:8080`, net3d `:9000`) | Bridged LAN | `192.168.1.80` |
| `EVE-NG` | VM | 8 vCPU, 16 GB | Bridged `VMnet0`, `pnet0` = `Cloud0` | `192.168.1.81` |
| `CORE-01` (rack `A01`) / `CORE-02` (rack `A05`) | Cisco IOSvL2 in EVE-NG | ~1 GB each | `Vlan197` → `Cloud0` | `.91` / `.92` |
| `TOR-01` (rack `A01`) / `TOR-02` (rack `A02`) | Cisco IOSvL2 | ~1 GB each | `Vlan197` | `.93` / `.94` |
| `Switch_Test` | Cisco IOSvL2 | ~1 GB | `Vlan197` | `.99` |

> [!NOTE]
> Only these 5 switches actually run in EVE-NG. The rest of `DC1` (16 racks' worth) exists only in NetBox, as in a real data center where most documented gear is rarely touched. `Switch_Test` is intentionally **not** in NetBox: it is the undocumented device Diode must find.

**Containers on `dc-lab-srv`:**

- **NetBox**, from the official `netbox-docker` project (pinned `5.1.2`, NetBox v4.7), on port `8000`.
- **NetBox Diode server** (self-hosted, Community tier): accepts discovered data and writes it into NetBox through the `netboxlabs-diode-netbox-plugin`.
- **Orb agent** (NetBox Discovery): runs Network Discovery against `192.168.1.80`–`.99` (finds any live IP, no credentials needed) and Device Discovery with the `ios` NAPALM driver against the known Cisco IOSvL2 switches (SSH login, pulling real facts like hostname and serial straight into NetBox).

Adding the Diode plugin and Topology View means the NetBox image is no longer pulled as-is: it is built from a small `Dockerfile` in `docker/` that starts from the pinned upstream image and adds `plugin-requirements.txt` + `configuration/plugins.py`.

**API access:** NetBox API token v2 (prefix `nbt_`, sent as `Authorization: Bearer <token>`), stored only in `.env`.

---

## 6. Python vs. Ansible

Python builds `DC1` from scratch and reconciles discovery data. Ansible uses NetBox as the Source of Truth for day-2 operations and reporting. Both read the same data files in `data/` and the same token from `.env`.

| Task | Tool | Why |
| :--- | :--- | :--- |
| Load all of `DC1` from YAML (site, racks, devices, power, cables) | Python (`pynetbox`) | Many objects with dependencies; easy to show idempotency with a created/updated/unchanged summary |
| Review what Diode discovered and reconcile it into `DC1` | Python / NetBox UI | Diode writes to a staging area; a human or script decides what to merge |
| VLANs, prefixes, management IPs | Ansible (`netbox.netbox`) | Small, readable day-to-day changes |
| Onboard a single device from a template | Ansible | How a DC engineer adds a device on day 2 |
| Dynamic inventory and audit reports | Ansible (`nb_inventory`) | Pulls devices by site, role and model, with no static hosts file |

---

## 7. Stages & Gates

Each stage closes only when its gate check passes on the lab server.

<details>
<summary><strong>Stage 0 — Environment & repo</strong></summary>

Reserve `192.168.1.80`–`.99` on the router, install `dc-lab-srv` (bridged, `.80`) with Docker and git, give EVE-NG the fixed address `.81`, and create this repository.
- [x] `ping 192.168.1.1` and `ping 192.168.1.99` work from `dc-lab-srv`
- [x] `docker compose version` and `git --version` work
- [x] The repository exists with the folder structure and README

</details>

<details>
<summary><strong>Stage 1 — NetBox & API</strong></summary>

NetBox in Docker, API token v2, Python environment and the Ansible collection.
- [x] NetBox UI is up at `http://192.168.1.80:8000`
- [x] A Python check script prints the NetBox version using the token from `.env`
- [x] An Ansible check playbook connects to NetBox

</details>

<details>
<summary><strong>Stage 2 — Hierarchy & racks</strong></summary>

Region, Site (`Tel Aviv`), Location (`DC01`, `Server-Room-01`, PODs, rows) and 16 racks, from YAML via Python.
- [x] The NetBox tree matches the hierarchy diagram in [section 2](#2-location-hierarchy)
- [x] A second run reports `0 created, 0 updated`

</details>

<details>
<summary><strong>Stage 3 — Devices</strong></summary>

Manufacturers, device types from the NetBox Device Type Library, roles, ToRs, Cores and servers at exact U positions.
- [x] All 16 rack elevations are populated, front and rear

Known gaps, left open on purpose:
- MAC addresses and management IPs for Blades, Blade Chassis and KVM Console/Switch, deferred to be handled separately.
- Two DeviceTypes (`UCSB-5108-AC2`, `UCSB-B200-M5`) still missing a final weight value.
- A handful of DeviceTypes still missing or have mismatched catalog images.

</details>

<details>
<summary><strong>Stage 4 — Power & cabling</strong></summary>

The full power chain described in [section 4](#4-power-chain--audit-model), every hop a real Cable. Both sides are Active-Active.
- [x] Power trace from a device's power port reaches its rack's `-left-PDU`/`-right-PDU`, and from there to its feeding Busway's tap-off outlet
- [x] A second run of every Stage 4 script reports 0 created/updated

</details>

<details>
<summary><strong>Stage 5 — Ansible inventory & reports</strong></summary>

`DC1`'s Devices are a model: none of their `10.10.x.x` management IPs exist on the real network, so Stage 5 does not connect to anything. It's NetBox as a dynamic Ansible inventory, plus three audit reports built entirely from NetBox's own REST API.

- **`inventory/netbox.yml`** (`netbox.netbox.nb_inventory`): reads `api_endpoint`/`token` from `NETBOX_API`/`NETBOX_TOKEN` (`source scripts/load_env.sh` first). `oob_ip_as_primary_ip: true` is required, since every Device's management address here is its `oob_ip`, not `primary_ip4/6`.
- **Three report playbooks** (`playbooks/report_*.yml`): each writes a dated CSV to the git-ignored `reports/` directory and fails (non-zero exit) if it finds a problem.
  - `report_power_redundancy.yml` — flags any active Device with power ports whose left/right PDU split is missing or uneven.
  - `report_rack_weight.yml` — flags a rack at/over 80% of its `max_weight`, or holding a Device whose DeviceType has no weight at all.
  - `report_data_quality.yml` — one row per active Device, OK/MISSING for every field its DeviceRole requires (per `data/report_rules.yml`), N/A for one it doesn't.

```bash
source scripts/load_env.sh
ansible-inventory --graph
ansible-playbook playbooks/report_power_redundancy.yml
ansible-playbook playbooks/report_rack_weight.yml
ansible-playbook playbooks/report_data_quality.yml
```

- [x] `ansible-inventory --graph` shows the groups from NetBox
- [x] All 3 report playbooks run against the real NetBox, with correct pass/fail behavior

</details>

<details>
<summary><strong>Stage 6 — Discovery with NetBox Diode</strong></summary>

Diode server + Orb agent (Network Discovery on `192.168.1.80-99`, Device Discovery with the `ios` driver on `Switch_Test`), reconciled into `DC1`.

- **`docker/diode.sh`**: deploys the self-hosted Diode Server stack and injects the Diode client secret into NetBox's environment, with zero secrets in Git.
- **`discovery/agent.yaml` + `discovery/run_orb.sh`**: runs `netboxlabs/orb-agent` with Network Discovery (scoped to `.80`–`.99`) and Device Discovery (`driver: ios`) against `Switch_Test`.
- **`discovery/check_discovery_gaps.py`**: audits every IP in `192.168.1.80-99`, failing if any live IP is undocumented, and optionally mirroring `primary_ip4` onto `oob_ip` (`--reconcile-oob`).
- **`playbooks/gather_switch_facts.yml`**: connects to `Switch_Test` over SSH and asserts the live IOS hostname/serial match NetBox.

- [x] Diode's Network Discovery detects `Switch_Test` is alive and not in NetBox
- [x] Device Discovery with the `ios` driver logs into `Switch_Test` over SSH and pulls real facts into NetBox automatically
- [x] A re-scan after reconciling reports 0 gaps in `.80`–`.99`

</details>

<details>
<summary><strong>Stage 7 — Documentation, Visual Topologies & Demo</strong></summary>

Screenshots, SVG architecture & 2N power-chain diagrams, automated Topology Views layouts, an optional 3D visualization via `net3d`, this README, and the demo cue sheet.
- [x] Someone new to the project understands it from the README within a minute
- [x] Architecture & power diagrams, live NetBox screenshots, Topology Views layouts, `net3d` runner, and demo run-of-show committed

</details>

---

## 8. Known Gaps

Intentional scope boundaries, not bugs:

- MAC addresses and `oob_ip`s for blades, blade chassis, KVM gear, and Power-role devices are deferred on purpose, and surfaced by `report_data_quality.yml`; single-corded `AP5719` KVM consoles are likewise surfaced by `report_power_redundancy.yml`.
- Two DeviceTypes (`UCSB-5108-AC2`, `UCSB-B200-M5`) have unset catalog weights, surfaced by `report_rack_weight.yml`.
- VLAN segmentation and L2 ToR-to-Core data cabling are out of scope for this power- and discovery-focused DCIM lab.

---

## 9. Demo Video (3-4 minutes)

1. The `DC1` structure in NetBox: site, rooms, PODs and racks.
2. Running the Python script that builds `DC1` from scratch, then a second run showing 0 changes.
3. A rack elevation, and a power trace from a ToR all the way up to its building switchboard.
4. An Ansible playbook producing an audit report from NetBox.
5. Powering on `Switch_Test` in EVE-NG, Diode's Network Discovery flagging it as unknown, and Device Discovery pulling it into NetBox automatically with real facts.
6. The Topology View plugin showing the DC1 power chain as one continuous path, and the ToR/Core cabling.

---

## 10. Plugins

| Plugin | Added? | Why |
| :--- | :--- | :--- |
| **Topology View** | Yes, in Stage 4 | Visualizes the UPS→Busway→PDU→device power chain (every hop a real Cable) and ToR↔Core cabling. |
| **NetBox Diode** | Yes, in Stage 6 | Native NetBox discovery; no second scanning tool to run. |
| **BGP Plugin** | No | `DC1`'s network is plain L2 (ToR dual-homed to both Cores, no routing protocol): the BGP plugin would model nothing real here. |
