#!/bin/sh
# Lance la plateforme GeoDetect sur http://127.0.0.1:8000
cd "$(dirname "$0")"
exec python3 backend/server.py --port "${1:-8000}"
