#!/usr/bin/env python3
"""PreToolUse: asks before a force push. Made up for the tests."""
import json
import sys

data = json.load(sys.stdin)
if "push --force" in (data.get("tool_input") or {}).get("command", ""):
    print("Ask first.", file=sys.stderr)
    sys.exit(2)
