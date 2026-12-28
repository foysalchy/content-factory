#!/bin/sh
# Starts Content Factory. The first run also creates .env with random passwords.
set -eu
cd "$(dirname "$0")"

secret() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }

if [ ! -f .env ]; then
  umask 077
  sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(secret)/" \
    -e "s/^APP_DB_PASSWORD=.*/APP_DB_PASSWORD=$(secret)/" \
    -e "s/^S3_SECRET_KEY=.*/S3_SECRET_KEY=$(secret)/" .env.example > .env
  echo "Created .env. To keep videos in another folder, set STORAGE_DIR there before uploading."
fi

docker compose up -d --build --wait
port=$(sed -n 's/^WEB_PORT=//p' .env)
echo "Content Factory is running at http://localhost:${port:-3000}"
