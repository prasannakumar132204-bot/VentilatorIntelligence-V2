"""V2 FastAPI application: REST API for the VentilatorIntelligence V2 dashboard.

Run (from the v2/backend folder):
  python -m uvicorn app.main:app --host 127.0.0.1 --port 8001

This is completely isolated from the V1 backend (which runs on port 8000).
V2 uses its own database file (ventilator_intelligence_v2.db) and
independent analysis pipelines for hardware and OpenVentSim data.
"""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .adapters.hardware_adapter import HardwareAdapter
from .adapters.openvent_adapter import OpenVentAdapter, build_reading as build_openvent_reading
from .config import load_config
from .notifications import email_settings
from .parameters import MODES, PARAMETERS
from .service import MonitorService

DISCLAIMER = (
    "Educational, non-clinical simulation prototype (V2). Not clinically validated. "
    "Must not be used to monitor patients or to make clinical decisions."
)

# The same state machine used by app.analysis.engine (kept as plain strings so
# /api/meta can expose it without importing engine internals).
ALLOWED_STATES = [
    "NORMAL",
    "OBSERVING",
    "ABNORMAL_TREND",
    "POSSIBLE_FAULT",
    "INSUFFICIENT_DATA",
    "DATA_SOURCE_DISCONNECTED",
    "RECOVERING",
]

SOURCES = ("hardware", "openvent")


class AckBody(BaseModel):
    technician: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=1000)


class IngestHardwareBody(BaseModel):
    """V2 hardware bridge payload.

    Accepts legacy raw HX710B/ADC counts and the current SENSOR serial fields.
    Reported kPa remains in kPa; it is never labeled calibrated cmH2O.
    """

    hx710b_raw: Optional[int] = Field(default=None, ge=-8388608, le=8388607)
    pot_raw: Optional[int] = Field(default=None, ge=0, le=4095)
    airway_pressure_kpa: Optional[float] = Field(default=None, ge=-20, le=20)
    flow_rate_l_min: Optional[float] = Field(default=None, ge=-300, le=300)
    volume_total_ml: Optional[float] = Field(default=None, ge=0, le=100000000)
    sensor_tidal_volume_ml: Optional[float] = Field(default=None, ge=0, le=250000)
    reported_source: Optional[str] = Field(default=None, max_length=40)
    reported_state: Optional[str] = Field(default=None, max_length=80)
    reported_alarm: Optional[str] = Field(default=None, max_length=16)
    timestamp: Optional[float] = None
    mode: str = "CPAP"


class IngestOpenVentBody(BaseModel):
    """Body for V2 OpenVentSim ingestion (already-normalised readings)."""

    readings: list[dict] = Field(default_factory=list, max_length=500)


class CalibrationBody(BaseModel):
    """Hardware calibration.

    A calibrated pressure can only be computed when either:
      * ``scale`` is supplied (pressure = scale * (raw - zero_reference) + offset), or
      * at least two ``calibration_points`` are supplied (linear fit raw -> cmH2O).

    Supplying only ``zero_reference`` is stored, but is NOT enough to report a
    pressure in cmH2O. This prevents raw counts being mislabelled as pressure.
    """

    has_calibration: bool = False
    zero_reference: Optional[float] = None
    calibration_points: list[dict] = Field(default_factory=list)
    scale: Optional[float] = None
    offset: float = 0.0


def _parse_calibration_points(raw_points: list[dict]) -> list[dict]:
    points: list[dict] = []
    for i, point in enumerate(raw_points):
        if not isinstance(point, dict):
            raise HTTPException(400, f"calibration_points[{i}] must be an object")
        raw = point.get("raw", point.get("counts"))
        cmh2o = point.get("cmh2o", point.get("pressure_cmh2o"))
        if not isinstance(raw, (int, float)) or isinstance(raw, bool):
            raise HTTPException(400, f"calibration_points[{i}].raw must be numeric")
        if not isinstance(cmh2o, (int, float)) or isinstance(cmh2o, bool):
            raise HTTPException(400, f"calibration_points[{i}].cmh2o must be numeric")
        points.append({"raw": float(raw), "cmh2o": float(cmh2o)})
    return points


# Global service and adapter instances (one process, one dashboard).
_service: Optional[MonitorService] = None
_hardware_adapter: Optional[HardwareAdapter] = None
_openvent_adapter: Optional[OpenVentAdapter] = None


def create_app(service: Optional[MonitorService] = None,
               hardware_adapter: Optional[HardwareAdapter] = None,
               openvent_adapter: Optional[OpenVentAdapter] = None,
               background: bool = True) -> FastAPI:
    global _service, _hardware_adapter, _openvent_adapter

    _service = service or MonitorService(load_config())
    _hardware_adapter = hardware_adapter or HardwareAdapter(
        os.environ.get("VI_V2_HW_PORT", "COM3"),
        int(os.environ.get("VI_V2_HW_BAUD", "115200")),
        os.environ.get("VI_V2_BACKEND_URL", "http://127.0.0.1:8001"),
    )
    _openvent_adapter = openvent_adapter or OpenVentAdapter(
        emulator_url=os.environ.get("VI_V2_EMULATOR_URL", "http://localhost:3000"),
        backend_url=os.environ.get("VI_V2_BACKEND_URL", "http://127.0.0.1:8001"),
        poll_interval=float(os.environ.get("VI_V2_POLL_INTERVAL", "1.0")),
    )

    svc = _service
    hw_adapter = _hardware_adapter
    ov_adapter = _openvent_adapter

    # The service exposes adapter status in /api/sources.
    svc.adapters["hardware"] = hw_adapter
    svc.adapters["openvent"] = ov_adapter
    hw_adapter.set_calibration(svc.get_calibration("hardware"))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if background:
            svc.start_background()
            hw_adapter.start()
            ov_adapter.start()
        try:
            yield
        finally:
            await svc.stop_background()
            hw_adapter.stop()
            ov_adapter.stop()

    app = FastAPI(
        title="VentilatorIntelligence V2",
        version=__version__,
        description=DISCLAIMER,
        lifespan=lifespan,
    )
    app.state.service = svc
    app.state.hw_adapter = hw_adapter
    app.state.ov_adapter = ov_adapter
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5174", "http://127.0.0.1:5174"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------- meta
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__, "disclaimer": DISCLAIMER, "v2": True}

    @app.get("/api/meta")
    def meta() -> dict:
        return {
            "disclaimer": DISCLAIMER,
            "states": list(ALLOWED_STATES),
            "modes": MODES,
            "parameters": [
                {
                    "key": p.key,
                    "label": p.label,
                    "unit": p.unit,
                    "min_abs_delta": p.min_abs_delta,
                    "group": p.group,
                }
                for p in PARAMETERS.values()
            ],
            "config": svc.cfg.to_dict(),
            "email_configured": email_settings() is not None,
        }

    # ------------------------------------------------------------- sources / status
    @app.get("/api/sources")
    def sources() -> list[dict]:
        return svc.sources()

    @app.get("/api/readings")
    def readings(source: str = "hardware", limit: int = Query(300, ge=1, le=5000),
                 since_ts: Optional[float] = None) -> list[dict]:
        """Get readings for one source.

        V2 supports two sources:
        - "hardware": HX710B + potentiometer from the ESP32
        - "openvent": OpenVentSim emulator parameters
        """
        if source not in SOURCES:
            raise HTTPException(400, f"unknown source '{source}'; expected one of {list(SOURCES)}")
        return svc.db.get_readings(source=source, since_ts=since_ts, limit=limit)

    @app.get("/api/state-log")
    def state_log(source: Optional[str] = None, limit: int = 200) -> list[dict]:
        return svc.db.get_state_log(source, limit)

    # ------------------------------------------------------------- events
    @app.get("/api/events")
    def events(source: Optional[str] = None, active_only: bool = False, limit: int = 200) -> list[dict]:
        return svc.get_events(source=source, active_only=active_only, limit=limit)

    @app.get("/api/events/{event_id}")
    def event(event_id: int) -> dict:
        ev = svc.get_event(event_id)
        if not ev:
            raise HTTPException(404, "event not found")
        return ev

    @app.get("/api/events/{event_id}/readings")
    def event_readings(event_id: int) -> list[dict]:
        """The stored readings an event's evidence refers to (same rows the graphs plot)."""
        ev = svc.get_event(event_id)
        if not ev:
            raise HTTPException(404, "event not found")
        first = ev.get("first_reading_id")
        last = ev.get("last_reading_id")
        if first is None or last is None:
            return []
        return svc.db.get_readings(source=ev["source"], first_id=first, last_id=last, limit=5000)

    @app.post("/api/events/{event_id}/ack")
    def acknowledge(event_id: int, body: AckBody) -> dict:
        if not svc.db.get_event(event_id):
            raise HTTPException(404, "event not found")
        if not svc.db.acknowledge_event(event_id, body.technician.strip(), body.note.strip()):
            raise HTTPException(409, "event already acknowledged")
        return svc.db.get_event(event_id)

    @app.get("/api/notifications")
    def notifications(since_id: int = 0, limit: int = 100) -> list[dict]:
        return svc.get_notifications(since_id=since_id, limit=limit)

    # ------------------------------------------------------------- hardware ingest
    @app.post("/api/v2/ingest/hardware")
    def ingest_hardware(body: IngestHardwareBody) -> dict:
        """Ingest V2 hardware telemetry (raw HX710B + potentiometer counts).

        The backend applies the configured calibration. Without a usable
        calibration the reading is stored with ``pressure_cmh2o=None`` and
        ``calibrated=False``; raw counts are never presented as cmH2O.
        """
        try:
            reading = {
                "timestamp": body.timestamp if body.timestamp is not None else time.time(),
                "mode": body.mode,
                "hx710b_raw": body.hx710b_raw,
                "pot_raw": body.pot_raw,
                "airway_pressure_kpa": body.airway_pressure_kpa,
                "flow_rate_l_min": body.flow_rate_l_min,
                "volume_total_ml": body.volume_total_ml,
                "sensor_tidal_volume_ml": body.sensor_tidal_volume_ml,
                "reported_source": body.reported_source,
                "reported_state": body.reported_state,
                "reported_alarm": body.reported_alarm,
                "pressure_cmh2o": None,
                "calibrated": False,
            }
            has_measurement = any(
                reading.get(key) is not None
                for key in (
                    "hx710b_raw", "pot_raw", "airway_pressure_kpa", "flow_rate_l_min",
                    "volume_total_ml", "sensor_tidal_volume_ml",
                )
            )
            if not has_measurement:
                raise HTTPException(422, "hardware frame contains no numeric measurement")
            result = svc.ingest("hardware", reading)
            return {
                "accepted": result["quality"] != "invalid",
                "reading": result,
                "calibration": svc.get_calibration("hardware"),
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/v2/hardware/status")
    def hardware_status() -> dict:
        """Get V2 hardware adapter and calibration status."""
        status = _hardware_adapter.get_status() if _hardware_adapter else {
            "source": "hardware", "connected": False, "reading_count": 0, "error_count": 0,
        }
        status["calibration"] = svc.get_calibration("hardware")
        return status

    @app.get("/api/v2/hardware/calibration")
    def get_hardware_calibration() -> dict:
        return svc.get_calibration("hardware")

    @app.post("/api/v2/hardware/calibration")
    def set_calibration(body: CalibrationBody) -> dict:
        """Configure the hardware raw-count -> cmH2O calibration.

        Raw counts alone are never converted to pressure. A usable calibration
        needs ``scale`` or at least two calibration points.
        """
        points = _parse_calibration_points(body.calibration_points)
        svc.set_calibration(
            "hardware",
            body.has_calibration,
            zero_reference=body.zero_reference,
            calibration_points=points,
            scale=body.scale,
            offset=body.offset,
        )
        if _hardware_adapter:
            _hardware_adapter.set_calibration(svc.get_calibration("hardware"))
        return {
            "status": "ok",
            "source": "hardware",
            "calibration": svc.get_calibration("hardware"),
        }

    # ------------------------------------------------------------- openvent ingest
    @app.post("/api/v2/ingest/openvent")
    def ingest_openvent(body: IngestOpenVentBody) -> dict:
        """Ingest normalised OpenVentSim readings."""
        try:
            results = [svc.ingest("openvent", reading) for reading in body.readings]
            return {"accepted": sum(1 for r in results if r["quality"] != "invalid"),
                    "results": results}
        except Exception as exc:
            raise HTTPException(400, str(exc))

    @app.post("/api/v2/openvent/state")
    def ingest_emulator_state(body: dict) -> dict:
        """Ingest one raw OpenVentSim ``/api/state`` snapshot.

        The snapshot is transformed with the same mapping the built-in polling
        adapter uses. If the emulator is not ventilating, the snapshot is
        ignored (no readings are invented).
        """
        try:
            reading = build_openvent_reading(body, time.time())
            if reading is None:
                return {
                    "accepted": False,
                    "reason": "emulator is not actively ventilating or the snapshot is incomplete",
                }
            result = svc.ingest("openvent", reading)
            return {"accepted": result["quality"] != "invalid", "reading": result}
        except Exception as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/v2/openvent/status")
    def openvent_status() -> dict:
        """Get V2 OpenVentSim adapter and calibration status."""
        status = _openvent_adapter.get_status() if _openvent_adapter else {
            "source": "openvent", "connected": False, "reading_count": 0, "error_count": 0,
        }
        status["calibration"] = svc.get_calibration("openvent")
        return status

    @app.post("/api/v2/openvent/calibration")
    def set_openvent_calibration(body: dict) -> dict:
        """Record that OpenVentSim values are simulation-derived.

        Emulator values are produced by the simulation model; they are not
        physical measurements. They are therefore marked as
        ``has_calibration=True`` with ``basis='simulation'``.
        """
        svc.set_calibration("openvent", True)
        return {
            "status": "ok",
            "source": "openvent",
            "calibration": svc.get_calibration("openvent"),
            "note": "Emulator values are simulation-derived and are not physical measurements.",
        }

    # ------------------------------------------------------------- built frontend (optional)
    dist = Path(os.environ.get(
        "VI_V2_FRONTEND_DIST",
        Path(__file__).resolve().parents[2] / "frontend" / "dist",
    ))
    if dist.is_dir() and (dist / "index.html").exists():
        assets = dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(dist / "index.html")

        favicon = dist / "favicon.svg"
        if favicon.exists():
            @app.get("/favicon.svg")
            def favicon_file() -> FileResponse:
                return FileResponse(favicon)

    return app


# Create the app instance used by `uvicorn app.main:app`.
app = create_app()
