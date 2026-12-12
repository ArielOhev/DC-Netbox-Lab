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

The hierarchy follows the Schneider Electric EcoStruxure IT Advisor model (Location → Room → Row → Rack → Equipment), built in NetBox from a Region, a Site and nested Locations. The Site is the city (`Tel Aviv`); the specific facility is a Location (`DC01`) underneath it, so a second data center in the same city would be a sibling Location, not a new Site.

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

### IT Advisor to NetBox mapping

| IT Advisor | NetBox | In DC01 |
| :--- | :--- | :--- |
| Location (geographic hierarchy) | Region → Site | `Israel` → `Tel Aviv` |
| Location (specific facility) | Location | `DC01` |
| Server Room (white space) | Location (child of `DC01`) | `Server-Room-01` |
| Row in the floor layout | Location (POD, then Row) | `POD-1` → `ROW-A` |
| Rack, front and rear layout | Rack + Rack Elevation (front/rear) | `A01` … `B08` (16 racks) |
| Equipment | Device, assigned to its Rack | ToR/Core/server in rack `A01`, named independently (see [Naming](#naming)) |
| Power path (UPS → busway → tap-off panel → rack PDU) | Device → Power Panel → Power Feed → Device | See [Power](#4-power-chain) |

Two things do not map one-to-one:

1. In IT Advisor a Row is part of the floor layout. In NetBox it is a Location.
2. NetBox has no power connection above a Power Panel, so a custom field `fed_from` links each panel to its busway (see below).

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

A Rack's number is sequential across the whole site, not reset per POD: row A gets `A01`–`A08` (POD1: `A01`–`A04`, POD2: `A05`–`A08`), row B gets `B01`–`B08` the same way. ToR, Core and server devices get their own independent hostname (not built from the rack name) and are simply assigned to their Rack in NetBox, the same way a real inventory works.

| Object | Pattern | Example |
| :--- | :--- | :--- |
| Row (Location) | `ROW-<A/B>`, a child Location of its POD | `ROW-A` |
| Rack | `A0<n>` / `B0<n>`, sequential site-wide | `A01`, `A05` |
| ToR / Core / server | Independent hostname, assigned to its Rack | `TOR-07`, `CORE-02` |
| Rack PDU | `<rack>-<left/right>-PDU` | `A01-left-PDU` |
| UPS | `UPS-<A/B>` | `UPS-A` |
| Busway | `BUSWAY-<A/B>` | `BUSWAY-A` |
| Power Panel (tap-off box) | `<rack>-TAP-OFF-<left/right>` | `A01-TAP-OFF-left` |
| Power Feed | `<rack>-FEED-<left/right>` | `A01-FEED-left` |

---

## 4. Power chain

Two fully separate sides, A and B, from the UPS to the device power supply, all inside `Server-Room-01` (there is no separate electrical room — the UPS and busway live in the server room, as in many small/edge facilities). Every step is an object in NetBox, so a device can be traced all the way up.

This follows how a real track busway (e.g. Starline) distributes power: the busway itself is a continuous device, and each rack gets its own **tap-off box** clipped onto it — a small box with its own breaker, feeding exactly one rack PDU. There is no shared panel serving several PDUs; each tap-off is modeled as its own NetBox Power Panel with exactly one Power Feed.

```mermaid
graph LR
    UPSA[UPS-A] --> BWA[BUSWAY-A]
    BWA -. fed_from .-> PPA[A01-TAP-OFF-left]
    PPA --> FA[A01-FEED-left<br/>32A, 400V 3-phase]
    FA --> PDUA[A01-left-PDU]
    PDUA --> PSU1[ToR in A01, PSU1]

    UPSB[UPS-B] --> BWB[BUSWAY-B]
    BWB -. fed_from .-> PPB[A01-TAP-OFF-right]
    PPB --> FB[A01-FEED-right<br/>32A, 400V 3-phase]
    FB --> PDUB[A01-right-PDU]
    PDUB --> PSU2[ToR in A01, PSU2]
```

The A side (`UPS-A`/`BUSWAY-A`) always feeds each rack's **left** tap-off/feed/PDU; the B side (`UPS-B`/`BUSWAY-B`) always feeds the **right** one. This holds for every one of the 16 racks, not just `A01` shown above.

### Modeling decisions

- **The Power Panel is the top of the NetBox power tree.** NetBox does not allow a cable into a Power Panel from above.
- **UPS and Busway are Devices.** That gives them a device type, power ports and power outlets, and the UPS → Busway link is a real power cable. NetBox has no busway object, so the busway is a Device with the role `busway`.
- **Busway → tap-off Panel uses a custom field `fed_from`** on the Power Panel, pointing to the busway Device. It is the only link in the chain that is not a cable (dashed line above).
- **One tap-off Panel per rack per side** (`A01-TAP-OFF-left`), each with exactly **one Power Feed** — this is the real-world behavior of a busway tap-off box, not a shared panel feeding several racks.
- **One Power Feed per side per rack.** The left feed is `primary`, the right is `redundant`. Values: **400V, 3-phase, 32A, 80% max utilization**. Rack PDUs are rated 32A 3-phase to match.

### Quantities

| Component | Qty | Split |
| :--- | :--- | :--- |
| UPS | 2 | One per side, in `Server-Room-01` |
| Busway | 2 | One per side, spans the whole server room |
| Power Panel (tap-off box) | 32 | One per rack per side (16 racks × 2) |
| Power Feed | 32 | One per tap-off box |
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
- [ ] `ping 192.168.1.1` and `ping 192.168.1.99` work from `dc-lab-srv`
- [ ] `docker compose version` and `git --version` work
- [ ] The repository exists with the folder structure and README

### Stage 1 — NetBox & API
NetBox in Docker, API token v2, Python environment and the Ansible collection.
- [ ] NetBox UI is up at `http://192.168.1.80:8000`
- [ ] A Python check script prints the NetBox version using the token from `.env`
- [ ] An Ansible check playbook connects to NetBox

### Stage 2 — Hierarchy & racks
Region, Site (`Tel Aviv`), Location (`DC01`, `Server-Room-01`, PODs, rows) and 16 racks, from YAML via Python.
- [ ] The NetBox tree matches the IT Advisor mapping table
- [ ] A second run reports `0 created, 0 updated`

### Stage 3 — Devices
Manufacturers, device types from the NetBox Device Type Library, roles, ToRs, Cores and servers at exact U positions.
- [ ] All 16 rack elevations are populated, front and rear

### Stage 4 — Power, cabling & IPAM
The full power chain, uplinks from every ToR to both Cores, VLAN 197, prefix `192.168.1.0/24` with IP range `192.168.1.80`–`.99` for the lab, and primary IPs for the switches. The `fed_from` custom field and the TIA-942 cabling-area tags (MDA/EDA) are added here.
- [ ] Power trace from a ToR's PSU1 reaches its rack's `-TAP-OFF-left` panel, and from PSU2 reaches its `-TAP-OFF-right` panel
- [ ] Every ToR has two uplink cables, one to each Core
- [ ] Every switch running in EVE-NG has a primary IP in NetBox

### Stage 5 — Ansible inventory & reports
`nb_inventory` grouped by site, role and location, a playbook that gathers facts from the live switches, and an audit report.
- [ ] `ansible-inventory --graph` shows the groups from NetBox
- [ ] The report lists name, rack, U position, serial number and IP for each switch

### Stage 6 — Discovery with NetBox Diode
Diode server + Orb agent (Network Discovery on `.80`–`.99`, Device Discovery with the `ios` driver on the known switches), reconciled into `DC1`.
- [ ] Diode's Network Discovery detects `Switch_Test` (`192.168.1.99`) is alive and not in NetBox
- [ ] Device Discovery with the `ios` driver logs into `Switch_Test` over SSH and pulls real facts (hostname, serial) into NetBox automatically
- [ ] A re-scan after reconciling reports 0 gaps in `.80`–`.99`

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
5. Powering on `Switch_Test` in EVE-NG, Diode's Network Discovery flagging it as unknown, and Device Discovery pulling it into NetBox automatically with real facts.
6. The Topology View plugin showing the DC1 power chain (UPS → busway → tap-off panels → PDUs) and the ToR/Core cabling.

---

## 9. Plugins

Two plugins from the course are added, both via the same custom `Dockerfile` build described in [section 5](#5-lab-environment):

| Plugin | Added? | Why |
| :--- | :--- | :--- |
| **Topology View** | Yes, in Stage 4 | Visualizes exactly what we model: power panels, power feeds, PDUs, and ToR↔Core cabling. Needs the Stage 4 cabling/power data to show anything, so it's added once that data exists — useful for screenshots and the demo video from Stage 4 onward. |
| **NetBox Diode** | Yes, in Stage 6 | Replaces NetAlertX for discovery (see [section 1](#1-scope) and Stage 6 above) — native to NetBox, no second scanning tool to run. |
| **BGP Plugin** | No | `DC1`'s network is plain L2 (ToR dual-homed to both Cores, no routing protocol). The BGP plugin models ASNs and BGP sessions, which don't exist in this design — adding it would model nothing real. |
