# DC-Netbox-Lab

**Automated Data Center Infrastructure Management (DCIM) & Network Source-of-Truth Lab**

`DC-Netbox-Lab` models a 16-rack data center (`DC01` under `Tel Aviv`) in **NetBox v4.7** as a single source of truth using **Python (`pynetbox`)** and **Ansible (`netbox.netbox`)**. The lab demonstrates idempotent infrastructure provisioning, an end-to-end 2N power chain (`Power-A/B` $\rightarrow$ `Power-To-UPS-A/B` $\rightarrow$ `UPS-A/B` $\rightarrow$ `Busway-A/B` $\rightarrow$ `<rack>-L/R` $\rightarrow$ `<rack>-left/right-PDU` $\rightarrow$ device power ports), automated compliance reporting, and live network/SSH discovery via **NetBox Diode** and **Orb** against **EVE-NG**.

> Full architecture & modeling specification: [`docs/design.md`](docs/design.md) · Demo run-of-show: [`docs/demo-script.md`](docs/demo-script.md)

---

## Architecture & 2N Power Chain

![DC-Netbox-Lab Architecture](docs/images/lab-architecture.svg)

![DC1 2N Power Chain](docs/images/dc1-power-chain.svg)

---

## Visual Walkthrough

### Location Hierarchy (`Tel Aviv` $\rightarrow$ `DC01` $\rightarrow$ `Server-Room-01` $\rightarrow$ `POD-1/2` $\rightarrow$ `ROW-A/B`)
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

- **Source of Truth in NetBox v4.7:** Models `Site: Tel Aviv` and nested locations (`DC01` $\rightarrow$ `Server-Room-01` $\rightarrow$ `POD-1/2` $\rightarrow$ `ROW-A/B`) across 16 racks (`A01`–`A08`, `B01`–`B08`) and active rack equipment.
- **Idempotent Provisioning (`pynetbox`):** Populates hierarchy, racks, device types, roles, tags, management IPs, and power cabling with repeatable `0 created, 0 updated` runs.
- **2N Power Chain & Utilization Audits:** Tracks every cable hop from `Power-A/B` and `Power-To-UPS-A/B` through `UPS-A/B` and `Busway-A/B` to rack PDUs and device PSUs, paired with Python (`scripts/rack_utilization_alert.py`) and Ansible (`playbooks/report_*.yml`) audits.
- **Automated Discovery (`NetBox Diode` + `Orb`):** Detects live hosts in `192.168.1.80-99` (`EVE-NG` / `Switch_Test`), ingests SSH device facts (`ios` driver), and reconciles gaps into NetBox.

---

## Quick Start

```bash
source scripts/load_env.sh
ansible-inventory --graph
python3 scripts/rack_utilization_alert.py --csv reports/power_audit.csv
ansible-playbook playbooks/report_power_redundancy.yml
ansible-playbook playbooks/report_rack_weight.yml
ansible-playbook playbooks/report_data_quality.yml
```

For full provisioning, Diode/Orb setup, and 3D viewer commands, see [`docs/design.md`](docs/design.md).