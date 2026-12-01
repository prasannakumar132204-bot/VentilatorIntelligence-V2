"""Incoming data validation for V2 VentilatorIntelligence.

A reading is classified as:
  valid   - timestamp OK and every reported parameter is numeric, finite and plausible
  partial - timestamp OK, some parameters missing/invalid (those are nulled), at least one usable
  invalid - unusable (bad/missing timestamp, out of order, or no usable parameter)

Invalid values are never "repaired" or interpolated; they are nulled and noted.
Timestamp ordering and deduplication are enforced here.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .parameters import MODES, PARAMETERS, PLAUSIBLE_RANGES


@dataclass
class ValidationResult:
    quality: str                      # valid | partial | invalid
    values: dict[str, Optional[float]]
    notes: list[str] = field(default_factory=list)
    timestamp: Optional[float] = None
    mode: Optional[str] = None


def validate_reading(raw: dict[str, Any], last_ts: Optional[float] = None,
                     max_future_skew_s: float = 5.0, now: Optional[float] = None) -> ValidationResult:
    notes: list[str] = []
    now = time.time() if now is None else now

    ts = raw.get("timestamp")
    ts_ok = isinstance(ts, (int, float)) and not isinstance(ts, bool) and math.isfinite(ts)
    if not ts_ok:
        notes.append("missing or non-numeric timestamp")
    elif ts > now + max_future_skew_s:
        notes.append(f"timestamp {ts - now:.1f}s in the future")
        ts_ok = False
    elif last_ts is not None and ts <= last_ts:
        notes.append("timestamp not after previous reading (out of order or duplicate)")
        ts_ok = False

    mode = raw.get("mode")
    if not isinstance(mode, str) or mode.upper() not in MODES:
        notes.append(f"unknown or missing mode {mode!r}")
        mode = None
    else:
        mode = mode.upper()

    values: dict[str, Optional[float]] = {}
    usable = 0
    for key in PARAMETERS:
        pdef = PARAMETERS[key]
        v = raw.get(key)
        if v is None:
            values[key] = None
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            notes.append(f"{key}: non-numeric value {v!r}")
            values[key] = None
            continue
        if not math.isfinite(float(v)):
            notes.append(f"{key}: non-finite value")
            values[key] = None
            continue
        # Broad engineering plausibility bounds. Out-of-range values are
        # nulled and noted; they are never clamped or used in analysis.
        lo, hi = PLAUSIBLE_RANGES.get(key, (None, None))
        if lo is not None and not (lo <= float(v) <= hi):
            notes.append(f"{key}: {v!r} outside plausible range [{lo}, {hi}]")
            values[key] = None
            continue
        if key == "hx710b_raw" or key == "pot_raw":
            # Raw sensor values must be integral. JSON numbers such as 12345.0
            # are accepted and stored as int; a fractional count is rejected.
            if isinstance(v, float) and not v.is_integer():
                notes.append(f"{key}: expected integer, got {v!r}")
                values[key] = None
                continue
            values[key] = int(v)
            usable += 1
        else:
            # Calibrated pressure / OpenVentSim parameters - accept finite values.
            values[key] = float(v)
            usable += 1

    if not ts_ok or mode is None or usable == 0:
        if usable == 0:
            notes.append("no usable measurements")
        return ValidationResult("invalid", values, notes, ts if ts_ok else None, mode)

    quality = "valid" if not notes else "partial"
    return ValidationResult(quality, values, notes, float(ts), mode)