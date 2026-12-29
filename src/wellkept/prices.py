"""API prices, used only to weigh usage: a cached token costs far less than an output token,
so raw token counts say little. Shown as shares, never as dollars.

Copied by hand, because wellkept never goes online: when prices change, update the table AND the date.
A model or speed that isn't here has no price: it is named on the page, never guessed."""

import re

DATE = "2026-12-24"
SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"

# Dollars per million tokens: (input, cache read, output). Writes follow from input, for every model.
PRICES = {
    "claude-fable-5-2": (8, 0.20, 40),
    "claude-mythos-5-2": (8, 0.20, 40),
    "claude-fable-5-1": (10, 0.25, 50),
    "claude-mythos-5-1": (10, 0.25, 50),
    "claude-fable-5": (10, 1, 50),
    "claude-mythos-5": (10, 1, 50),
    "claude-opus-5-6": (4, 0.20, 20),
    "claude-opus-5-5": (4, 0.20, 20),
    "claude-opus-5": (5, 0.50, 25),
    "claude-opus-4-8": (5, 0.50, 25),
    "claude-opus-4-7": (5, 0.50, 25),
    "claude-opus-4-6": (5, 0.50, 25),
    "claude-opus-4-5": (5, 0.50, 25),
    "claude-opus-4-1": (15, 1.50, 75),
    "claude-opus-4": (15, 1.50, 75),
    "claude-sonnet-5-6": (2, 0.10, 10),
    "claude-sonnet-5-5": (2, 0.10, 10),
    "claude-sonnet-5": (2, 0.20, 10),
    "claude-sonnet-4-6": (3, 0.30, 15),
    "claude-sonnet-4-5": (3, 0.30, 15),
    "claude-sonnet-4": (3, 0.30, 15),
    "claude-haiku-5-5": (0.10, 0.01, 0.50),
    "claude-haiku-4-5": (1, 0.10, 5),
}
WRITE_5M, WRITE_1H = 1.25, 2  # times the input price
HAIKU_55_LONG = (0.50, 0.05, 2.50)  # the whole request, once its prompt is over 100,000 tokens
FAST = {"claude-fable-5-2", "claude-mythos-5-2", "claude-opus-5-6", "claude-opus-5-5", "claude-opus-5"}  # everything costs double


def base(model: str | None) -> str:
    """claude-opus-5-5[1m] and claude-opus-5-5-20261101 are claude-opus-5-5."""
    return re.sub(r"-\d{8}$", "", re.sub(r"\[.*\]$", "", model or ""))


def cost(model: str | None, input: int, read: int, w5: int, w1h: int, out: int, fast: bool, context: int | None = None) -> float | None:
    """One reply in API dollars, or None when its price isn't known. For a part of a reply, `context` is
    the whole reply's: a long one costs more per token."""
    name = base(model)
    if name not in PRICES or (fast and name not in FAST):
        return None
    long = name == "claude-haiku-5-5" and (input + read + w5 + w1h if context is None else context) > 100_000
    p_in, p_read, p_out = HAIKU_55_LONG if long else PRICES[name]
    usd = p_in * (input + WRITE_5M * w5 + WRITE_1H * w1h) + p_read * read + p_out * out
    return usd * (2 if fast else 1) / 1_000_000
