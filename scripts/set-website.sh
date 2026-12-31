#!/usr/bin/env bash
# Saves the website's address in .env and creates your admin login. Run it again to change them.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
touch .env
chmod 600 .env

read -rp "Website address, for example nifty.example.com: " address
address=${address#http://}; address=${address#https://}; address=${address%%/*}; address=${address,,}
[[ $address =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$ ]] || { echo "That isn't a website address."; exit 1; }

save() {
  sed -i "/^$1=/d" .env
  [ -z "$(tail -c1 .env)" ] || echo >> .env
  printf "%s='%s'\n" "$1" "$2" >> .env
}
save WEBSITE_ADDRESS "$address"
save COMPOSE_PROFILES website    # from now on, "docker compose up -d" starts the website too
sed -i '/^WEBSITE_USER=/d; /^WEBSITE_PASSWORD_HASH=/d' .env    # accounts live in the database now

read -rp "User name for the admin: " user
docker compose build
docker compose run --rm cli account "$user"    # asks for the password and stores only its hash

echo
echo "Address: https://$address"
echo "Start it with: docker compose up -d"
