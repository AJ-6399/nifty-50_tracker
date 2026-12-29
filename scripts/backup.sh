#!/usr/bin/env bash
# Writes the whole database to backups/. Recorded options data can't be downloaded again.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p backups
file="backups/nifty-$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$file.part"' EXIT
docker compose exec -T db pg_dump -U nifty --format=custom nifty > "$file.part"
mv "$file.part" "$file"
echo "Saved $file ($(du -h "$file" | cut -f1))"
