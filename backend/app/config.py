"""Configurable detection and recovery rules for V2 VentilatorIntelligence.

Defaults are engineering choices for an experimental prototype (documented honestly).
Override any value with a JSON file pointed to by VI_V2_CONFIG_FILE, e.g.
    {"trend_persist_s": 15, "z_threshold": 3.5}
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

_DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "ventilator_intelligence_v2.db"


@dataclass
class DetectionConfig:
    # --- baseline ---
    baseline_readings: int = 20          # valid readings needed to establish a baseline
    # --- rolling analysis ---
    window_readings: int = 12            # rolling window length (valid readings)
    z_threshold: float = 3.5             # robust z-score needed to flag a reading
    min_abnormal_fraction: float = 0.75  # share of window abnormal (same direction) to call it persistent
    min_persist_readings: int = 4        # never call persistent on fewer readings than this
    # --- persistence (seconds of reading timestamps, not wall clock) ---
    trend_persist_s: float = 15.0        # NORMAL/OBSERVING -> ABNORMAL TREND
    fault_persist_s: float = 30.0        # ABNORMAL TREND -> POSSIBLE FAULT (needs >= 2 related params)
    # --- recovery ---
    recovery_band_factor: float = 0.5    # within this fraction of the abnormal threshold counts as recovered (hysteresis)
    recovery_s: float = 15.0             # continuous in-band time before RECOVERING -> NORMAL
    # --- data quality ---
    min_valid_fraction: float = 0.5      # below this valid share of recent readings -> INSUFFICIENT DATA
    stale_after_s: float = 5.0           # no reading for this long -> INSUFFICIENT DATA (stale)
    disconnect_after_s: float = 10.0     # no reading for this long -> DATA SOURCE DISCONNECTED
    max_future_skew_s: float = 5.0       # reject timestamps further in the future than this
    # --- notifications ---
    notify_on_abnormal_trend: bool = True
    notify_on_possible_fault: bool = True
    notify_on_disconnect: bool = True
    notify_on_recovery: bool = True
    # --- runtime ---
    synthetic_interval_s: float = 1.0    # one breath-summary reading per interval in synthetic mode
    db_path: str = field(default_factory=lambda: os.environ.get("VI_V2_DB_PATH") or str(_DEFAULT_DB_PATH))

    def to_dict(self) -> dict:
        return asdict(self)


def load_config() -> DetectionConfig:
    cfg = DetectionConfig()
    path = os.environ.get("VI_V2_CONFIG_FILE")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            overrides = json.load(fh)
        valid = {f.name for f in fields(DetectionConfig)}
        for key, value in overrides.items():
            if key in valid:
                setattr(cfg, key, value)
    return cfg