# Our plugin list for DC-Netbox-Lab, built into the image by
# docker/Dockerfile-Plugins (see docker/netbox.sh build). Copied into
# docker/netbox-docker/configuration/ (overwriting the upstream placeholder)
# before every build/start, so this file - not that one - is the source of truth.
import os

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
        # Where the Diode server (its own Compose stack, see docker/diode.sh)
        # is reached from inside the netbox container. Defaults to dc-lab-srv's
        # fixed lab IP on port 8080; override via DIODE_TARGET_OVERRIDE in
        # docker/netbox-docker/env/netbox.env if needed.
        "diode_target_override": os.environ.get(
            "DIODE_TARGET_OVERRIDE", "grpc://192.168.1.80:8080/diode"
        ),
        "diode_username": "diode",
        # Read from NETBOX_TO_DIODE_CLIENT_SECRET in netbox.env (git-ignored),
        # populated by `./docker/diode.sh wire-netbox` from Diode's OAuth2
        # client-credentials.json so no secret is ever committed to Git.
        "netbox_to_diode_client_secret": os.environ.get(
            "NETBOX_TO_DIODE_CLIENT_SECRET", "CHANGE-ME-IN-STAGE-6"
        ),
    },
}
