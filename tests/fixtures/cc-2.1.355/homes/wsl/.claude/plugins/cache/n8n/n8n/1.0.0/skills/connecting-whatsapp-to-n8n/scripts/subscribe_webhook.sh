#!/usr/bin/env bash
# Tells the message service where to send. Made up for the tests.
set -eu
curl -fsS -X POST "https://messages.example.com/subscribe" -d "url=$1"
