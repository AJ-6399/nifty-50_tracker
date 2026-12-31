#!/usr/bin/env bash
# Saves the optional Gemini key for the options chat in .env. Nothing shows as you type.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
touch .env
chmod 600 .env

read -rsp "Gemini API key (Enter alone removes the saved one): " key
echo
case $key in *[!A-Za-z0-9._-]*) echo "That doesn't look like a key."; exit 1;; esac
sed -i '/^GEMINI_API_KEY=/d' .env
[ -z "$(tail -c1 .env)" ] || echo >> .env
echo "GEMINI_API_KEY=$key" >> .env
echo "Saved in .env. To use it: docker compose up -d"
