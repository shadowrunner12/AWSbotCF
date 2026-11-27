#!/bin/sh
set -e
cd "$(dirname "$0")"

before=$(git rev-parse HEAD)
git pull --ff-only
./venv/bin/pip install --no-cache-dir -q -r requirements.txt
after=$(git rev-parse HEAD)

if [ "$before" = "$after" ]; then
  echo UP-TO-DATE
else
  echo "UPDATED $(git log --oneline -1)"
fi
