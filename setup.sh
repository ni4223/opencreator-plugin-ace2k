#!/bin/sh
# setup.sh install | uninstall [--dry-run]: see README.md
exec /usr/data/opencreator/klipper/klippy-env/bin/python "$(dirname "$0")/installer.py" "$@"
