#!/bin/sh
# POSIX: the fake Blender. FAKE_BLENDER_PYTHON is the python to run.
exec "${FAKE_BLENDER_PYTHON:-python3}" "$(dirname "$0")/fake_blender.py" "$@"
