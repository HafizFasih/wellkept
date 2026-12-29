#!/usr/bin/env python3
"""PostToolUse: a reminder after a commit. Made up for the tests."""
import json
import sys

data = json.load(sys.stdin)
if "git commit" in (data.get("tool_input") or {}).get("command", ""):
    print("Time to look back?")
