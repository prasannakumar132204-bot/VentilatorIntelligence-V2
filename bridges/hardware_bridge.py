#!/usr/bin/env python3
"""Standalone ESP32/HX710B serial bridge for VentilatorIntelligence V2.

Reads either legacy raw-count frames:

    HX710B_RAW=123456,POT_RAW=2048

or the current ventilator SENSOR line:

    Src:SENSOR | P:0.295 kPa | Flow: 34.4 L/min | Vol: 5551 mL | TV: 135 mL | NORMAL | ALARM OFF

from USB serial and forwards the received measurements/status to the V2 hardware
ingest endpoint. Reported kPa and mL values retain their original units.

Examples (PowerShell, from v2/backend):
  python ..\\bridges\\hardware_bridge.py --list-ports
  python ..\\bridges\\hardware_bridge.py --port COM5 --baud 115200
  "HX710B_RAW=1000,POT_RAW=2048" | python ..\\bridges\\hardware_bridge.py --stdin --once
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Iterable, Optional

_LOG = logging.getLogger("v2.hardware_bridge")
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


def parse_line(line: str) -> Optional[dict]:
    text = line.strip()
    raw_match = _HX710B_PATTERN.fullmatch(text)
    if raw_match:
        hx710b_raw, pot_raw = map(int, raw_match.groups())
        return {"hx710b_raw": hx710b_raw, "pot_raw": pot_raw}

    sensor_match = _SENSOR_PATTERN.fullmatch(text)
    if not sensor_match:
        return None
    values = sensor_match.groupdict()
    return {
        "airway_pressure_kpa": float(values["pressure"]),
        "flow_rate_l_min": float(values["flow"]),
        "volume_total_ml": float(values["volume"]),
        "sensor_tidal_volume_ml": float(values["tv"]),
        "reported_source": values["source"].upper(),
        "reported_state": values["state"].strip().upper(),
        "reported_alarm": values["alarm"].upper(),
    }


def post_reading(backend: str, reading: dict, mode: str, timeout: float = 5.0) -> bool:
    body = {"timestamp": time.time(), "mode": mode, **reading}
    url = f"{backend.rstrip('/')}/api/v2/ingest/hardware"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        accepted = bool(payload.get("accepted", False))
        if not accepted:
            _LOG.warning("Backend rejected reading: %s", payload)
        return accepted
    except urllib.error.HTTPError as exc:
        _LOG.error("Backend HTTP %s: %s", exc.code, exc.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        _LOG.error("Cannot reach backend %s: %s", backend, exc)
    return False


def stdin_lines() -> Iterable[str]:
    for line in sys.stdin:
        yield line


def serial_lines(port: str, baud: int) -> Iterable[str]:
    import serial  # pyserial

    while True:
        try:
            with serial.Serial(port, baud, timeout=1) as conn:
                _LOG.info("Connected to %s @ %s baud", port, baud)
                while True:
                    raw = conn.readline()
                    if not raw:
                        continue
                    yield raw.decode("utf-8", errors="replace")
        except serial.SerialException as exc:
            _LOG.warning("Serial error on %s: %s (retrying in 3 s)", port, exc)
            time.sleep(3)
        except KeyboardInterrupt:
            return


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="V2 ESP32/HX710B serial bridge")
    parser.add_argument("--port", default=os.environ.get("VI_V2_HW_PORT", "COM3"),
                        help="serial port (default: env VI_V2_HW_PORT or COM3)")
    parser.add_argument("--baud", type=int, default=int(os.environ.get("VI_V2_HW_BAUD", "115200")),
                        help="serial baud rate (default 115200)")
    parser.add_argument("--backend", default=os.environ.get("VI_V2_BACKEND_URL", "http://127.0.0.1:8001"),
                        help="V2 backend base URL")
    parser.add_argument("--mode", default="CPAP", choices=["VC-AC", "PC-AC", "CPAP"],
                        help="ventilation mode label for hardware readings")
    parser.add_argument("--stdin", action="store_true",
                        help="read telemetry lines from stdin instead of a serial port")
    parser.add_argument("--once", action="store_true",
                        help="forward a single reading then exit (useful with --stdin)")
    parser.add_argument("--list-ports", action="store_true", help="list serial ports and exit")
    parser.add_argument("--verbose", action="store_true", help="enable debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    if args.list_ports:
        try:
            from serial.tools import list_ports
        except ImportError:
            print("pyserial is not installed. Install it with: pip install pyserial")
            return 2
        ports = list(list_ports.comports())
        if not ports:
            print("No serial ports found.")
        for p in ports:
            print(f"{p.device}\t{p.description}")
        return 0

    if not args.stdin:
        _LOG.info("Hardware bridge starting on %s @ %s baud", args.port, args.baud)
    lines = stdin_lines() if args.stdin else serial_lines(args.port, args.baud)
    forwarded = 0
    rejected = 0
    try:
        for line in lines:
            if not line.strip():
                continue
            parsed = parse_line(line)
            if parsed is None:
                _LOG.debug("Ignoring unrecognized line: %s", line.strip())
                continue
            if post_reading(args.backend, parsed, args.mode):
                forwarded += 1
                if forwarded == 1 or forwarded % 50 == 0:
                    _LOG.info("Forwarded %s readings (%s rejected)", forwarded, rejected)
            else:
                rejected += 1
            if args.once:
                break
    except KeyboardInterrupt:
        _LOG.info("Interrupted")
    finally:
        _LOG.info("Stopped: %s readings forwarded, %s rejected", forwarded, rejected)
    return 0 if rejected == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
