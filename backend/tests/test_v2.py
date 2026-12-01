"""V2 backend automated tests.

Run from v2/backend:
    python -m unittest discover -s tests -v

The tests use an isolated temporary SQLite database. They do not touch the V1
database, the real V2 database, or any hardware.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from app.adapters.openvent_adapter import build_reading
from app.config import DetectionConfig
from app.main import create_app
from app.service import MonitorService
from app.validation import validate_reading


def make_config(db_path: str) -> DetectionConfig:
    cfg = DetectionConfig(db_path=db_path)
    cfg.baseline_readings = 10
    cfg.window_readings = 6
    cfg.min_persist_readings = 4
    cfg.trend_persist_s = 3.0
    cfg.fault_persist_s = 5.0
    cfg.recovery_s = 2.0
    cfg.z_threshold = 2.5
    cfg.stale_after_s = 5.0
    cfg.disconnect_after_s = 10.0
    cfg.synthetic_interval_s = 0.05
    return cfg


def openvent_values(peak: float = 20.0, plateau: float = 18.0, peep: float = 5.0,
                    tidal: float = 450.0, rr: float = 14.0) -> dict:
    return {
        "peak_inspiratory_pressure": peak,
        "plateau_pressure": plateau,
        "peep": peep,
        "tidal_volume": tidal,
        "respiration_rate": rr,
        "mean_airway_pressure": (peak + peep) / 2.0,
        "minute_ventilation": tidal * rr / 1000.0,
        "leak_fraction": 0.02,
        "end_tidal_co2": 38.0,
    }


class ApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "v2_test.db")
        self.cfg = make_config(self.db_path)
        self.service = MonitorService(self.cfg)
        self.app = create_app(service=self.service, background=False)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.service.db.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------------ meta
    def test_health_meta_sources(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["ok"])
        self.assertEqual(health.json()["version"], "2.0.0")

        meta = self.client.get("/api/meta").json()
        self.assertIn("POSSIBLE_FAULT", meta["states"])
        self.assertEqual(len(meta["states"]), 7)
        self.assertIn("VC-AC", meta["modes"])
        self.assertTrue(any(p["key"] == "hx710b_raw" for p in meta["parameters"]))
        self.assertFalse(meta["email_configured"])

        sources = self.client.get("/api/sources").json()
        self.assertEqual({s["source"] for s in sources}, {"hardware", "openvent"})
        hw = next(s for s in sources if s["source"] == "hardware")
        ov = next(s for s in sources if s["source"] == "openvent")
        self.assertTrue(hw["is_hardware"])
        self.assertFalse(hw["is_emulator"])
        self.assertTrue(ov["is_emulator"])
        self.assertFalse(ov["is_hardware"])
        self.assertFalse(hw["connected"])
        self.assertIn("calibration_status", hw)
        self.assertFalse(hw["calibration_status"]["pressure_available"])

    # ------------------------------------------------------------------ hardware
    def test_hardware_uncalibrated_never_reports_pressure(self) -> None:
        response = self.client.post("/api/v2/ingest/hardware",
                                    json={"hx710b_raw": 1234, "pot_raw": 2048})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["accepted"])

        rows = self.client.get("/api/readings?source=hardware").json()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["hx710b_raw"], 1234)
        self.assertEqual(row["pot_raw"], 2048)
        self.assertIsNone(row["pressure_cmh2o"])
        self.assertFalse(row["calibrated"])
        self.assertTrue(row["is_hardware"])

        status = self.client.get("/api/v2/hardware/status").json()
        self.assertFalse(status["calibration"]["pressure_available"])

    def test_calibration_honesty_and_linear_points(self) -> None:
        # Zero reference alone is not a calibration: no pressure may be reported.
        r = self.client.post("/api/v2/hardware/calibration",
                             json={"has_calibration": True, "zero_reference": 100})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["calibration"]["pressure_available"])

        t0 = time.time()
        self.client.post("/api/v2/ingest/hardware",
                         json={"hx710b_raw": 500, "pot_raw": 1000, "timestamp": t0})
        rows = self.client.get("/api/readings?source=hardware").json()
        self.assertIsNone(rows[-1]["pressure_cmh2o"])
        self.assertFalse(rows[-1]["calibrated"])

        # Two points define a real line: pressure = 0.01 * raw.
        r = self.client.post("/api/v2/hardware/calibration", json={
            "has_calibration": True,
            "calibration_points": [
                {"raw": 0, "cmh2o": 0},
                {"raw": 1000, "cmh2o": 10},
            ],
        })
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["calibration"]["pressure_available"])

        self.client.post("/api/v2/ingest/hardware",
                         json={"hx710b_raw": 500, "pot_raw": 1000, "timestamp": t0 + 1})
        rows = self.client.get("/api/readings?source=hardware").json()
        latest = rows[-1]
        self.assertTrue(latest["calibrated"])
        self.assertAlmostEqual(latest["pressure_cmh2o"], 5.0, places=3)

    def test_timestamp_validation_and_deduplication(self) -> None:
        now = time.time()
        first = self.client.post("/api/v2/ingest/hardware",
                                 json={"hx710b_raw": 10, "pot_raw": 20, "timestamp": now})
        self.assertTrue(first.json()["accepted"])

        duplicate = self.client.post("/api/v2/ingest/hardware",
                                     json={"hx710b_raw": 11, "pot_raw": 21, "timestamp": now})
        self.assertFalse(duplicate.json()["accepted"])
        self.assertEqual(duplicate.json()["reading"]["quality"], "invalid")

        future = self.client.post("/api/v2/ingest/hardware",
                                  json={"hx710b_raw": 12, "pot_raw": 22, "timestamp": now + 1000})
        self.assertFalse(future.json()["accepted"])

        rows = self.client.get("/api/readings?source=hardware").json()
        self.assertEqual(len(rows), 3)  # invalid readings are stored with quality flags
        self.assertEqual(rows[0]["quality"], "valid")
        self.assertEqual(rows[1]["quality"], "invalid")
        self.assertIn("duplicate", rows[1]["quality_notes"])
        self.assertIn("future", rows[2]["quality_notes"])

    # ------------------------------------------------------------------ openvent
    def test_openvent_state_mapping(self) -> None:
        state = {
            "isVentilationActive": True,
            "currentMode": "VC",
            "parameters": {
                "pPeak": 22.5,
                "pPlateau": 20.0,
                "peep": 5.0,
                "pMean": 12.0,
                "volumeExpired": 450,
                "measuredFrequency": 14,
                "volumeMinute": 6.3,
                "leakPercentage": 2.5,
                "etco2": 38,
            },
        }
        r = self.client.post("/api/v2/openvent/state", json=state)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["accepted"])

        rows = self.client.get("/api/readings?source=openvent").json()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["mode"], "VC-AC")
        self.assertAlmostEqual(row["peak_inspiratory_pressure"], 22.5)
        self.assertAlmostEqual(row["plateau_pressure"], 20.0)
        self.assertAlmostEqual(row["leak_fraction"], 0.025)
        self.assertAlmostEqual(row["end_tidal_co2"], 38.0)
        self.assertTrue(row["is_emulator"])

        # Not ventilating: no reading invented.
        state["isVentilationActive"] = False
        r = self.client.post("/api/v2/openvent/state", json=state)
        self.assertFalse(r.json()["accepted"])
        self.assertEqual(len(self.client.get("/api/readings?source=openvent").json()), 1)

        # High-flow is not a ventilation mode.
        state["isVentilationActive"] = True
        state["currentMode"] = "HIGH_FLOW"
        r = self.client.post("/api/v2/openvent/state", json=state)
        self.assertFalse(r.json()["accepted"])

    def test_source_independence(self) -> None:
        now = time.time()
        self.service.ingest("hardware", {"timestamp": now, "mode": "CPAP",
                                         "hx710b_raw": 100, "pot_raw": 200}, now=now)
        self.service.ingest("openvent", {"timestamp": now, "mode": "VC-AC",
                                         **openvent_values()}, now=now)

        self.service.tick(now + 11)
        states = {s["source"]: s["state"] for s in self.service.sources()}
        self.assertEqual(states["hardware"], "DATA_SOURCE_DISCONNECTED")
        self.assertEqual(states["openvent"], "DATA_SOURCE_DISCONNECTED")

        # Reconnect only the hardware pipeline.
        self.service.ingest("hardware", {"timestamp": now + 12, "mode": "CPAP",
                                         "hx710b_raw": 101, "pot_raw": 201}, now=now + 12)
        states = {s["source"]: s["state"] for s in self.service.sources()}
        self.assertNotEqual(states["hardware"], "DATA_SOURCE_DISCONNECTED")
        self.assertEqual(states["openvent"], "DATA_SOURCE_DISCONNECTED")

    # ------------------------------------------------------------------ events
    def test_anomaly_event_contains_possible_causes(self) -> None:
        t = 1000.0
        for _ in range(10):
            self.service.ingest("openvent", {"timestamp": t, "mode": "VC-AC",
                                             **openvent_values()}, now=t)
            t += 1.0

        for _ in range(15):
            self.service.ingest("openvent", {
                "timestamp": t, "mode": "VC-AC",
                **openvent_values(peak=32.0, plateau=30.0, peep=12.0),
            }, now=t)
            t += 1.0

        status = {s["source"]: s for s in self.service.sources()}
        self.assertEqual(status["openvent"]["state"], "POSSIBLE_FAULT")
        self.assertNotEqual(status["hardware"]["state"], "POSSIBLE_FAULT")

        events = self.client.get("/api/events?source=openvent").json()
        faults = [e for e in events if e["kind"] == "FAULT_TREND"]
        self.assertTrue(faults)
        event = faults[0]
        self.assertEqual(event["source"], "openvent")
        self.assertEqual(event["state"], "POSSIBLE_FAULT")
        self.assertTrue(event["possible_causes"])
        self.assertTrue(event["recommended_inspection"])
        self.assertFalse(event["explanation"]["confirmed"])
        self.assertIn("peak_inspiratory_pressure", event["evidence"]["parameters"])

        # The hardware pipeline has no fault event.
        hw_events = self.client.get("/api/events?source=hardware").json()
        self.assertFalse([e for e in hw_events if e["kind"] == "FAULT_TREND"])

    # ------------------------------------------------------------------ validation helpers
    def test_validation_raw_counts_and_timestamps(self) -> None:
        ok = validate_reading({"timestamp": 100.0, "mode": "CPAP",
                               "hx710b_raw": 1000, "pot_raw": 2048},
                              last_ts=None, max_future_skew_s=5.0, now=100.0)
        self.assertEqual(ok.quality, "valid")
        self.assertEqual(ok.values["hx710b_raw"], 1000)
        self.assertIsInstance(ok.values["hx710b_raw"], int)

        integral = validate_reading({"timestamp": 101.0, "mode": "CPAP",
                                     "hx710b_raw": 1000.0, "pot_raw": 2048},
                                    last_ts=None, max_future_skew_s=5.0, now=101.0)
        self.assertEqual(integral.quality, "valid")
        self.assertIsInstance(integral.values["hx710b_raw"], int)

        fractional = validate_reading({"timestamp": 102.0, "mode": "CPAP",
                                       "hx710b_raw": 1000.5, "pot_raw": 2048},
                                      last_ts=None, max_future_skew_s=5.0, now=102.0)
        self.assertIsNone(fractional.values["hx710b_raw"])
        self.assertTrue(any("expected integer" in n for n in fractional.notes))

        duplicate = validate_reading({"timestamp": 100.0, "mode": "CPAP",
                                      "hx710b_raw": 1000, "pot_raw": 2048},
                                     last_ts=100.0, max_future_skew_s=5.0, now=100.0)
        self.assertEqual(duplicate.quality, "invalid")

        future = validate_reading({"timestamp": 200.0, "mode": "CPAP",
                                   "hx710b_raw": 1000, "pot_raw": 2048},
                                  last_ts=None, max_future_skew_s=5.0, now=100.0)
        self.assertEqual(future.quality, "invalid")

    def test_plausibility_bounds_reject_extreme_values(self) -> None:
        result = validate_reading(
            {"timestamp": 100.0, "mode": "VC-AC",
             "peak_inspiratory_pressure": 1e9, "peep": 5.0},
            last_ts=None, max_future_skew_s=5.0, now=100.0,
        )
        self.assertEqual(result.quality, "partial")
        self.assertIsNone(result.values["peak_inspiratory_pressure"])
        self.assertEqual(result.values["peep"], 5.0)
        self.assertTrue(any("plausible range" in n for n in result.notes))

    def test_calibration_persists_across_service_restart(self) -> None:
        r = self.client.post("/api/v2/hardware/calibration", json={
            "has_calibration": True, "scale": 0.01, "zero_reference": 100,
        })
        self.assertTrue(r.json()["calibration"]["pressure_available"])

        # A zero slope is not a usable calibration.
        r = self.client.post("/api/v2/hardware/calibration", json={
            "has_calibration": True, "scale": 0.0,
        })
        self.assertFalse(r.json()["calibration"]["pressure_available"])

        # Restore a usable calibration, then verify it survives a new service.
        self.client.post("/api/v2/hardware/calibration", json={
            "has_calibration": True, "scale": 0.01, "zero_reference": 100,
        })
        self.service.db.close()
        restarted = MonitorService(self.cfg)
        try:
            cal = restarted.get_calibration("hardware")
            self.assertTrue(cal["pressure_available"])
            self.assertAlmostEqual(cal["scale"], 0.01)
            self.assertEqual(cal["zero_reference"], 100.0)
        finally:
            restarted.db.close()

    def test_openvent_build_reading_rejects_inactive_state(self) -> None:
        state = {"isVentilationActive": False, "currentMode": "VC", "parameters": {"pPeak": 20}}
        self.assertIsNone(build_reading(state, time.time()))

        state = {"isVentilationActive": True, "currentMode": "VC",
                 "parameters": {"pPeak": 20, "pPlateau": 18, "peep": 5}}
        reading = build_reading(state, 123.0)
        self.assertIsNotNone(reading)
        assert reading is not None
        self.assertEqual(reading["mode"], "VC-AC")
        self.assertEqual(reading["timestamp"], 123.0)
        self.assertNotIn("peak_inspiratory_flow", reading)


if __name__ == "__main__":
    unittest.main()
