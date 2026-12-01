"""Hardware adapter for V2 VentilatorIntelligence.

Reads ventilator SENSOR fields or legacy ESP32/HX710B raw counts over USB Serial
and forwards them to the V2 backend. This module is independent of the V1
bridges and never imports or modifies them.

Data flow:
  ESP32 firmware
    -> USB Serial
  Python bridge process (this adapter, or bridges/hardware_bridge.py)
    -> POST /api/v2/ingest/hardware (raw counts only)
  V2 backend ingest
    -> calibration (if configured)
    -> StreamAnalyzer
  V2 dashboard display

Calibration honesty: the adapter never turns a raw count into cmH2O. The
backend applies a configured calibration; without one the reading is stored
with pressure_cmh2o=None and calibrated=False.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Optional

from .base import BaseAdapter

_LOGGER = logging.getLogger("v2.hardware_adapter")

_HX710B_PATTERN = re.compile(r"^HX710B_RAW=(-?\d+),POT_RAW=(\d+)$")
_SENSOR_PATTERN = re.compile(
    r"^Src:(?P<source>[A-Z0-9_-]+)\s*\|\s*"
    r"P:\s*(?P<pressure>-?\d+(?:\.\d+)?)\s*kPa\s*\|\s*"
    r"Flow:\s*(?P<flow>-?\d+(?:\.\d+)?)\s*L/min\s*\|\s*"
    r"Vol:\s*(?P<volume>\d+(?:\.\d+)?)\s*mL\s*\|\s*"
    r"TV:\s*(?P<tv>\d+(?:\.\d+)?)\s*mL\s*\|\s*"
    r"(?P<state>[^|]+?)\s*\|\s*ALARM\s+(?P<alarm>ON|OFF)\s*\\?$",
    re.IGNORECASE,
)


def parse_hx710b_line(line: str) -> Optional[dict]:
    """Parse either a legacy HX710B frame or the current SENSOR serial line."""
    text = line.strip()
    match = _HX710B_PATTERN.fullmatch(text)
    if match:
        hx710b_raw, pot_raw = map(int, match.groups())
        return {"hx710b_raw": hx710b_raw, "pot_raw": pot_raw}

    match = _SENSOR_PATTERN.fullmatch(text)
    if not match:
        return None
    values = match.groupdict()
    return {
        "airway_pressure_kpa": float(values["pressure"]),
        "flow_rate_l_min": float(values["flow"]),
        "volume_total_ml": float(values["volume"]),
        "sensor_tidal_volume_ml": float(values["tv"]),
        "reported_source": values["source"].upper(),
        "reported_state": values["state"].strip().upper(),
        "reported_alarm": values["alarm"].upper(),
    }


def normalize_hx710b_value(raw_count: int, zero_reference: Optional[int] = None,
                          scale: Optional[float] = None, offset: float = 0.0,
                          calibrated: bool = False) -> dict:
    """Convert a raw HX710B count using an explicit calibration only.

    Without ``scale`` no pressure can be computed: the function returns
    ``pressure_cmh2o=None`` and ``calibrated=False``. It never guesses a
    conversion factor.
    """
    if calibrated and scale is not None:
        reference = zero_reference if zero_reference is not None else 0
        pressure = scale * (raw_count - reference) + offset
        return {
            "hx710b_raw": raw_count,
            "pressure_cmh2o": round(pressure, 4),
            "calibrated": True,
        }
    return {
        "hx710b_raw": raw_count,
        "pressure_cmh2o": None,
        "calibrated": False,
    }


class HardwareAdapter(BaseAdapter):
    """Adapter that reads ESP32 HX710B + potentiometer telemetry over USB Serial.

    The embedded serial reader is disabled by default. Start the backend
    without hardware attached, then either:
      * run ``bridges/hardware_bridge.py`` (recommended), or
      * set ``VI_V2_HW_SERIAL=1`` before starting the backend.
    """

    def __init__(self, port: str, baud: int = 115200,
                 backend_url: str = "http://127.0.0.1:8001",
                 source_name: str = "hardware"):
        super().__init__(backend_url, source_name)
        self.port = port
        self.baud = baud
        self.serial_conn = None
        self._read_task: Optional[asyncio.Task] = None
        self.calibration: dict[str, Any] = {
            "has_calibration": False,
            "pressure_available": False,
            "zero_reference": None,
            "calibration_points": [],
            "scale": None,
            "offset": 0.0,
            "calibration_version": "v2.0",
        }

    def set_calibration(self, state: dict) -> None:
        self.calibration = dict(state or {})

    def start(self) -> None:
        """Start the serial reading loop when explicitly enabled."""
        if os.environ.get("VI_V2_HW_SERIAL", "0") != "1":
            _LOGGER.info(
                "Embedded serial reader disabled (VI_V2_HW_SERIAL != 1). "
                "Use bridges/hardware_bridge.py or set VI_V2_HW_SERIAL=1."
            )
            self.connected = False
            return
        if self._read_task is not None:
            return
        self.running = True
        self._read_task = asyncio.get_running_loop().create_task(self._read_loop())
        _LOGGER.info("Hardware adapter starting on %s @ %s baud", self.port, self.baud)

    def stop(self) -> None:
        """Stop the serial reading loop."""
        self.running = False
        if self._read_task:
            self._read_task.cancel()
            self._read_task = None
        if self.serial_conn:
            try:
                self.serial_conn.close()
            except Exception:
                pass
            self.serial_conn = None
        self.connected = False
        _LOGGER.info("Hardware adapter stopped")

    def get_status(self) -> dict:
        return {
            "source": self.source_name,
            "port": self.port,
            "baud": self.baud,
            "enabled": os.environ.get("VI_V2_HW_SERIAL", "0") == "1",
            "connected": self.connected,
            "reading_count": self.reading_count,
            "error_count": self.error_count,
            "calibration": dict(self.calibration),
        }

    def get_calibration(self) -> dict:
        return dict(self.calibration)

    async def _read_loop(self) -> None:
        """Read serial lines without blocking the FastAPI event loop."""
        try:
            import serial  # pyserial
        except ImportError:
            _LOGGER.error("pyserial is not installed; embedded serial reader cannot start")
            self.running = False
            return

        try:
            while self.running:
                if self.serial_conn is None:
                    try:
                        self.serial_conn = await asyncio.to_thread(
                            serial.Serial, self.port, self.baud, timeout=1
                        )
                        self.connected = True
                        _LOGGER.info("Connected to ESP32 on %s", self.port)
                    except Exception as exc:
                        self.connected = False
                        self.error_count += 1
                        _LOGGER.warning("Cannot open %s: %s (retrying in 3 s)", self.port, exc)
                        await asyncio.sleep(3)
                        continue

                try:
                    raw = await asyncio.to_thread(self.serial_conn.readline)
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue

                    parsed = parse_hx710b_line(line)
                    if parsed is None:
                        _LOGGER.debug("Unrecognized serial line: %s", line)
                        continue

                    reading = self._build_reading(parsed)
                    ok = await asyncio.to_thread(self._ingest_reading, reading)
                    if ok:
                        self.reading_count += 1
                        self.last_ts = reading["timestamp"]
                        self.consecutive_missing = 0
                    else:
                        self.error_count += 1
                except serial.SerialException as exc:
                    _LOGGER.warning("Serial error: %s. Reconnecting...", exc)
                    self.connected = False
                    try:
                        self.serial_conn.close()
                    except Exception:
                        pass
                    self.serial_conn = None
                    await asyncio.sleep(3)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.error_count += 1
                    _LOGGER.warning("Read error: %s", exc)
                    await asyncio.sleep(0.1)
        finally:
            self.running = False
            self.connected = False
            if self.serial_conn:
                try:
                    self.serial_conn.close()
                except Exception:
                    pass
                self.serial_conn = None
            _LOGGER.info("Hardware read loop ended")

    def _build_reading(self, telemetry: dict) -> dict:
        """Build a V2 reading while preserving the firmware's reported units."""
        return {
            "timestamp": time.time(),
            "mode": "CPAP",
            **telemetry,
            "pressure_cmh2o": None,
            "calibrated": False,
        }

    def _ingest_reading(self, reading: dict) -> bool:
        """POST a raw reading to the V2 backend. Returns True on success."""
        try:
            url = f"{self.backend_url}/api/v2/ingest/hardware"
            payload = json.dumps({
                key: reading[key]
                for key in (
                    "timestamp", "mode", "hx710b_raw", "pot_raw", "airway_pressure_kpa",
                    "flow_rate_l_min", "volume_total_ml", "sensor_tidal_volume_ml",
                    "reported_source", "reported_state", "reported_alarm",
                )
                if key in reading
            }).encode("utf-8")
            req = urllib.request.Request(
                url, data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode() or "{}")
                return bool(body.get("accepted", True))
        except urllib.error.HTTPError as exc:
            _LOGGER.warning("Backend HTTP error: %s %s", exc.code, exc.reason)
        except Exception as exc:
            _LOGGER.warning("Hardware ingest error: %s", exc)
        return False
