#!/bin/sh
# Builds the Databricks App package into .deploy/app, uploads it, and deploys it.
#   ./deploy.sh <profile> <app name>      e.g. ./deploy.sh hse hse-dataproduct-builder-v4
set -e
PROFILE=${1:?profile}; APP=${2:?app name}
HERE=$(cd "$(dirname "$0")" && pwd)
ME=$(databricks current-user me --profile "$PROFILE" -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['userName'])")
TARGET="/Workspace/Users/$ME/hse-dataproduct-builder/v5/app"
(cd "$HERE/frontend" && npm run build >/dev/null)
rm -rf "$HERE/.deploy" && mkdir -p "$HERE/.deploy/app"
rsync -a --exclude __pycache__ "$HERE/backend/app" "$HERE/.deploy/app/"
cp "$HERE/backend/requirements.txt" "$HERE/app.yaml" "$HERE/.deploy/app/"
cp -R "$HERE/frontend/dist" "$HERE/.deploy/app/frontend_dist"
cat > "$HERE/.deploy/app/app.py" <<'PY'
"""Starts the app on the port Databricks Apps gives it (DATABRICKS_APP_PORT)."""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:create_app", factory=True, host="0.0.0.0", port=int(os.environ.get("DATABRICKS_APP_PORT", "8000")))
PY
databricks sync "$HERE/.deploy/app" "$TARGET" --full --profile "$PROFILE"
databricks apps deploy "$APP" --source-code-path "$TARGET" --profile "$PROFILE"
