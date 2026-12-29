#!/usr/bin/env python3
"""Checks that a skill has a header. Made up for the tests."""
import sys

sys.exit(0 if open(sys.argv[1]).read().startswith("---") else 1)
