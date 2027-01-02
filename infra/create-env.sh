#!/bin/sh
# Writes .env once. Existing passwords are never replaced.
set -eu
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  echo ".env already exists, so nothing was changed."
  exit 0
fi

secret() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }

folder=${STORAGE_DIR:-}
if [ -z "$folder" ] && [ -t 0 ]; then
  echo "Where should videos be kept?"
  echo "Type a folder on a drive with enough space, for example D:\\content-factory"
  while :; do
    printf "Or press Enter to use Docker's own storage: "
    read -r folder || folder=
    folder=$(printf '%s' "$folder" | tr -d '"\r' | tr '\\' '/' | sed 's/^ *//; s/ *$//')
    case $folder in
      "" | /* | [A-Za-z]:/?*) break ;;
      *) echo "Write the full path, with the drive letter." ;;
    esac
  done
fi

umask 077
# Written under another name first, so that a stopped setup leaves no half-made .env.
while IFS= read -r line; do
  case $line in
    POSTGRES_PASSWORD=* | APP_DB_PASSWORD=* | S3_SECRET_KEY=*) echo "${line%%=*}=$(secret)" ;;
    STORAGE_DIR=*) printf 'STORAGE_DIR=%s\n' "$folder" ;;
    *) printf '%s\n' "$line" ;;
  esac
done < .env.example > .env.new
mv .env.new .env
echo "Created .env. Keep a copy of it: without it the saved data cannot be opened."
