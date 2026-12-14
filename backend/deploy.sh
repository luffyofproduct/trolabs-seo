#!/usr/bin/env bash
# Stage the committed source (git HEAD) of each app into .build/, then deploy.
# Uncommitted changes in the app repos are not deployed.
set -euo pipefail
cd "$(dirname "$0")"

# The Fly app name comes from the environment or backend/.env (gitignored).
if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${FLY_APP:?Set FLY_APP to your Fly.io app name, in the environment or backend/.env}"
DEV="$(cd ../.. && pwd)"

rm -rf .build
for app in serp-score keyword-research emd-finder; do
  mkdir -p ".build/$app"
  git -C "$DEV/$app" archive HEAD | tar -x -C ".build/$app"
  echo "staged $app @ $(git -C "$DEV/$app" rev-parse --short HEAD)"
done

fly deploy --app "$FLY_APP" "$@"
