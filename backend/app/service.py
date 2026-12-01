"""Monitoring service for V2 VentilatorIntelligence.

Owns the database, one analyzer per data source (hardware and OpenVentSim),
the background loop that drives ingestion checks for stale sources, and the
event/notification pipeline.

V2 architecture:
 - Two independent analysis pipelines: "hardware" and "openvent"
 - Each has its own session, baseline, window, and state machine
 - Shared notification/outbox service
 - Calibration status tracked per source
 - Structured event generation with possible-cause explanations
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import re
import time
from typing import Any, Optional

from .analysis.engine import StreamAnalyzer
from .config import DetectionConfig
from .db import Database
from .notifications import Notifier

SOURCE_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
DEFAULT_SOURCES = ("hardware", "openvent")


def _linear_fit(points: list[dict]) -> tuple[Optional[float], float]:
    """Least-squares fit of cmH2O = scale * raw + offset.

    Returns (None, 0.0) when the points cannot define a unique line.
    """
    if len(points) < 2:
        return None, 0.0
    n = float(len(points))
    sx = sum(float(p["raw"]) for p in points)
    sy = sum(float(p["cmh2o"]) for p in points)
    sxx = sum(float(p["raw"]) ** 2 for p in points)
    sxy = sum(float(p["raw"]) * float(p["cmh2o"]) for p in points)
    den = n * sxx - sx * sx
    if abs(den) < 1e-12:
        return None, 0.0
    scale = (n * sxy - sx * sy) / den
    offset = (sy - scale * sx) / n
    return scale, offset


class MonitorService:
    def __init__(self, cfg: DetectionConfig, db: Optional[Database] = None, send_email_async: bool = True):
        self.cfg = cfg
        self.db = db or Database(cfg.db_path)
        self.notifier = Notifier(self.db, send_async=send_email_async)
        self.analyzers: dict[str, StreamAnalyzer] = {}
        self._task: Optional[asyncio.Task] = None
        self.adapters: dict[str, Any] = {}
        self.calibration_state: dict[str, dict] = {}

        # Both pipelines exist from startup, even before any reading arrives.
        for source in DEFAULT_SOURCES:
            self.analyzers[source] = StreamAnalyzer(source, False, self.cfg, self.db, self.notifier)
        self.calibration_state["hardware"] = self._default_calibration("hardware")
        self.calibration_state["openvent"] = self._default_calibration("openvent")
        stored = self.db.load_calibration("hardware")
        if stored:
            merged = self._default_calibration("hardware")
            merged.update(stored)
            if merged.get("scale") is None:
                merged["pressure_available"] = False
            self.calibration_state["hardware"] = merged
        self._sync_analyzer_calibration("hardware")

    # ------------------------------------------------------------- analyzers
    def analyzer(self, source: str) -> StreamAnalyzer:
        """Get or create a StreamAnalyzer for the given source."""
        if source not in self.analyzers:
            self.analyzers[source] = StreamAnalyzer(source, False, self.cfg, self.db, self.notifier)
        return self.analyzers[source]

    def ingest(self, source: str, reading: dict, now: Optional[float] = None) -> dict:
        """Ingest a reading for the given source.

        V2 supports two primary sources:
        - "hardware": HX710B pressure + potentiometer from the ESP32
        - "openvent": OpenVentSim emulator parameters

        Hardware pressure is computed here from the configured calibration.
        A raw count is never treated as cmH2O unless a usable calibration
        (scale or at least two calibration points) has been supplied.
        """
        if source not in DEFAULT_SOURCES:
            raise ValueError(f"Unknown source '{source}'. V2 supports 'hardware' and 'openvent'")
        if not SOURCE_RE.match(source):
            raise ValueError(f"Invalid source name '{source}'")

        payload = dict(reading)
        if source == "hardware":
            pressure, calibrated = self._apply_hardware_calibration(payload.get("hx710b_raw"))
            payload["pressure_cmh2o"] = pressure
            payload["calibrated"] = calibrated
        return self.analyzers[source].process(payload, None, now)

    # ------------------------------------------------------------- calibration
    @staticmethod
    def _default_calibration(source: str) -> dict:
        if source == "openvent":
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
        return {
            "has_calibration": False,
            "pressure_available": False,
            "basis": "raw_sensor",
            "zero_reference": None,
            "calibration_points": [],
            "scale": None,
            "offset": 0.0,
            "calibration_version": "v2.0",
        }

    def set_calibration(self, source: str, has_calibration: bool, **kwargs: Any) -> None:
        """Set calibration state for a source.

        Hardware:
          * ``calibration_points`` (>=2) define an absolute raw -> cmH2O line.
          * or ``scale`` + optional ``zero_reference``/``offset`` define it.
          * ``has_calibration=True`` without either is stored but
            ``pressure_available`` stays False, so no pressure is reported.
        OpenVentSim values are simulation-derived; they are marked as a
        simulation basis, never as a physical calibration.
        """
        if source == "openvent":
            self.calibration_state[source] = self._default_calibration("openvent")
            self._sync_analyzer_calibration(source)
            return

        points = [
            {"raw": float(p["raw"]), "cmh2o": float(p["cmh2o"])}
            for p in kwargs.get("calibration_points", [])
            if isinstance(p, dict) and "raw" in p and "cmh2o" in p
        ]
        scale_in = kwargs.get("scale")
        scale = float(scale_in) if isinstance(scale_in, (int, float)) and not isinstance(scale_in, bool) else None
        offset = float(kwargs.get("offset") or 0.0)
        zero_reference = kwargs.get("zero_reference")
        zero_reference = (float(zero_reference)
                          if isinstance(zero_reference, (int, float)) and not isinstance(zero_reference, bool)
                          else None)

        basis = "none"
        if has_calibration and scale is None and len(points) >= 2:
            fitted_scale, fitted_offset = _linear_fit(points)
            if fitted_scale is not None:
                scale = fitted_scale
                offset = fitted_offset
                # Points define the absolute mapping; a zero reference would
                # double-subtract, so it is not applied in this mode.
                zero_reference = None
                basis = "points"

        if scale is not None and abs(scale) < 1e-12:
            # A zero slope cannot convert counts to pressure.
            scale = None
            basis = "none"
        if has_calibration and scale is not None:
            basis = "scale" if basis == "none" else basis
            pressure_available = True
        else:
            pressure_available = False
            if not has_calibration:
                points = []
                scale = None
                offset = 0.0
                zero_reference = None

        self.calibration_state[source] = {
            "has_calibration": bool(has_calibration),
            "pressure_available": pressure_available,
            "basis": basis,
            "zero_reference": zero_reference,
            "calibration_points": points,
            "scale": scale,
            "offset": offset,
            "calibration_version": "v2.0",
        }
        self.db.save_calibration(source, self.calibration_state[source])
        self._sync_analyzer_calibration(source)

    def _sync_analyzer_calibration(self, source: str) -> None:
        analyzer = self.analyzers.get(source)
        if analyzer is not None:
            analyzer.calibration_status = copy.deepcopy(self.get_calibration(source))

    def get_calibration(self, source: str) -> dict:
        """Get calibration state for a source."""
        return copy.deepcopy(self.calibration_state.get(source, self._default_calibration(source)))

    def _apply_hardware_calibration(self, raw_count: Any) -> tuple[Optional[float], bool]:
        """Return (pressure_cmh2o, calibrated) for a raw HX710B count."""
        cal = self.get_calibration("hardware")
        if raw_count is None or not cal.get("has_calibration") or not cal.get("pressure_available"):
            return None, False
        scale = cal.get("scale")
        if scale is None:
            return None, False
        try:
            raw = float(raw_count)
        except (TypeError, ValueError):
            return None, False
        reference = cal.get("zero_reference")
        reference = float(reference) if reference is not None else 0.0
        offset = float(cal.get("offset") or 0.0)
        return round(scale * (raw - reference) + offset, 4), True

    # ------------------------------------------------------------- synthetic (reserved)
    def synthetic_step(self, now: Optional[float] = None) -> Optional[dict]:
        now = time.time() if now is None else now
        # V2 reserves 'synthetic' for internal test mode only.
        return None

    def tick(self, now: Optional[float] = None) -> dict:
        """Called periodically to detect stale / disconnected sources.

        Adapters do not force a disconnect here: a source is stale when no
        reading has arrived for ``disconnect_after_s``. This keeps the two
        pipelines independent, including when only one bridge is running.
        """
        now = time.time() if now is None else now
        results: dict[str, dict] = {}
        for source, an in self.analyzers.items():
            an.tick(now, None)
            results[source] = an.status()
        return results

    async def run_loop(self) -> None:
        """Main background loop: tick all analyzers at the configured interval."""
        while True:
            try:
                self.tick()
            except Exception as exc:  # keep monitoring alive, surface error in logs
                print(f"[monitor loop] error: {exc!r}")
            await asyncio.sleep(self.cfg.synthetic_interval_s)

    def start_background(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self.run_loop())

    async def stop_background(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    # ------------------------------------------------------------- views
    def sources(self) -> list[dict]:
        """Return status for both V2 sources (hardware + OpenVentSim)."""
        now = time.time()
        out: list[dict] = []
        for name in DEFAULT_SOURCES:
            an = self.analyzers.get(name)
            st = an.status() if an else {
                "source": name,
                "is_synthetic": False,
                "state": "DATA_SOURCE_DISCONNECTED",
                "state_reason": "No data received yet",
            }
            last_wall = st.get("last_received_wall")
            age = (now - last_wall) if last_wall else None
            st["seconds_since_last_reading"] = age
            st["connected"] = age is not None and age < self.cfg.disconnect_after_s
            st["is_hardware"] = name == "hardware"
            st["is_emulator"] = name == "openvent"
            st["is_synthetic"] = False
            st["reading_count"] = self.db.count_readings(name)
            st["calibration_status"] = self.get_calibration(name)
            st["quality"] = self.db.quality_summary(name)
            adapter = self.adapters.get(name)
            if adapter is not None:
                try:
                    st["adapter"] = adapter.get_status()
                except Exception:
                    st["adapter"] = {"connected": False}

            if name == "hardware":
                st["label"] = "HARDWARE: SENSOR SERIAL"
                st["integration"] = {
                    "name": "Ventilator sensor serial feed",
                    "integration": "USB Serial -> Python bridge -> V2 backend",
                    "verified_in_this_build": bool(st["reading_count"]),
                    "physical_hardware_verified": False,
                    "note": (
                        "Accepts the SENSOR pressure/flow/volume/status line and legacy HX710B raw "
                        "frames. Reported pressure stays in its supplied kPa unit; physical hardware "
                        "verification is not claimed by this build."
                    ),
                }
            else:
                st["label"] = "EMULATOR: OpenVentSim"
                st["integration"] = {
                    "name": "OpenVentSim emulator",
                    "integration": "V2 adapter polls emulator /api/state -> V2 backend",
                    "verified_in_this_build": bool(st["reading_count"]),
                    "physical_hardware_verified": False,
                    "note": (
                        "OpenVentSim browser emulator. Values are simulation-derived and are not "
                        "physical measurements. The adapter polls the dev-server /api/state endpoint."
                    ),
                }
            out.append(st)
        return out

    def get_event(self, event_id: int) -> Optional[dict]:
        """Get a specific event by ID."""
        return self.db.get_event(event_id)

    def get_events(self, source: Optional[str] = None, active_only: bool = False, limit: int = 200) -> list[dict]:
        """Get events, optionally filtered by source."""
        return self.db.get_events(source=source, active_only=active_only, limit=limit)

    def acknowledge_event(self, event_id: int, by: str, note: str) -> bool:
        """Acknowledge an event."""
        return self.db.acknowledge_event(event_id, by, note)

    def get_notifications(self, since_id: int = 0, limit: int = 100) -> list[dict]:
        """Get notifications since given ID."""
        return self.db.get_notifications(since_id=since_id, limit=limit)
