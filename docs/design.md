# DC1 Lab Design

This document is the design reference for `DC-Netbox-Lab`: what `DC1` looks like, how it maps to NetBox, how the lab network is addressed, which tool does what, and the stages used to build it.

---

## 1. Scope

One small but realistic data center, `DC01`, in Tel Aviv:

- 1 site (the city), 1 Location (`DC01`) for the building/facility
- 1 server room only — no separate electrical room. The UPS, busway and all power gear live in the server room, same as many small/edge data centers
- 2 PODs, each with 2 rows (A and B) of 4 racks: **16 racks total**
- A full **A/B power chain** from the UPS down to the rack PDU, modeled on how a real busway (e.g. Starline track busway) feeds racks through tap-off boxes
- A **Core switch pair**, with every ToR dual-homed to both Cores

NetBox is the Source of Truth. Python and Ansible write to it, and NetBox's own **Diode** discovery service finds live devices that were never documented — no third-party scanner needed.

---

## 2. Location hierarchy

The hierarchy is built in NetBox from a Region, a Site and nested Locations. The Site is the city (`Tel Aviv`); the specific facility is a Location (`DC01`) underneath it, so a second data center in the same city would be a sibling Location, not a new Site.

A Rack's name is just its own number (`A01`, `B05`, …) — it does not repeat the Row or POD name, because NetBox already records that through the Rack's own Location field. The same applies one level up: a Row is named just `ROW-A` / `ROW-B`, and which POD it belongs to is its parent Location, not part of its name.

```mermaid
graph TD
    R[Region: Israel] --> S[Site: Tel Aviv]
    S --> DC[Location: DC01]
    DC --> SR[Location: Server-Room-01]
    SR --> P1[Location: POD-1]
    SR --> P2[Location: POD-2]
    P1 --> P1A[Location: ROW-A]
    P1 --> P1B[Location: ROW-B]
    P2 --> P2A[Location: ROW-A]
    P2 --> P2B[Location: ROW-B]
    P1A --> R1[Rack: A01]
    P1A --> R2[Rack: A02]
    P1A --> R3[Rack: A03]
    P1A --> R4[Rack: A04]
    P1B --> R5[Rack: B01]
    P1B --> R6[Rack: B02]
    P1B --> R7[Rack: B03]
    P1B --> R8[Rack: B04]
    P2A --> R9[Rack: A05]
    P2A --> R10[Rack: A06]
    P2A --> R11[Rack: A07]
    P2A --> R12[Rack: A08]
    P2B --> R13[Rack: B05]
    P2B --> R14[Rack: B06]
    P2B --> R15[Rack: B07]
    P2B --> R16[Rack: B08]
```

There is no separate electrical/gray-space room and no building/floor layer in this lab: `DC01` is small enough that the Location directly under the Site holds everything (one server room, which holds the power gear too). A larger multi-building site would add `BLD-A` → `FL-01` locations between the Site and the rooms.

---

## 3. Racks and devices

### Per rack

| Component | Qty per rack | Position | Notes |
| :--- | :--- | :--- | :--- |
| ToR switch | 1 | U42, front | Two uplinks, one to each Core |
| Servers (placeholder) | 2–3 | U10–U20 | Give the rack elevation a realistic look |
| Rack PDU | 2 (left and right), 32A 3-phase | 0U, rear, vertical | One per power side |
| Core switch | 1 | U40, front | Only in rack `A01` (POD1, row A) and rack `A05` (POD2, row A) |

The Core pair is split across the two PODs, so losing one POD does not take down both Cores. Every one of the 16 ToRs has two uplink cables, one to each Core — 32 uplink cables in total, giving full redundancy without building a spine layer.

Two cabling-area Tags (TIA-942 terminology) are added in Stage 4: `MDA` on the two Core racks, `EDA` on all the others. These are just Tags on the Rack — not new Locations.

### Naming

A Rack's number is sequential across the whole site, not reset per POD: row A gets `A01`–`A08` (POD1: `A01`–`A04`, POD2: `A05`–`A08`), row B gets `B01`–`B08` the same way. ToR, Core and server naming isn't decided yet — that's a Stage 3 question.

| Object | Pattern | Example |
| :--- | :--- | :--- |
| Row (Location) | `ROW-<A/B>`, a child Location of its POD | `ROW-A` |
| Rack | `A0<n>` / `B0<n>`, sequential site-wide | `A01`, `A05` |
| Rack PDU | `<rack>-<left/right>-PDU` | `A01-left-PDU` |
| Building main switchboard (Power Panel) | `Power-<A/B>` | `Power-A` |
| Building feed (Power Feed) | `Power-To-UPS-<A/B>` | `Power-To-UPS-A` |
| UPS | `UPS-<A/B>` | `UPS-A` |
| Busway | `BUSWAY-<A/B>` | `BUSWAY-A` |
| Busway tap-off (PowerOutlet) | `<rack>-<L/R>` | `A01-L` |

---

## 4. Power chain

Two fully separate sides, A and B, from the building's main switchboard to the device power supply. Each side starts at its own building-level main switchboard (`Power-A`/`Power-B`, a Power Panel at Location `DC01`), whose Power Feed is cabled into that side's UPS. From the UPS down, everything is inside `Server-Room-01` (there is no separate electrical room — the UPS and busway live in the server room, as in many small/edge facilities). Every step is an object in NetBox, so a device can be traced all the way up to the building switchboard.

This follows how a real track busway (e.g. Starline) distributes power: the busway itself is a continuous device, and each rack gets its own **tap-off box** clipped onto it — a small box with its own breaker, feeding exactly one rack PDU. A tap-off box IS a discrete, cable-terminable connector: it's modeled as a **PowerOutlet directly on the Busway Device** (one per rack per side, 16 each), not as a separate Device or Panel object, so the Busway → PDU link is a real Cable like every other hop in the chain.

```mermaid
graph LR
    PNLA[Power-A panel] --> PFA[Power-To-UPS-A feed]
    PFA --> UPSA[UPS-A]
    UPSA --> BWA[BUSWAY-A]
    BWA --> OA[A01-L outlet]
    OA --> PDUA[A01-left-PDU]
    PDUA --> PSU1[ToR in A01, PSU1]

    PNLB[Power-B panel] --> PFB[Power-To-UPS-B feed]
    PFB --> UPSB[UPS-B]
    UPSB --> BWB[BUSWAY-B]
    BWB --> OB[A01-R outlet]
    OB --> PDUB[A01-right-PDU]
    PDUB --> PSU2[ToR in A01, PSU2]
```

The A side (`Power-A`/`UPS-A`/`BUSWAY-A`) always feeds each rack's **left** tap-off/PDU; the B side (`Power-B`/`UPS-B`/`BUSWAY-B`) always feeds the **right** one. This holds for every one of the 16 racks, not just `A01` shown above.

### Modeling decisions

- **The building supply is a Power Panel + Power Feed, separate from the UPS.** Each side has its own main switchboard (`Power-A`, `Power-B`), each a Power Panel at Location `DC01` (building level, not the server room), each with exactly one Power Feed (`Power-To-UPS-A`, `Power-To-UPS-B`) cabled into its UPS's `Input` power port. The UPS stays an independent Device - it isn't an attribute of the feed. Two separate switchboards (not one panel with two feeds) means there is no single point of failure above the UPS, as in a real 2N / Tier III-IV design. Feed spec: AC, 3-phase, 400V, 630A breaker - the Galaxy VL 200kVA draws ~289A at 400V three-phase (200,000W / (400V × √3)), so the breaker is sized with the same ~2.2x headroom over that draw as the smaller Galaxy VS 20kVA this replaced (63A breaker over its ~29A draw), to cover battery charging and inrush, max utilization 80%. NetBox requires a feed type: A is `primary`, B is `redundant` - only NetBox's A/B label, both sides are still Active-Active.
- **Feed utilization comes from `allocated_draw`.** NetBox 4.7 shows a feed's load by walking the chain down from the UPS `Input` port and summing each device power port's `allocated_draw` (any port with its own draw values set stops the walk there). Until the end devices' power ports have `allocated_draw` set, the feeds show 0VA - that's missing data, not a broken chain.
- **Device power draw.** Each device's `Max Power (W)` (from the inventory spreadsheet) is split evenly across its power ports (one value per PSU for dual-PSU devices), and set on both `maximum_draw` and `allocated_draw` (VA) - there's no separate real-vs-rated figure in this lab's data, so they match. This is what lets a Power Feed show a non-zero "Utilization (allocated)" instead of 0VA: NetBox only aggregates a port's draw upward from devices whose own power ports carry a value, it doesn't infer one. Passive gear (ODFs, patch panels, KVM consoles) and blade servers (which draw through their chassis, not their own port) stay at 0/unset.
- **The building panels, feeds and their 2 cables are set up by hand in the NetBox UI**, not by a script (Ariel's call - 2 panels, 2 feeds, 2 cables). `scripts/create_power_infrastructure.py` knows their names only so its old-model teardown never deletes them.
- **UPS and Busway are Devices.** That gives them a device type, power ports and power outlets, and the UPS → Busway link is a real power cable. NetBox has no busway object, so the busway is a Device with the role `busway`.
- **Each tap-off is a Device-level PowerOutlet on the Busway**, not from the shared Busway DeviceType template (Busway-A and Busway-B each need their own different set of 16 outlets, named `<rack>-L`/`<rack>-R`), with `power_port` set to that Busway's own "Input" port - so the whole busway run shares one input, and each tap-off is a real, separately-terminable outlet off it. Its connector type matches the Rack PDU's own power port (`iec-60309-3p-n-e-9h`), not the Busway's own "Input" port type.
- **One outlet per rack per side**, cabled straight to that rack's `-left-PDU`/`-right-PDU` - this is the real-world behavior of a busway tap-off box, not a shared panel feeding several racks, and it means every hop UPS → Busway → PDU → device is now a real Cable NetBox can trace and show in Topology View, with nothing bridged by a custom field.

An earlier version of this model assumed a busway tap-off wasn't a discrete terminable connector in NetBox, and represented it as a separate Power Panel Device linked to its Busway only by a `fed_from` custom field (not a Cable) - which is why Topology View used to show two disconnected clusters (UPS↔Busway, and separately PDU↔device) instead of one continuous chain. That assumption was wrong; the PowerOutlet model above replaces it.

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

## 5. Lab environment

The full lab runs on one desktop in VMware Workstation, bridged (VMnet0) onto the home LAN `192.168.1.0/24`. There is no live demo: the deliverable is this repository and a recorded demo video.

### Lab address range

All lab components use fixed addresses in **`192.168.1.80`–`192.168.1.99`**. The range is reserved on the home router (outside the DHCP pool), so no home device can take a lab address.

Diode's Network Discovery backend scans a configured range for live hosts with no login needed. Its scope is set to `192.168.1.80`–`.99` only (not the whole `/24`), so home phones and PCs never reach NetBox, the repository or the video.

### Hosts and addresses

| Component | Platform | Resources | Network | IP |
| :--- | :--- | :--- | :--- | :--- |
| Home router | Physical | – | Gateway | `192.168.1.1` |
| `dc-lab-srv` | Ubuntu Server 26.04 LTS | Docker host | Bridged LAN | `192.168.1.80` |
| EVE-NG | VM | 8 vCPU, 16 GB | Bridged VMnet0, `pnet0` = Cloud0 | `192.168.1.81` |
| `CORE-01` (rack `A01`, POD1) / `CORE-02` (rack `A05`, POD2) | Cisco IOSvL2 in EVE-NG | ~1 GB each | Vlan197 → Cloud0 | `.91` / `.92` |
| `TOR-01` (rack `A01`) / `TOR-02` (rack `A02`) | Cisco IOSvL2 | ~1 GB each | Vlan197 | `.93` / `.94` |
| `Switch_Test` | Cisco IOSvL2 | ~1 GB | Vlan197 | `.99` |

Only these 5 switches actually run in EVE-NG. The rest of `DC1` (16 racks' worth) exists only in NetBox, as in a real data center where most documented gear is rarely touched. `Switch_Test` is intentionally **not** in NetBox: it is the undocumented device that Diode must find.

### Containers on dc-lab-srv

- **NetBox** from the official `netbox-docker` project (pinned `5.1.2`, NetBox v4.7), on port `8000`.
- **NetBox Diode server** (self-hosted, Community tier) — accepts discovered data and writes it into NetBox through the `netboxlabs-diode-netbox-plugin`.
- **Orb agent** (NetBox Discovery) — runs Network Discovery against `192.168.1.80`–`.99` (finds any live IP, no credentials) and Device Discovery with the `ios` NAPALM driver against the known Cisco IOSvL2 switches (SSH login, pulls real facts like hostname and serial straight into NetBox).

Adding the Diode plugin and Topology View (below) means the NetBox image is no longer pulled as-is — it is **built from a small `Dockerfile`** in `docker/` that starts from the pinned upstream image and adds `plugin-requirements.txt` + `configuration/plugins.py`, same pattern the course uses.

### API access

NetBox API token **v2** (prefix `nbt_`, sent as `Authorization: Bearer <token>`), stored only in `.env`.

---

## 6. Python vs. Ansible

Python builds `DC1` from scratch and compares data sources. Ansible uses NetBox as the Source of Truth for day-2 operations and reporting. Each tool appears where it is used in real operations.

| Task | Tool | Why |
| :--- | :--- | :--- |
| Load all of `DC1` from YAML (site, racks, devices, power, cables) | Python (`pynetbox`) | Many objects with dependencies; easy to show idempotency with a created / updated / unchanged summary |
| Review what Diode discovered and reconcile it into `DC1` | Python / NetBox UI | Diode writes to a staging area; a human or script decides what to merge |
| VLANs, prefixes, management IPs | Ansible (`netbox.netbox`) | Small, readable day-to-day changes |
| Onboard a single device from a template | Ansible | How a DC engineer adds a device on day 2 |
| Dynamic inventory and audit report | Ansible (`nb_inventory`) | Pulls switches by site, role and model with no static hosts file |

Both read the same data files in `data/` (`sites.yml`, `racks.yml`, `power.yml`, `devices.yml`, `cables.yml`) and the same token from `.env`. Change a value in YAML (for example, add a rack), run one command, and see the result in NetBox.

---

## 7. Stages and gates

Each stage closes only when its gate check passes on the lab server.

### Stage 0 — Environment & repo
Reserve `192.168.1.80`–`.99` on the router, install `dc-lab-srv` (bridged, `.80`) with Docker and git, give EVE-NG the fixed address `.81`, and create this repository.
- [x] `ping 192.168.1.1` and `ping 192.168.1.99` work from `dc-lab-srv`
- [x] `docker compose version` and `git --version` work
- [x] The repository exists with the folder structure and README

### Stage 1 — NetBox & API
NetBox in Docker, API token v2, Python environment and the Ansible collection.
- [x] NetBox UI is up at `http://192.168.1.80:8000`
- [x] A Python check script prints the NetBox version using the token from `.env`
- [x] An Ansible check playbook connects to NetBox

### Stage 2 — Hierarchy & racks
Region, Site (`Tel Aviv`), Location (`DC01`, `Server-Room-01`, PODs, rows) and 16 racks, from YAML via Python.
- [x] The NetBox tree matches the hierarchy diagram in [section 2](#2-location-hierarchy)
- [x] A second run reports `0 created, 0 updated`

### Stage 3 — Devices
Manufacturers, device types from the NetBox Device Type Library, roles, ToRs, Cores and servers at exact U positions.
- [x] All 16 rack elevations are populated, front and rear

Known gaps, left open on purpose (don't block later stages):
- MAC addresses and management IPs for Blades, Blade Chassis and KVM Console/Switch are not assigned yet — deferred by Ariel's choice, to be handled separately.
- Two DeviceTypes (`UCSB-5108-AC2`, `UCSB-B200-M5`) are still missing a final weight value.
- One orphaned duplicate DeviceType ("STAR400 2U High Density ODF", 0 Devices) needs a manual delete in the NetBox UI — the live model is the correctly-named "STAR 2U High Density ODF".
- A handful of DeviceTypes are still missing or have mismatched catalog images (APC AP5719, Cisco UCS C240-M4S front, Cisco WS-C2960XR rear, Cisco UCSB-B200-M5 rear).
- VLANs and network segmentation are out of scope for this lab entirely (Ariel's call — see [section 4](#4-power-chain)).

### Stage 4 — Power & cabling
The full power chain: `Power-A/B` building switchboard (Power Panel) → `Power-To-UPS-A`/`Power-To-UPS-B` Power Feed → `UPS-A/B` → `Busway-A/B` → each rack's `<rack>-L`/`<rack>-R` tap-off PowerOutlet on the feeding Busway → `<rack>-left/right-PDU` → every powered device (Access Switch, Core Switch, Rack Server, Blade Chassis, KVM Switch, KVM Console — real cables to each device's actual power port(s)), every hop a real Cable. Both sides are Active-Active (no primary/redundant split — see [section 4](#4-power-chain)).
- [x] Power trace from a device's power port reaches its rack's `-left-PDU`/`-right-PDU`, and from there (via a real Cable) to its feeding Busway's `<rack>-L`/`<rack>-R` tap-off outlet
- [x] A second run of every Stage 4 script (`create_power_infrastructure.py`, `create_power_cables.py`, `sync_device_components.py`, `create_server_power_cables.py`) reports 0 created/updated

Network uplinks from every Access Switch to both Cores, and VLAN segmentation, are **out of scope** for this lab (Ariel's call — no VLAN is used; see [section 4](#4-power-chain)). Primary IPs for switches were already set in Stage 3.

### Stage 5 — Ansible inventory & reports
`DC1`'s Devices are a model: none of their `10.10.x.x` management IPs exist on the real network, so Stage 5 does **not** connect to anything. It's NetBox as a dynamic Ansible inventory, plus three audit reports built entirely from NetBox's own REST API - gathering facts over SSH from a live device is Stage 6, against `Switch_Test` once Diode has found it.

- **`inventory/netbox.yml`** (`netbox.netbox.nb_inventory`): `api_endpoint`/`token` come from the `NETBOX_API`/`NETBOX_TOKEN` environment variables (`source scripts/load_env.sh` first, which reads them from `.env` and strips a leading `Bearer `); `validate_certs` comes from `NETBOX_SSL_VERIFY`. `oob_ip_as_primary_ip: true` is required - every Device's management address here is its `oob_ip` (set by `scripts/assign_management_ips.py`), not `primary_ip4/6`, so without it `ansible_host` would stay empty. Only `status: active` Devices are included; grouped by site, location, rack, device role, manufacturer and tag. `ansible.cfg` at the repo root points plain `ansible-inventory`/`ansible-playbook` at it.
- **Three report playbooks** (`playbooks/report_*.yml`, all `connection: local`, `gather_facts: false`, pulling only from the NetBox REST API): each writes a dated CSV to the git-ignored `reports/` directory and fails (non-zero exit) if it finds a problem, so a clean run is visually obvious. Every row identifies its Device or Rack with one column per level of [section 2](#2-location-hierarchy)'s hierarchy - `Site`, `DC`, `Server Room`, `POD`, `Row`, `Rack` (walked from NetBox's own Location ancestry, not just the rack name) - blank from whichever column a Device doesn't reach (e.g. the unracked UPS/Busway stop at `Server Room`). One real, undated example of each is committed under `docs/examples/`.
  - **`report_power_redundancy.yml`** - every active Device with power ports, checked against the rack's left/right PDU split (read straight off each power port's cable, via NetBox's `link_peers`, not guessed from naming). A single power port is a WARNING ("no redundancy"); multiple ports split unevenly between the two PDUs is flagged too. The Power role itself (UPS/Busway/Rack PDU) is out of scope - each side's PDU is deliberately single-fed from its own side's Power Feed, not split across two PDUs. Lists problems only.
  - **`report_rack_weight.yml`** - each rack's equipment weight (sum of `DeviceType.weight` - not NetBox's own `rack.weight`, which adds the rack's ~156-161kg self-weight) against that rack's own `max_weight` (1020kg for the 12 AR3350 racks, 1701kg for the 4 AR3150s - resolved per-rack from NetBox, not assumed equal). Flags a rack at/over 80% of max_weight, or holding any Device whose DeviceType has no weight at all. Lists problems only.
  - **`report_data_quality.yml`** - one row per active Device: OK/MISSING for every NetBox field its DeviceRole requires, N/A for one it doesn't. Required fields are rules in `data/report_rules.yml`, keyed by DeviceRole slug: every role needs `serial`; roles with a real management interface (switches, servers, KVM gear, the Power role) also need `oob_ip`; Patch Panels and ODFs (passive, no NIC) only need `serial`. Includes every active Device, not just failing ones, so it shows the full picture at a glance - but still fails if any required field anywhere is missing. (In this lab's current data, that's genuinely the case: `scripts/assign_management_ips.py` only ever set `oob_ip` for Access/Core Switches and Rack Servers, so KVM gear, blades and the Power role's UPS/Busway/PDUs show real `oob_ip` gaps - this report surfaces that, rather than papering over it.)

How to run (from the repo root, with the venv active):
```bash
source scripts/load_env.sh              # exports NETBOX_API/NETBOX_TOKEN/NETBOX_SSL_VERIFY from .env
ansible-inventory --graph               # shows the NetBox groups and ansible_host values
ansible-playbook playbooks/report_power_redundancy.yml
ansible-playbook playbooks/report_rack_weight.yml
ansible-playbook playbooks/report_data_quality.yml
```
- [x] `ansible-inventory --graph` shows the groups from NetBox
- [x] All 3 report playbooks run against the real NetBox, with correct pass/fail behavior

### Stage 6 — Discovery with NetBox Diode
Diode server + Orb agent (Network Discovery on `192.168.1.80-99`, Device Discovery with the `ios` driver on `Switch_Test` at `192.168.1.99`), reconciled into `DC1`. This is where Ansible's `nb_inventory` gathers real facts over SSH, from `Switch_Test` (once Diode has found and documented it) - the first and only Stage 5+ playbook that connects to a device.

- **`docker/diode.sh` + `docker/configuration/plugins.py`**: deploys the self-hosted Diode Server stack (`/opt/diode`, port `8080`) and injects `NETBOX_TO_DIODE_CLIENT_SECRET` into `docker/netbox-docker/env/netbox.env` (git-ignored) so `plugins.py` reads it via `os.environ.get` with zero secrets in Git.
- **`discovery/agent.yaml` + `discovery/ssh_config` + `discovery/run_orb.sh`**: runs `netboxlabs/orb-agent` (`--net=host`) with two policies:
  - `network_discovery` (`dc1_lab_range`) scans `192.168.1.80-99` (NMAP octet-range syntax) so home devices outside `.80`–`.99` are never touched.
  - `device_discovery` (`dc1_switch_test`, `driver: ios`, `create_unknown_vlans: false`) connects to `192.168.1.99` over SSH (using `discovery/ssh_config` for Cisco IOSvL2 legacy SHA-1 KEX / `ssh-rsa` compatibility) and ingests `Switch_Test` with its real hostname, serial number, device type, interfaces and management IP (`Vlan197`, recorded as `primary_ip4`).
- **`discovery/check_discovery_gaps.py`**: audits every IP recorded in NetBox inside `192.168.1.80-99`, distinguishing known lab infrastructure hosts (`.80` `dc-lab-srv`, `.81` `EVE-NG`) from DCIM Devices (`Switch_Test` at `.99`), failing if any live IP in the range is undocumented, and optionally mirroring `primary_ip4` onto `oob_ip` (`--reconcile-oob`) to match `DC1`'s management-IP convention.
- **`playbooks/gather_switch_facts.yml`**: resolves `Switch_Test`'s management IP dynamically from NetBox via `nb_inventory`, connects over SSH, and asserts that the live IOS `show version` hostname and serial match NetBox.

- [x] Diode's Network Discovery detects `Switch_Test` (`192.168.1.99`) is alive and not in NetBox
- [x] Device Discovery with the `ios` driver logs into `Switch_Test` over SSH and pulls real facts (hostname, serial) into NetBox automatically
- [x] A re-scan after reconciling reports 0 gaps in `.80`–`.99`

### Stage 7 — Documentation, Visual Topologies & Demo
Screenshots, SVG architecture & 2N power-chain diagrams in `docs/images/`, automated color-coded layouts in `Topology Views` (`scripts/configure_topology_views.py`), optional 3D data center visualization via `net3d` (`docker/net3d.sh` on `:9000`), a complete `README.md`, and the 3–4 minute demo cue sheet (`docs/demo-script.md`).
- [x] Someone new to the project understands it from the README within a minute
- [x] Architecture & 2N power diagrams, live NetBox screenshots, Topology Views layouts, `net3d` runner, and demo run-of-show committed

---

## 8. Demo video (3–4 minutes)

1. The `DC1` structure in NetBox: site, rooms, PODs and racks.
2. Running the Python script that builds `DC1` from scratch, then a second run showing 0 changes.
3. A rack elevation, and a power trace from a ToR all the way up to its building switchboard (`Power-A`/`Power-B`).
4. An Ansible playbook producing an audit report from NetBox.
5. Powering on `Switch_Test` in EVE-NG, Diode's Network Discovery flagging it as unknown, and Device Discovery pulling it into NetBox automatically with real facts.
6. The Topology View plugin showing the DC1 power chain (building switchboard → feed → UPS → busway → tap-off outlets → PDUs) as one continuous path, and the ToR/Core cabling.

---

## 9. Plugins

Two plugins from the course are added, both via the same custom `Dockerfile` build described in [section 5](#5-lab-environment):

| Plugin | Added? | Why |
| :--- | :--- | :--- |
| **Topology View** | Yes, in Stage 4 | Visualizes exactly what we model: the UPS→Busway→PDU→device power chain (every hop a real Cable) and ToR↔Core cabling. Needs the Stage 4 cabling/power data to show anything, so it's added once that data exists — useful for screenshots and the demo video from Stage 4 onward. |
| **NetBox Diode** | Yes, in Stage 6 | Replaces NetAlertX for discovery (see [section 1](#1-scope) and Stage 6 above) — native to NetBox, no second scanning tool to run. |
| **BGP Plugin** | No | `DC1`'s network is plain L2 (ToR dual-homed to both Cores, no routing protocol). The BGP plugin models ASNs and BGP sessions, which don't exist in this design — adding it would model nothing real. |
