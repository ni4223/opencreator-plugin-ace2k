#!/bin/sh
# oc-plugin runs this. The work is in setup.py
exec "$OC_KLIPPER_DIR/../klippy-env/bin/python" "$OC_PLUGIN_DIR/scripts/setup.py" uninstall
