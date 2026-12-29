#!/usr/bin/env bash
# Saves your Angel One details in .env on this computer. Nothing shows as you type.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
touch .env
chmod 600 .env

ask() {
  local value
  read -rsp "$2 (Enter keeps the saved one): " value
  echo
  [ -n "$value" ] || return 0
  case $value in *\'*) echo "That can't contain a ' character."; exit 1;; esac
  sed -i "/^$1=/d" .env
  [ -z "$(tail -c1 .env)" ] || echo >> .env
  printf "%s='%s'\n" "$1" "$value" >> .env
}
ask ANGEL_API_KEY "SmartAPI key"
ask ANGEL_CLIENT_CODE "Client code"
ask ANGEL_PIN "PIN"
ask ANGEL_TOTP_SECRET "TOTP secret, the long key shown with the QR code"
echo "Saved in .env"
