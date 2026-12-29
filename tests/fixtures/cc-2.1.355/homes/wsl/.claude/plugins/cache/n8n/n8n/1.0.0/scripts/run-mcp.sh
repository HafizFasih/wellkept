#!/usr/bin/env bash
# Starts the MCP server. Made up for the tests.
set -eu
. "$(dirname "$0")/lib.sh"
curl -fsS "http://localhost:$(port_of)/ready" >/dev/null
exec npx -y n8n-mcp
