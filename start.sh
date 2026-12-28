#!/bin/sh
# Starts Content Factory. The first run also creates .env.
set -eu
cd "$(dirname "$0")"
[ -f .env ] || sh infra/create-env.sh
docker compose up -d --build --wait
port=$(sed -n 's/^WEB_PORT=//p' .env)
echo "Content Factory is running at http://localhost:${port:-3000}"
