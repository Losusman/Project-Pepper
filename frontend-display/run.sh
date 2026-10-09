#!/usr/bin/env bash
# Pepper — start the app (read-only unless you pass --writes).
cd "$(dirname "$0")/.."
echo "Starting Pepper on http://127.0.0.1:8790 ..."
exec py backend/pepper/main.py api "$@"
