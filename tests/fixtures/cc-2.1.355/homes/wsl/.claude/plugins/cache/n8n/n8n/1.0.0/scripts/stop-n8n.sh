#!/usr/bin/env bash
# Stops the server. Made up for the tests.
set -eu
kill "$(cat .n8n.pid)"
