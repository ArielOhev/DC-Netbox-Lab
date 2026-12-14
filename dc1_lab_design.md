# DC1 Lab Design

Engineering reference for `DC-Netbox-Lab`: facility hierarchy, rack and device model, end-to-end 2N power chain, tooling roles, and verification stages for `DC01` under `Tel Aviv`.

---

## 1. Scope

`DC-Netbox-Lab` models `DC01` in `Tel Aviv` with NetBox v4.7 as the Source of Truth:

- **Site & Location tree:** `Site: Tel Aviv` $\rightarrow$ `Location: DC01` $\rightarrow$ `Server-Room-01` $\rightarrow$ `POD-1` & `POD-2` $\rightarrow$ `ROW-A` & `ROW-B` across **16 racks** (`A01`–`A08`, `B01`–`B08`).
- **Facility layout:** A single server room (`Server-Room-01`) housing the racks, UPS units, busways, and distribution gear.
- **2N power architecture:** Dual independent paths (`A` and `B`) from building switchboards and feeds through UPS units and busways down to rack PDUs and dual-PSU devices.
- **Automation & discovery:** Python (`pynetbox`) for bulk provisioning and power utilization auditing, Ansible (`netbox.netbox`) for dynamic inventory, compliance reports, and SSH fact checks, and **NetBox Diode** + **Orb** for live discovery against `EVE-NG`.

---

## 2. Location Hierarchy

Racks use site-wide sequential names (`A01`–`A08`, `B01`–`B08`), while rows (`ROW-A`, `ROW-B`) sit under their respective POD (`POD-1`, `POD-2`) inside `Server-Room-01` and `DC01` under `Tel Aviv`.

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
    P1A --> R1[Rack: A01..A04]
    P1B --> R2[Rack: B01..B04]
    P2A --> R3[Rack: A05..A08]
    P2B --> R4[Rack: B05..B08]
```

---

## 3. Racks, Devices & Naming

- **16 racks total:** `POD-1` holds `A01`–`A04` and `B01`–`B04`; `POD-2` holds `A05`–`A08` and `B05`–`B08`.
- **Equipment layout:** Top-of-rack and core switches (`A01`, `A05`), rack servers, blade chassis/blades, patch/ODF/KVM hardware, and dual vertical rack PDUs (`left` and `right`) per rack.

| Object | Naming Pattern | Example |
| :--- | :--- | :--- |
| Site | City name | `Tel Aviv` |
| Facility / Room / POD / Row | Nested `Location` objects | `DC01` $\rightarrow$ `Server-Room-01` $\rightarrow$ `POD-1` $\rightarrow$ `ROW-A` |
| Rack | `<A/B><01-08>` | `A01`, `B05` |
| Rack PDU | `<rack>-<left/right>-PDU` | `A01-left-PDU`, `A01-right-PDU` |
| Power Panel | `Power-<A/B>` | `Power-A`, `Power-B` |
| Power Feed | `Power-To-UPS-<A/B>` | `Power-To-UPS-A`, `Power-To-UPS-B` |
| UPS | `UPS-<A/B>` | `UPS-A`, `UPS-B` |
| Busway | `Busway-<A/B>` | `Busway-A`, `Busway-B` |
| Busway Tap-Off (`PowerOutlet`) | `<rack>-<L/R>` | `A01-L`, `A01-R` |

---

## 4. End-to-End 2N Power Chain & Audit Model

Side A (`Power-A` $\rightarrow$ `Power-To-UPS-A` $\rightarrow$ `UPS-A` $\rightarrow$ `Busway-A` $\rightarrow$ `<rack>-L` $\rightarrow$ `<rack>-left-PDU`) feeds the left side of each rack, and Side B (`Power-B` $\rightarrow$ `Power-To-UPS-B` $\rightarrow$ `UPS-B` $\rightarrow$ `Busway-B` $\rightarrow$ `<rack>-R` $\rightarrow$ `<rack>-right-PDU`) feeds the right side.

```mermaid
graph LR
    PA[Power-A] --> PFA[Power-To-UPS-A] --> UPSA[UPS-A] --> BWA[Busway-A] --> TLA["<rack>-L"] --> PDUL["<rack>-left-PDU"] --> PSUL[Device PSUs L]
    PB[Power-B] --> PFB[Power-To-UPS-B] --> UPSB[UPS-B] --> BWB[Busway-B] --> TRR["<rack>-R"] --> PDUR["<rack>-right-PDU"] --> PSUR[Device PSUs R]
```

### Key Modeling & Audit Rules

- **Physical cable chain:** Every hop from panel/feed to UPS, busway, tap-off outlet, PDU, and device power port is modeled as a real NetBox cable connection.
- **Per-PSU draw & exclusions:** Active device power draw (`allocated_draw` with `maximum_draw` fallback) is summed per PDU in `kW` (`0.00`), while blades (`blade` / `parent_device`) and passive/console roles (`patch-panel`, `odf`, `kvm-console`) are excluded from load totals and active devices missing draw are reported as informational notes.
- **2N capacity & threshold:** Single-PDU reference capacity is `22.00 kW` with an `80%` overload threshold of `17.60 kW`. `NO REDUNDANCY` is flagged when fewer than two PDUs are present, and `OVERLOAD (>80%)` triggers a non-zero exit code (`--strict` also fails on `NO REDUNDANCY`).
- **Dynamic hierarchy & power path tracing:** `scripts/rack_utilization_alert.py` climbs each rack's `Location` chain (`row`, `pod`, `room` with `N/A` fallback) and `Site`, traces power paths up to the connected UPS (showing partial chains or `—` when unconnected), and writes the 13-column report to `--csv`.

---

## 5. Lab Environment, Tooling & Stages

- **Address block:** `192.168.1.80`–`192.168.1.99` on `192.168.1.0/24` (`dc-lab-srv` at `.80` running NetBox `:8000`, Diode `:8080`, and `net3d` `:9000`; `EVE-NG` at `.81`; lab switches including `Switch_Test` at `.99`).
- **Python vs. Ansible:** Python (`pynetbox`) provisions and audits `DC1` idempotently; Ansible (`nb_inventory`) provides dynamic inventory, CSV compliance playbooks (`report_power_redundancy.yml`, `report_rack_weight.yml`, `report_data_quality.yml`), and SSH fact verification (`gather_switch_facts.yml`).
- **Stages 0–7:** Environment & NetBox setup $\rightarrow$ hierarchy & racks $\rightarrow$ devices & elevations $\rightarrow$ 2N power & cabling $\rightarrow$ Ansible inventory & reports $\rightarrow$ Diode + Orb discovery & reconciliation $\rightarrow$ documentation, Topology Views, `net3d`, and demo guide.