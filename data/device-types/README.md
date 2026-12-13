# Device type definitions

A small, hand-picked subset of [netbox-community/devicetype-library](https://github.com/netbox-community/devicetype-library)
(CC0, public domain), vendored here instead of depended on, so the repo stays
self-contained and demo-sized. Only the models actually used in this lab are
included, not the full upstream library (which is 70MB+ of YAML alone across
every manufacturer).

Layout mirrors the upstream repo so any file here can be dropped back into a
full checkout of it unchanged:
- `device-types/<Manufacturer>/<Model>.yaml` — device type definitions (PDUs,
  switches, servers, blade chassis, blade servers)
- `module-types/<Manufacturer>/<Model>.yaml` — module type definitions
  (swappable parts that live in a device's module bays: PSUs, IO modules,
  fan units, line cards)
- `rack-types/<Manufacturer>/<Model>.yaml` — rack enclosure definitions
- `elevation-images/<Manufacturer>/<model>.front/rear.*` — matching elevation
  images for device types, where upstream has one (ModuleType has no image
  field in NetBox, so module-types never get one)

Models included: APC AR3150/AR3350 racks and AP8886 rack PDU; Cisco UCS
C220/C240 (all generations), UCS 5108 blade chassis with UCS B200 M5/M6 blade
servers (plus its UCSB-PSU and UCS-IOM module types), Catalyst WS-C2960XR,
Catalyst C9500, Nexus 9000 (N9K); Dell PowerEdge R660/R660xs/R760/R760xd2/R760xs.

`scripts/import_device_types.py` (Stage 3) loads every DeviceType/ModuleType/
RackType here into NetBox, idempotently. All 16 racks in `DC1` use these
RackTypes, and every Device created by `scripts/create_devices.py` across
both rows uses one of these DeviceTypes — see the Stage 3 gate in
[docs/design.md](../../docs/design.md#7-stages-and-gates) for what's verified.
