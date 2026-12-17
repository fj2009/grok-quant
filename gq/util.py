from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|xai-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,})")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    dt = dt or utcnow()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def ms_to_dt(ms: int | float) -> datetime:
    return datetime.fromtimestamp(float(ms) / 1000.0, tz=timezone.utc)


def dt_to_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def base_symbol(symbol: str) -> str:
    return symbol.split("/")[0].split(":")[0].upper()


def pair_symbol(symbol: str) -> str:
    return f"{base_symbol(symbol)}/USDT"


def round_step(value: float, step: float) -> float:
    if step <= 0:
        return value
    return math.floor(value / step + 1e-12) * step


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
        if math.isnan(out) or math.isinf(out):
            return default
        return out
    except (TypeError, ValueError):
        return default


def jdump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=_json_default, separators=(",", ":"))


def jload(value: str | None, default: Any = None):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _json_default(obj):
    if isinstance(obj, datetime):
        return iso(obj)
    if hasattr(obj, "item"):
        return obj.item()
    if hasattr(obj, "tolist"):
        return obj.tolist()
    return str(obj)


def redact(text: str) -> str:
    text = SECRET_RE.sub("[REDACTADO]", str(text))
    for key, val in os.environ.items():
        if key.endswith(("_KEY", "_TOKEN", "_SECRET")) and val and len(val) > 6:
            text = text.replace(val, "[REDACTADO]")
    return text


def stable_id(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def day_start(dt: datetime | None = None) -> datetime:
    dt = dt or utcnow()
    return dt.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def next_funding_time(dt: datetime) -> datetime:
    dt = dt.astimezone(timezone.utc)
    candidates = []
    for hour in (0, 8, 16):
        c = dt.replace(hour=hour, minute=0, second=0, microsecond=0)
        if c <= dt:
            c += timedelta(days=1)
        candidates.append(c)
    return min(candidates)


def fmt_money(value: float, decimals: int = 2) -> str:
    return f"{value:,.{decimals}f}"
