# Our plugin list for DC-Netbox-Lab, built into the image by
# docker/Dockerfile-Plugins (see docker/netbox.sh build). Copied into
# docker/netbox-docker/configuration/ (overwriting the upstream placeholder)
# before every build, so this file - not that one - is the source of truth.

PLUGINS = [
    "netbox_topology_views",
    "netbox_diode_plugin",
]

PLUGINS_CONFIG = {
    "netbox_topology_views": {
        # Folder (under NetBox's static files) holding uploaded background
        # images for the topology map, e.g. a floor plan.
        "static_image_directory": "img/",
        # Let a user drag devices around on the map and keep their position.
        "allow_coordinates_saving": True,
    },
    "netbox_diode_plugin": {
        # Where the Diode server (its own container, set up in Stage 6) is
        # reached from inside the netbox container.
        "diode_target_override": "grpc://diode:8080/diode",
        "diode_username": "diode",
        # Replaced with the real secret when the Diode server is set up in
        # Stage 6 (docs/design.md). Diode will not authenticate until then;
        # that's fine, nothing uses it before Stage 6.
        "netbox_to_diode_client_secret": "CHANGE-ME-IN-STAGE-6",
    },
}
