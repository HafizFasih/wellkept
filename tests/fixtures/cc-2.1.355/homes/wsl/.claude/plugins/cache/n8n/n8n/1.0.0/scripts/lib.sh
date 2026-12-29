#!/usr/bin/env bash
# Shared by the other scripts. Made up for the tests.
set -eu
port_of() { echo "${TEA_PORT:-40100}"; }
