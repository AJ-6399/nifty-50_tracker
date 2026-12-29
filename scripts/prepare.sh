#!/usr/bin/env bash
# Checks Docker and creates .env with a random database password. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077

docker compose version >/dev/null 2>&1 || { echo "Docker Compose is missing."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker isn't running, or you can't use it yet."; exit 1; }

touch .env
chmod 600 .env
if ! grep -q '^POSTGRES_PASSWORD=.' .env; then
  sed -i '/^POSTGRES_PASSWORD=/d' .env
  [ -z "$(tail -c1 .env)" ] || echo >> .env
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)" >> .env
  echo "Created a database password in .env"
fi

echo "Ready."
