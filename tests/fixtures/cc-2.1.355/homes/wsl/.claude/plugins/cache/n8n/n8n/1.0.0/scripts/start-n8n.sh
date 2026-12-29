#!/usr/bin/env bash
# Starts the server. Made up for the tests.
set -eu
. "$(dirname "$0")/lib.sh"
npx -y n8n start --port "$(port_of)" &
echo $! > .n8n.pid
