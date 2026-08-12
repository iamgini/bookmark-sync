#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

if [ -f "$ENV_FILE" ]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

if [ -z "$RAINDROP_TOKEN" ]; then
  echo "Error: RAINDROP_TOKEN not set."
  echo ""
  echo "1. Go to https://app.raindrop.io/settings/integrations"
  echo "2. Create new app (any name, e.g. 'bookmark-sync')"
  echo "3. Open the app → copy the Test token"
  echo "4. Add to $ENV_FILE:"
  echo "   RAINDROP_TOKEN=your-token-here"
  exit 1
fi

python3 "$SCRIPT_DIR/sync.py" "$@"
