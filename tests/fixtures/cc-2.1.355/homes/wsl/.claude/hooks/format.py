#!/usr/bin/env python3
"""PostToolUse: names the file that was changed. Made up for the tests."""
import json
import sys

data = json.load(sys.stdin)
print((data.get("tool_input") or {}).get("file_path", ""))
