#!/bin/sh
# Build the dashboard (static export) and copy it into the Python package. The logos come from web/logo/.
set -e
cd "$(dirname "$0")/../web"
node scripts/logo.mjs
NEXT_TELEMETRY_DISABLED=1 npm run build
rm -rf ../src/wellkept/static
cp -r out ../src/wellkept/static
echo "dashboard copied to src/wellkept/static"
