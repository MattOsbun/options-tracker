#!/usr/bin/env bash
set -euo pipefail
if [ $# -ne 1 ]; then echo "Usage: restore_db.sh backups/file.sql.gz"; exit 2; fi
gunzip -c "$1" | psql options_tracker
