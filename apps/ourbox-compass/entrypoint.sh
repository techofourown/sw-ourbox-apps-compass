#!/bin/sh
set -eu
exec uvicorn app.main:app --host 0.0.0.0 --port "${COMPASS_APP_PORT:-8080}"
