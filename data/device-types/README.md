# Device type definitions

A small, hand-picked subset of [netbox-community/devicetype-library](https://github.com/netbox-community/devicetype-library)
(CC0, public domain), vendored here instead of depended on, so the repo stays
self-contained and demo-sized. Only the models actually used in this lab are
included, not the full upstream library (which is 70MB+ of YAML alone across
every manufacturer).

Layout mirrors the upstream repo so any file here can be dropped back into a
full checkout of it unchanged:
- `device-types/<Manufacturer>/<Model>.yaml` — device type definitions (PDUs,
  switches, servers)
- `rack-types/<Manufacturer>/<Model>.yaml` — rack enclosure definitions
- `elevation-images/<Manufacturer>/<model>.front/rear.*` — matching elevation
  images, where upstream has one

Models included: APC AR3150/AR3350 racks and AP8886 rack PDU; Cisco UCS
C220/C240 (all generations), Catalyst WS-C2960XR, Catalyst C9500, Nexus 9000
(N9K); Dell PowerEdge R660/R660xs/R760/R760xd2/R760xs.

These are reference data only as of Stage 2 — nothing here is imported into
NetBox yet. Stage 3 adds the script that creates DeviceTypes/RackTypes from
these files and assigns them to devices and racks.
