#!/bin/sh
# Starts Mastodon and prints what tests/test_real_server.py has to know about it.
# It needs Docker, port 443 and a line in /etc/hosts: 127.0.0.1 mastodon.test
set -eu
cd "$(dirname "$0")"
out=$(cd ../.. && pwd)/out/mastodon
mkdir -p "$out"

for key in SECRET_KEY_BASE ACTIVE_RECORD_ENCRYPTION_DETERMINISTIC_KEY \
  ACTIVE_RECORD_ENCRYPTION_KEY_DERIVATION_SALT ACTIVE_RECORD_ENCRYPTION_PRIMARY_KEY; do
  echo "$key=$(openssl rand -hex 32)"
done > "$out/keys.env"

docker compose up --wait --quiet-pull >&2
docker compose exec -T web bin/tootctl accounts create robin --email robin@example.org --confirmed --approve >&2
token=$(docker compose exec -T web bin/rails runner '
  scopes = "read:accounts read:statuses write:media write:statuses"
  app = Doorkeeper::Application.create!(name: "test", redirect_uri: "urn:ietf:wg:oauth:2.0:oob", scopes: scopes)
  puts Doorkeeper::AccessToken.create!(application: app, resource_owner_id: User.first.id, scopes: scopes).token
' | tail -n 1)
docker compose cp proxy:/data/caddy/pki/authorities/local/root.crt "$out/root.crt" >&2

echo "MASTODON=https://mastodon.test"
echo "MASTODON_TOKEN=$token"
echo "SSL_CERT_FILE=$out/root.crt"
