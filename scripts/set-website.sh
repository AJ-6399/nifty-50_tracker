#!/usr/bin/env bash
# Saves the website's address and login in .env and shows a new password once. Run it again to change them.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
touch .env
chmod 600 .env

read -rp "Website address, for example nifty.example.com: " address
address=${address#http://}; address=${address#https://}; address=${address%%/*}; address=${address,,}
[[ $address =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$ ]] || { echo "That isn't a website address."; exit 1; }

read -rp "User name for the login: " user
[[ $user =~ ^[A-Za-z0-9._-]+$ ]] || { echo "Use only letters, digits, dots, dashes and underscores."; exit 1; }

password=$(openssl rand -hex 16)    # 128 random bits, far too many to guess
hash=$(printf '%s\n' "$password" | docker run --rm -i caddy:2-alpine caddy hash-password)
[[ $hash == '$2'* ]] || { echo "The password couldn't be prepared. Nothing was changed."; exit 1; }

save() {
  sed -i "/^$1=/d" .env
  [ -z "$(tail -c1 .env)" ] || echo >> .env
  printf "%s='%s'\n" "$1" "$2" >> .env    # single quotes keep the $ signs of the hash as they are
}
save WEBSITE_ADDRESS "$address"
save WEBSITE_USER "$user"
save WEBSITE_PASSWORD_HASH "$hash"
save COMPOSE_PROFILES website    # from now on, "docker compose up -d" starts the website too

echo
echo "Address:   https://$address"
echo "User name: $user"
echo "Password:  $password"
echo "Save the password now. Only its hash is stored, so it can't be shown again."
