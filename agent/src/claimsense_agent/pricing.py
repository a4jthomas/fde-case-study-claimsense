"""Estimated model cost from token counts, using a price table (standard library only).

The table is ``model_prices.json`` next to this file, or the file named by ``CLAIMSENSE_PRICING_FILE``. A brain label
(``litellm:openai/gpt-4o-mini``, ``bedrock:us.anthropic.claude-haiku-4-5-...``, ``openai:gpt-4o-mini``, ``mock``) is
matched to the longest model key it contains. A label with no match has **no price**: callers get ``None`` and must
report it as unpriced; this module never guesses a price.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).with_name("model_prices.json")


class PricingError(Exception):
    pass


def load_prices(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path or os.environ.get("CLAIMSENSE_PRICING_FILE") or DEFAULT_PATH)
    try:
        table = json.loads(p.read_text(encoding="utf-8"))
        per = float(table["per_tokens"])
        models = {str(k).lower(): (float(v["input"]), float(v["output"])) for k, v in table["models"].items()}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise PricingError(f"cannot read the price table {p}: {type(e).__name__}: {e}") from e
    if per <= 0 or any(i < 0 or o < 0 for i, o in models.values()):
        raise PricingError(f"the price table {p} has a non-positive unit or a negative price")
    return {"path": str(p), "per_tokens": per, "models": models, "as_of": table.get("as_of"), "currency": table.get("currency", "USD")}


def as_of_epoch(table: dict[str, Any]) -> float | None:
    try:
        return datetime.strptime(str(table.get("as_of")), "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def price_for(brain: str, table: dict[str, Any]) -> tuple[float, float] | None:
    """(input, output) price per ``per_tokens`` tokens for this brain label, or None if it is not in the table."""
    label = (brain or "").lower()
    keys = [k for k in table["models"] if k in label]
    return table["models"][max(keys, key=len)] if keys else None


def cost_usd(brain: str, input_tokens: int, output_tokens: int, table: dict[str, Any]) -> tuple[float, float] | None:
    """(input cost, output cost) in USD, or None when the brain has no price."""
    price = price_for(brain, table)
    if price is None:
        return None
    per = table["per_tokens"]
    return input_tokens * price[0] / per, output_tokens * price[1] / per
