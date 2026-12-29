"""Dollars for the Usage page, from ccusage if you have it installed. wellkept doesn't price usage
itself, and never downloads the tool: no ccusage on PATH, no dollars.

It runs with --offline (its built-in price list) and DO_NOT_TRACK (else it sends a ping a day)."""

import json
import os
import shutil
import subprocess

from wellkept import wsl
from wellkept.homes import Home

TIMEOUT = 60  # seconds, per home
ARGS = ["claude", "daily", "--json", "--offline", "--timezone", "local"]


def _days(program: str, h: Home) -> tuple[dict[str, float], list[str]]:
    """Dollars per day, and the days that hold a model without a price: ccusage counts that as 0."""
    wsl.check(h.config_dir)
    env = {**os.environ, "DO_NOT_TRACK": "1", "CLAUDE_CONFIG_DIR": str(h.config_dir)}
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = subprocess.run([program, *ARGS], env=env, capture_output=True, timeout=TIMEOUT, check=True, stdin=subprocess.DEVNULL, creationflags=hidden)
    days, unpriced = {}, []
    got = json.loads(done.stdout)
    for row in got["daily"]:
        if not isinstance(row, dict):
            continue
        day, usd = row.get("date", row.get("period")), row.get("totalCost")
        if isinstance(day, str) and type(usd) in (int, float):
            days[day] = float(usd)
            models = row.get("modelBreakdowns")
            if any(isinstance(m, dict) and m.get("missingPricing") for m in (models if isinstance(models, list) else [])):
                unpriced.append(day)
    totals = got.get("totals")
    if not unpriced and isinstance(totals, dict) and totals.get("unpricedModels"):
        unpriced = list(days)  # it doesn't say which days
    return days, unpriced


def build(homes: list[Home]) -> dict:
    """{home: {local day: dollars}}, for every day ccusage knows."""
    program = shutil.which("ccusage")
    out: dict = {"found": bool(program), "days": {}, "failed": [], "unpriced": {}}
    for h in homes if program else []:
        try:
            out["days"][h.id], missing = _days(program, h)
            if missing:
                out["unpriced"][h.id] = missing
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            out["failed"].append(h.id)
    return out
