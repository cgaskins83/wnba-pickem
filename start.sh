#!/usr/bin/env bash
# Startup script for the unified WNBA Pick'em API service on Render.
# Render sets $PORT automatically.

set -e

# Ensure persistent data directories exist on the Render disk (/data)
mkdir -p /data/artifacts /data/backups

export DB_PATH="${DB_PATH:-/data/wnba_pickem.db}"
export ARTIFACTS_DIR="${ARTIFACTS_DIR:-/data/artifacts}"
export BACKUP_DIR="${BACKUP_DIR:-/data/backups}"

# Render sets rootDir=api, so CWD is already the api/ directory
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
