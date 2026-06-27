#!/usr/bin/env bash
set -euo pipefail
stamp=$(date +%Y%m%d-%H%M%S)
mkdir -p backups
pg_dump options_tracker | gzip > "backups/options_tracker-$stamp.sql.gz"
echo "backups/options_tracker-$stamp.sql.gz"
