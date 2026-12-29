#!/usr/bin/env bash
# Waits for the server. Made up for the tests.
set -eu
. "$(dirname "$0")/lib.sh"
until curl -fsS "http://localhost:$(port_of)/ready"; do sleep 1; done
