# DC1 Lab Design

This document is the design reference for `DC-Netbox-Lab`: what `DC1` looks like, how it maps to NetBox, how the lab network is addressed, which tool does what, and the stages used to build it.

---

## 1. Scope

One small but realistic data center, `DC1`:

- 1 site, 1 building, 1 floor
- 1 server room (white space) and 1 electrical room (gray space)
- 2 PODs, each with 2 rows (A and B) of 2 racks: **8 racks total**
- A full **A/B power chain** from the UPS down to the rack PDU
- A **Core switch pair**, with every ToR dual-homed to both Cores

NetBox is the Source of Truth. Python and Ansible write to it, and NetAlertX finds live devices that were never documented.

---

## 2. Location hierarchy

The hierarchy follows the Schneider Electric EcoStruxure IT Advisor model (Location → Floor → Room → Row → Rack → Equipment), built in NetBox from a Region, a Site and nested Locations.

```mermaid
graph TD
    R[Region: Israel] --> S[Site: DC1]
    S --> B[Location: BLD-A]
    B --> F[Location: FL-01]
    F --> SR[Location: Server-Room-01]
    F --> ER[Location: Electrical-Room-01]
    SR --> P1[Location: POD-1]
    SR --> P2[Location: POD-2]
    P1 --> P1A[POD-1-ROW-A]
    P1 --> P1B[POD-1-ROW-B]
    P2 --> P2A[POD-2-ROW-A]
    P2 --> P2B[POD-2-ROW-B]
    P1A --> R1[DC1-P1-A01]
    P1A --> R2[DC1-P1-A02]
    P1B --> R3[DC1-P1-B01]
    P1B --> R4[DC1-P1-B02]
    P2A --> R5[DC1-P2-A01]
    P2A --> R6[DC1-P2-A02]
    P2B --> R7[DC1-P2-B01]
    P2B --> R8[DC1-P2-B02]
```

### IT Advisor to NetBox mapping

| IT Advisor | NetBox | In DC1 |
| :--- | :--- | :--- |
| Location (geographic hierarchy) | Region → Site | `Israel` → `DC1` |
| Location (building) | Location | `BLD-A` |
| Floor plan | Location (child of building) | `FL-01` |
| Server Room (white space) | Location | `Server-Room-01` |
| Electrical Room (gray space) | Location | `Electrical-Room-01` |
| Row in the floor layout | Location (POD, then Row) | `POD-1` → `POD-1-ROW-A` |
| Rack, front and rear layout | Rack + Rack Elevation (front/rear) | `DC1-P1-A01` |
| Equipment | Device | `DC1-P1-A01-TOR` |
| Power path (UPS → PDU → Rack PDU) | Device → Power Panel → Power Feed → Device | See [Power](#4-power-chain) |

Two things do not map one-to-one:

1. In IT Advisor a Row is part of the floor layout. In NetBox it is a Location.
2. NetBox has no power connection above a Power Panel, so a custom field `fed_from` links each panel to its busway (see below).

---

## 3. Racks and devices

### Per rack

| Component | Qty per rack | Position | Notes |
| :--- | :--- | :--- | :--- |
| ToR switch | 1 | U42, front | Two uplinks, one to each Core |
| Servers (placeholder) | 2–3 | U10–U20 | Give the rack elevation a realistic look |
| Rack PDU | 2 (A and B) | 0U, rear | One per power side |
| Core switch | 1 | U40, front | Only in `DC1-P1-A01` and `DC1-P2-A01` |

The Core pair is split across the two PODs, so losing one POD does not take down both Cores. There is no spine layer: each ToR has two cables, one to each Core. This shows network redundancy without building a full fabric.

```mermaid
graph TD
    C1[DC1-CORE-01<br/>in DC1-P1-A01]
    C2[DC1-CORE-02<br/>in DC1-P2-A01]
    T1[DC1-P1-A01-TOR] --- C1
    T1 --- C2
    T2[DC1-P1-A02-TOR] --- C1
    T2 --- C2
    TN[... all 8 ToRs] --- C1
    TN --- C2
```

### Naming

| Object | Pattern | Example |
| :--- | :--- | :--- |
| Rack | `DC1-P<pod>-<row><nn>` | `DC1-P1-A01` |
| Row (Location) | `POD-<pod>-ROW-<row>` | `POD-1-ROW-A` |
| ToR | `<rack>-TOR` | `DC1-P1-A01-TOR` |
| Core | `DC1-CORE-0<n>` | `DC1-CORE-01` |
| Rack PDU | `<rack>-PDU-<A/B>` | `DC1-P1-A01-PDU-A` |
| UPS | `DC1-UPS-<A/B>` | `DC1-UPS-A` |
| Busway | `DC1-BW-P<pod>-<A/B>` | `DC1-BW-P1-A` |
| Power Panel | `DC1-PP-P<pod>-<A/B>` | `DC1-PP-P1-A` |
| Power Feed | `<rack>-FEED-<A/B>` | `DC1-P1-A01-FEED-A` |

---

## 4. Power chain

Two fully separate sides, A and B, from the UPS to the device power supply. Every step is an object in NetBox, so a device can be traced all the way up.

```mermaid
graph LR
    UPSA[DC1-UPS-A] --> BWA[DC1-BW-P1-A]
    BWA -. fed_from .-> PPA[DC1-PP-P1-A]
    PPA --> FA[DC1-P1-A01-FEED-A<br/>primary]
    FA --> PDUA[DC1-P1-A01-PDU-A]
    PDUA --> PSU1[DC1-P1-A01-TOR PSU1]

    UPSB[DC1-UPS-B] --> BWB[DC1-BW-P1-B]
    BWB -. fed_from .-> PPB[DC1-PP-P1-B]
    PPB --> FB[DC1-P1-A01-FEED-B<br/>redundant]
    FB --> PDUB[DC1-P1-A01-PDU-B]
    PDUB --> PSU2[DC1-P1-A01-TOR PSU2]
```

### Modeling decisions

- **The Power Panel is the top of the NetBox power tree.** NetBox does not allow a cable into a Power Panel from above.
- **UPS and Busway are Devices.** That gives them a device type, power ports and power outlets, and the UPS → Busway link is a real power cable. NetBox has no busway object, so the busway is a Device with the role `busway`.
- **Busway → Power Panel uses a custom field `fed_from`** on the Power Panel, pointing to the busway Device. It is the only link in the chain that is not a cable (dashed line above).
- **One Power Feed per side per rack.** Feed A is `primary`, Feed B is `redundant`. Values: 230V, single-phase, 16A, 80% max utilization.

### Quantities

| Component | Qty | Split |
| :--- | :--- | :--- |
| UPS | 2 | One per side, in `Electrical-Room-01` |
| Busway | 4 | Side A and B per POD |
| Power Panel | 4 | Side A and B per POD |
| Power Feed | 16 | Two per rack |
| Rack PDU | 16 | Two per rack |

---

## 5. Lab environment

The full lab runs on one desktop in VMware Workstation, bridged (VMnet0) onto the home LAN `192.168.1.0/24`. There is no live demo: the deliverable is this repository and a recorded demo video.

### Lab address range

All lab components use fixed addresses in **`192.168.1.80`–`192.168.1.99`**. The range is reserved on the home router (outside the DHCP pool), so no home device can take a lab address.

NetAlertX scans the whole `/24` because ARP discovery needs it, but the diff script only reports `192.168.1.80`–`.99`. Home phones and PCs never reach the onboarding templates, the repository or the video.

### Hosts and addresses

| Component | Platform | Resources | Network | IP |
| :--- | :--- | :--- | :--- | :--- |
| Home router | Physical | – | Gateway | `192.168.1.1` |
| `dc-lab-srv` | Ubuntu Server 26.04 LTS VM | 4 vCPU, 8 GB, 60 GB | Bridged VMnet0 | `192.168.1.80` |
| EVE-NG | VM | 8 vCPU, 16 GB | Bridged VMnet0, `pnet0` = Cloud0 | `192.168.1.81` |
| `DC1-CORE-01` / `02` | Cisco IOSvL2 in EVE-NG | ~1 GB each | Vlan197 → Cloud0 | `.91` / `.92` |
| `DC1-P1-A01-TOR` / `DC1-P1-A02-TOR` | Cisco IOSvL2 | ~1 GB each | Vlan197 | `.93` / `.94` |
| `Switch_Test` | Cisco IOSvL2 | ~1 GB | Vlan197 | `.99` |

Only these 5 switches actually run in EVE-NG. The rest of `DC1` exists only in NetBox, as in a real data center where most documented gear is rarely touched. `Switch_Test` is intentionally **not** in NetBox: it is the undocumented device that NetAlertX must find.

### Containers on dc-lab-srv

- **NetBox 4.x** from the official `netbox-docker` project, on port `8000`, with a pinned version so the lab rebuilds identically later.
- **NetAlertX** with `network_mode: host`, on port `20211`, scanning `192.168.1.0/24` through the bridged interface. Docker bridge networking blocks ARP scans, so host networking is required.

### API access

NetBox API token **v2** (prefix `nbt_`, sent as `Authorization: Bearer <token>`), stored only in `.env`.

---

## 6. Python vs. Ansible

Python builds `DC1` from scratch and compares data sources. Ansible uses NetBox as the Source of Truth for day-2 operations and reporting. Each tool appears where it is used in real operations.

| Task | Tool | Why |
| :--- | :--- | :--- |
| Load all of `DC1` from YAML (site, racks, devices, power, cables) | Python (`pynetbox`) | Many objects with dependencies; easy to show idempotency with a created / updated / unchanged summary |
| Diff NetAlertX against NetBox and generate an onboarding template | Python | Comparison logic across two APIs |
| VLANs, prefixes, management IPs | Ansible (`netbox.netbox`) | Small, readable day-to-day changes |
| Onboard a single device from a template | Ansible | How a DC engineer adds a device on day 2 |
| Dynamic inventory and audit report | Ansible (`nb_inventory`) | Pulls switches by site, role and model with no static hosts file |

Both read the same data files in `data/` (`sites.yml`, `racks.yml`, `power.yml`, `devices.yml`, `cables.yml`) and the same token from `.env`. Change a value in YAML (for example, add a rack), run one command, and see the result in NetBox.

---

## 7. Stages and gates

Each stage closes only when its gate check passes on the lab server.

### Stage 0 — Environment & repo
Reserve `192.168.1.80`–`.99` on the router, install `dc-lab-srv` (bridged, `.80`) with Docker and git, give EVE-NG the fixed address `.81`, and create this repository.
- [ ] `ping 192.168.1.1` and `ping 192.168.1.99` work from `dc-lab-srv`
- [ ] `docker compose version` and `git --version` work
- [ ] The repository exists with the folder structure and README

### Stage 1 — NetBox & API
NetBox in Docker, API token v2, Python environment and the Ansible collection.
- [ ] NetBox UI is up at `http://192.168.1.80:8000`
- [ ] A Python check script prints the NetBox version using the token from `.env`
- [ ] An Ansible check playbook connects to NetBox

### Stage 2 — Hierarchy & racks
Region, Site, Locations (building, floor, rooms, PODs, rows) and 8 racks, from YAML via Python.
- [ ] The NetBox tree matches the IT Advisor mapping table
- [ ] A second run reports `0 created, 0 updated`

### Stage 3 — Devices
Manufacturers, device types from the NetBox Device Type Library, roles, ToRs, Cores and servers at exact U positions.
- [ ] All 8 rack elevations are populated, front and rear

### Stage 4 — Power, cabling & IPAM
The full power chain, uplinks from every ToR to both Cores, VLAN 197, prefix `192.168.1.0/24` with IP range `192.168.1.80`–`.99` for the lab, and primary IPs for the switches. The `fed_from` custom field is added here.
- [ ] Power trace from a ToR's PSU1 reaches `DC1-PP-P1-A`, and from PSU2 reaches `DC1-PP-P1-B`
- [ ] Every ToR has two uplink cables, one to each Core
- [ ] Every switch running in EVE-NG has a primary IP in NetBox

### Stage 5 — Ansible inventory & reports
`nb_inventory` grouped by site, role and location, a playbook that gathers facts from the live switches, and an audit report.
- [ ] `ansible-inventory --graph` shows the groups from NetBox
- [ ] The report lists name, rack, U position, serial number and IP for each switch

### Stage 6 — Discovery with NetAlertX
NetAlertX on host networking, the diff script and template, then an Ansible playbook that onboards the device from the template.
- [ ] NetAlertX detects `Switch_Test` (`192.168.1.99`)
- [ ] The script flags it as missing from NetBox, generates a template, and ignores everything outside `.80`–`.99`
- [ ] After filling the template and running the playbook, a re-scan reports 0 gaps

### Stage 7 — Documentation & demo video
Screenshots, the power diagram in `docs/`, a complete README, and a demo video.
- [ ] Someone new to the project understands it from the README within a minute
- [ ] The video is linked from the README and covers all 5 demo points below

---

## 8. Demo video (3–4 minutes)

1. The `DC1` structure in NetBox: site, rooms, PODs and racks.
2. Running the Python script that builds `DC1` from scratch, then a second run showing 0 changes.
3. A rack elevation, and a power trace from a ToR up to its Power Panel.
4. An Ansible playbook producing an audit report from NetBox.
5. Powering on `Switch_Test` in EVE-NG, NetAlertX discovering it, and the generated onboarding template.
