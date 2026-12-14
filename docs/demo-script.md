# Stage 7 — Demo Video Run-of-Show (3–4 Minutes)

This cue sheet walks through every demo milestone in [`docs/design.md` §8](design.md#8-demo-video-34-minutes) in one smooth take on `dc-lab-srv` (`192.168.1.80`).

## Pre-flight before hitting Record (30 seconds)

Open **one terminal** on `dc-lab-srv` (`cd ~/DC-Netbox-Lab && source .venv/bin/activate && source scripts/load_env.sh`) and **four browser tabs**:
1. **NetBox Locations**: `http://192.168.1.80:8000/dcim/locations/`
2. **Rack `A02` Elevation**: `http://192.168.1.80:8000/dcim/racks/` → `A02`
3. **2N Power Topology View**: open the URL printed by `python scripts/configure_topology_views.py`
4. **net3d 3D Data Center Viewer** *(optional finale)*: `http://192.168.1.80:9000`

*(If you want to show `Switch_Test` being discovered live from scratch, delete `Switch_Test` in NetBox UI right before recording.)*

---

## Recording Timeline (~3:45 total)

### 1. `0:00 – 0:35` · DC1 Hierarchy & 16 Racks in NetBox
- **Show Tab 1 (`Organization → Locations`):** point out the clean hierarchy under Site `Tel Aviv`:
  `DC01` → `Server-Room-01` → `POD-1` & `POD-2` → `ROW-A` & `ROW-B` (16 racks, 173 devices).

### 2. `0:35 – 1:10` · Idempotent Python (`pynetbox`) Provisioning
- **Switch to Terminal** and run two provisioning scripts back-to-back to prove idempotency (`0 created, 0 updated`):
  ```bash
  python scripts/create_hierarchy.py
  python scripts/create_power_cables.py
  ```
- Highlight that every script reconciles YAML/Excel state idempotently — safe to re-run at any time.

### 3. `1:10 – 1:50` · Rack Elevation & End-to-End 2N Power Chain
- **Show Tab 2 (`Rack A02`):** show the front & rear rack elevations with real catalog images (ODF, Catalyst ToR, Dell/Cisco rack servers, UCS Blade Chassis + blades, 0U vertical left/right PDUs).
- Click **`dc1-p1-a2-dell-srv01` → `Power Ports`** to show `PSU1` (`700W` → `A02-left-PDU`) and `PSU2` (`700W` → `A02-right-PDU`), and open **`Power → Power Feeds → Power-To-UPS-A`** to show the aggregated ~34.5 kVA load walking all the way up to `Power-A`.

### 4. `1:50 – 2:25` · Dynamic Ansible Inventory & Audit Reports
- **Switch to Terminal** and run:
  ```bash
  ansible-inventory --graph | head -n 35
  python scripts/rack_utilization_alert.py
  ansible-playbook playbooks/report_power_redundancy.yml || true
  ```
- Point out how `nb_inventory` builds groups straight from NetBox with zero static hosts file, how `rack_utilization_alert.py` audits per-rack 2N 80% PDU load (`17.6 kW`), and how `report_power_redundancy.yml` catches single-corded KVM consoles (`ap5719`) and writes a dated CSV to `reports/`.

### 5. `2:25 – 3:10` · Live Undocumented Device Discovery with NetBox Diode (`Switch_Test` `.99`)
- Show `Switch_Test` (`192.168.1.99`) running in EVE-NG (intentionally absent from the initial YAML/Excel build).
- **In Terminal**, run the one-shot Orb Agent scan (`network_discovery` on `192.168.1.80-99` + `device_discovery` with NAPALM `ios` over SSH), verify `0 gaps`, and pull live IOS facts via Ansible:
  ```bash
  ./discovery/run_orb.sh
  python discovery/check_discovery_gaps.py --reconcile-oob
  ansible-playbook playbooks/gather_switch_facts.yml
  ```
- Refresh **`Devices → Switch_Test`** in NetBox UI to show the real EVE-NG serial (`91DM0YWWKFC`), `Cisco IOSv` model, interfaces, `diode-discovered` tag, and `192.168.1.99`.

### 6. `3:10 – 3:45` · Visual Topology Views & 3D Data Center Tour (`net3d`)
- **Show Tab 3 (`Topology Views`):** show the color-coded 2N power topology — blue Side-A chain (`Power-A → Power-To-UPS-A → UPS-A → Busway-A → Left PDU`) and green Side-B chain (`Power-B → Power-To-UPS-B → UPS-B → Busway-B → Right PDU`) feeding Rack `A02` (and the full 32-PDU backbone view).
- **Show Tab 4 (`net3d` on `:9000`, optional finale):** scroll-zoom from `Tel Aviv` on the world map straight into the 3D `DC1` building with all 16 racks and zoom into Rack `A02` in 3D.
