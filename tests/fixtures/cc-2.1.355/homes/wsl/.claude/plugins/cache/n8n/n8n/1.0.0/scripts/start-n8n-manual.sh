#!/usr/bin/env bash
# Starts the server on a port you pick. Made up for the tests.
set -eu
npx -y n8n start --port "$1"
