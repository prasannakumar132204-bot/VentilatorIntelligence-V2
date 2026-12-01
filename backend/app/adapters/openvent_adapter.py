"""OpenVentSim adapter for V2 VentilatorIntelligence.

Polls the Open Vent Sim emulator's ``/api/state`` endpoint and transforms the
emulator snapshot into V2 parameter readings. It is an independent V2 module
and does not modify the V1 bridge.

Data flow:
  OpenVentSim emulator (React + Vite, localhost:3000)
    -> HTTP GET /api/state
  V2 adapter (in the backend process)
    -> POST /api/v2/ingest/openvent
  V2 backend ingest
    -> StreamAnalyzer
  V2 dashboard display

All values are simulation-derived. They are not physical measurements and are
never presented as hardware data.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Optional

from .base import BaseAdapter

_LOGGER = logging.getLogger("v2.openvent_adapter")


# Maps V2 parameter keys to Open Vent Sim state parameter names and conversions.
FIELD_MAP: dict[str, tuple[str, float]] = {
    "peak_inspiratory_pressure": ("pPeak", 1.0),
    "plateau_pressure": ("pPlateau", 1.0),
    "peep": ("peep", 1.0),
    "mean_airway_pressure": ("pMean", 1.0),
    "tidal_volume": ("volumeExpired", 1.0),
    "respiration_rate": ("measuredFrequency", 1.0),
    "minute_ventilation": ("volumeMinute", 1.0),
    "end_tidal_co2": ("etco2", 1.0),
    "leak_fraction": ("leakPercentage", 0.01),  # percentage -> fraction
}

# Mode mapping: Open Vent Sim mode -> V2 canonical mode.
MODE_MAP: dict[str, str] = {
    "VC": "VC-AC",
    "PC": "PC-AC",
    "PS": "PC-AC",
    "SIMV": "VC-AC",
    "CPAP": "CPAP",
    # HIGH_FLOW is oxygen therapy, not a ventilation mode; do not invent a mode.
}


def map_mode(openvent_mode: str, ps_level: Optional[float] = None) -> Optional[str]:
    """Map an Open Vent Sim ventilation mode to a V2 canonical mode."""
    return MODE_MAP.get(str(openvent_mode).upper())


def build_reading(state: dict[str, Any], source_ts: float) -> Optional[dict]:
    """Convert an Open Vent Sim state snapshot into a V2 reading dict.

    Returns None if the emulator is not actively ventilating, the mode is not
    a ventilation mode, or no usable parameters are present. No values are
    invented for missing fields.
    """
    if not isinstance(state, dict):
        return None
    if state.get("isVentilationActive") is False:
        return None

    params = state.get("parameters")
    if not isinstance(params, dict) or not params:
        return None

    mode = map_mode(str(state.get("currentMode") or ""))
    if mode is None:
        return None

    reading: dict[str, Any] = {
        "timestamp": float(source_ts),
        "mode": mode,
    }

    for backend_key, (ov_key, conversion) in FIELD_MAP.items():
        raw = params.get(ov_key)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if val != val:  # NaN
            continue
        reading[backend_key] = round(val * conversion, 4)

    # Do not invent a peak flow from the single instantaneous waveform point
    # that OpenVentSim exposes. peak_inspiratory_flow is left unreported.

    essential = {"peak_inspiratory_pressure", "plateau_pressure", "peep", "tidal_volume"}
    if not any(k in reading for k in essential):
        return None

    return reading


class OpenVentAdapter(BaseAdapter):
    """Adapter that polls the Open Vent Sim emulator and forwards readings."""

    def __init__(self, emulator_url: str = "http://localhost:3000",
                 backend_url: str = "http://127.0.0.1:8001",
                 source_name: str = "openvent",
                 poll_interval: float = 1.0):
        super().__init__(backend_url, source_name)
        self.emulator_url = emulator_url.rstrip("/")
        self.poll_interval = poll_interval
        self._loop_task: Optional[asyncio.Task] = None
        self.last_state_at: Optional[float] = None
        self.last_skip_reason: Optional[str] = None

    def start(self) -> None:
        if self._loop_task is not None:
            return
        self.running = True
        self._loop_task = asyncio.get_running_loop().create_task(self._poll_loop())
        _LOGGER.info("OpenVentSim adapter starting (emulator=%s)", self.emulator_url)

    def stop(self) -> None:
        self.running = False
        if self._loop_task:
            self._loop_task.cancel()
            self._loop_task = None
        self.connected = False
        _LOGGER.info("OpenVentSim adapter stopped")

    def get_status(self) -> dict:
        return {
            "source": self.source_name,
            "emulator_url": self.emulator_url,
            "poll_interval": self.poll_interval,
            "connected": self.connected,
            "reading_count": self.reading_count,
            "error_count": self.error_count,
            "last_state_at": self.last_state_at,
            "last_skip_reason": self.last_skip_reason,
        }

    def get_calibration(self) -> dict:
        # Emulator values are simulation-derived, not physically calibrated.
        return {
            "has_calibration": True,
            "pressure_available": True,
            "basis": "simulation",
            "zero_reference": None,
            "calibration_points": [],
            "scale": None,
            "offset": 0.0,
            "calibration_version": "v2.0",
        }

    async def _poll_loop(self) -> None:
        try:
            while self.running:
                try:
                    state = await asyncio.to_thread(self._fetch_emulator_state)
                    if state is None:
                        self.connected = False
                        self.error_count += 1
                        self.last_skip_reason = "emulator state endpoint unreachable"
                    else:
                        self.connected = True
                        self.last_state_at = time.time()
                        reading = build_reading(state, time.time())
                        if reading is None:
                            self.last_skip_reason = (
                                "emulator is not ventilating or the snapshot has no usable ventilation mode/parameters"
                            )
                        else:
                            ok = await asyncio.to_thread(self._ingest_reading, reading)
                            if ok:
                                self.reading_count += 1
                                self.last_ts = reading["timestamp"]
                                self.consecutive_missing = 0
                                self.last_skip_reason = None
                            else:
                                self.error_count += 1
                    await asyncio.sleep(self.poll_interval)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.error_count += 1
                    self.connected = False
                    _LOGGER.warning("Poll loop error: %s", exc)
                    await asyncio.sleep(self.poll_interval)
        finally:
            self.running = False
            self.connected = False
            _LOGGER.info("OpenVentSim poll loop ended")

    def _fetch_emulator_state(self) -> Optional[dict]:
        """Fetch the current state snapshot from the emulator's endpoint."""
        try:
            url = f"{self.emulator_url}/api/state"
            req = urllib.request.Request(
                url, headers={"Accept": "application/json"}, method="GET"
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            if not text.strip():
                return None
            data = json.loads(text)
            return data if isinstance(data, dict) else None
        except (urllib.error.URLError, json.JSONDecodeError, OSError, TimeoutError) as exc:
            _LOGGER.debug("Emulator state fetch failed: %s", exc)
            return None

    def _ingest_reading(self, reading: dict) -> bool:
        """POST one normalised reading to the V2 backend."""
        try:
            url = f"{self.backend_url}/api/v2/ingest/openvent"
            payload = json.dumps({"readings": [reading]}).encode("utf-8")
            req = urllib.request.Request(
                url, data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode() or "{}")
                return int(body.get("accepted", 0)) > 0
        except urllib.error.HTTPError as exc:
            _LOGGER.warning("Backend HTTP error: %s %s", exc.code, exc.reason)
        except Exception as exc:
            _LOGGER.warning("OpenVent ingest error: %s", exc)
        return False
