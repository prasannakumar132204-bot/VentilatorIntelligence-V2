"""Trend-analysis engine and alert state machine (one instance per data source) - V2.

Pipeline for every incoming reading (V2 version with separate handling for
hardware and emulator sources, independent analysis windows, and structured
event generation with possible-cause explanations).

Pipeline for every incoming reading:
  1. validate  -> store (always, even invalid) with quality flags
  2. mode change? -> close session, reset baseline, re-establish
  3. baseline not ready -> collect (INSUFFICIENT DATA)
  4. score each parameter against the baseline (robust z-score + minimum absolute change)
  5. rolling window: a parameter is persistently abnormal only when most readings in the
     window deviate in the SAME direction; a single spike can never do this
  6. persistence time (reading timestamps) decides ABNORMAL TREND / POSSIBLE FAULT
  7. recovery uses a tighter band (hysteresis) and must hold for `recovery_s`

States: NORMAL, OBSERVING, ABNORMAL_TREND, POSSIBLE_FAULT, INSUFFICIENT_DATA,
DATA_SOURCE_DISCONNECTED, RECOVERING.

V2 Features:
 - Per-source independent analysis windows (hardware vs emulator)
 - Structured event generation with possible technical explanations
 - Calibration status tracking (raw vs calibrated)
 - Configurable anomaly detection with labeled possible causes
"""

from __future__ import annotations

import math
import statistics
import time
from collections import deque
from typing import Any, Callable, Optional

from ..config import DetectionConfig
from ..db import Database
from ..parameters import NON_ANALYZED_PARAMETER_KEYS, PARAMETERS
from ..validation import validate_reading
from .differentiation import differentiate


NORMAL = "NORMAL"
OBSERVING = "OBSERVING"
ABNORMAL_TREND = "ABNORMAL_TREND"
POSSIBLE_FAULT = "POSSIBLE_FAULT"
INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
DISCONNECTED = "DATA_SOURCE_DISCONNECTED"
RECOVERING = "RECOVERING"
ALL_STATES = [NORMAL, OBSERVING, ABNORMAL_TREND, POSSIBLE_FAULT, INSUFFICIENT_DATA, DISCONNECTED, RECOVERING]
ALERT_STATES = {ABNORMAL_TREND, POSSIBLE_FAULT}


class StreamAnalyzer:
    def __init__(self, source: str, is_synthetic: bool, cfg: DetectionConfig, db: Database,
                 notifier: Optional[Any] = None):
        self.source = source
        self.is_synthetic = is_synthetic
        self.cfg = cfg
        self.db = db
        self.notifier = notifier
        self.state = DISCONNECTED
        self.state_reason = "No data received yet"
        self.mode: Optional[str] = None
        self.session_id: Optional[int] = None
        self.baseline: Optional[dict[str, dict]] = None
        self._baseline_buffer: list[dict] = []
        self.window: deque = deque(maxlen=cfg.window_readings)
        self.quality_window: deque = deque(maxlen=cfg.window_readings)
        self.onset: dict[str, Optional[dict]] = {}
        self.recovery_start_ts: Optional[float] = None
        self.active_event_id: Optional[int] = None
        self.active_event_level: Optional[str] = None
        self.disconnect_event_id: Optional[int] = None
        self.last_ts: Optional[float] = None
        self.last_received_wall: Optional[float] = None
        self.last_reading_id: Optional[int] = None
        self.param_status: dict[str, dict] = {}
        # Calibration tracking per source
        self.calibration_status: dict[str, dict] = {
            "has_calibration": False,
            "zero_reference": None,
            "calibration_points": [],
            "calibration_version": "v2.0",
        }

    # ================================================================ public API
    def process(self, raw: dict, injected_fault: Optional[str] = None, now: Optional[float] = None) -> dict:
        now = time.time() if now is None else now
        v = validate_reading(raw, self.last_ts, self.cfg.max_future_skew_s, now)

        if v.mode and self.mode and v.mode != self.mode:
            self._mode_change(v.mode, v.timestamp or now)
        if v.mode and self.session_id is None:
            self.mode = v.mode
            self.session_id = self.db.create_session(self.source, self.is_synthetic, v.mode, v.timestamp or now)

        rid = self.db.insert_reading(
            self.source, self.is_synthetic, self.session_id, v.mode, v.timestamp,
            v.values, v.quality, v.notes, injected_fault,
            calibrated=raw.get("calibrated"),
            reported_source=raw.get("reported_source"),
            reported_state=raw.get("reported_state"),
            reported_alarm=raw.get("reported_alarm"),
        )
        self.last_reading_id = rid
        self.last_received_wall = now
        if self.state == DISCONNECTED:
            if self.disconnect_event_id is not None:
                self._close_disconnect_event(v.timestamp or now)
            else:
                self._transition(INSUFFICIENT_DATA, "Receiving data", rid, v.timestamp or now)
        self.quality_window.append(v.quality != "invalid")

        if v.quality == "invalid":
            self._evaluate_quality_only(rid, v.timestamp or now, "; ".join(v.notes))
            return self._result(rid, v)

        self.last_ts = v.timestamp
        ts = float(v.timestamp)

        if self.baseline is None:
            self._baseline_buffer.append({"id": rid, "ts": ts, "values": v.values})
            n = len(self._baseline_buffer)
            if n >= self.cfg.baseline_readings:
                self._establish_baseline(ts)
            else:
                reported_fault = self._reported_hardware_fault(raw)
                if reported_fault:
                    self.param_status = self._param_status(ts)
                    reason = f"Ventilator-reported possible fault: {reported_fault}"
                    self._transition(POSSIBLE_FAULT, reason, rid, ts)
                    self._upsert_fault_event(POSSIBLE_FAULT, rid, ts, ts)
                elif self.active_event_id is not None:
                    self._transition(
                        RECOVERING,
                        "Ventilator report cleared; collecting baseline data to verify recovery",
                        rid,
                        ts,
                    )
                    self._refresh_event_evidence(rid, ts)
                else:
                    self._transition(
                        INSUFFICIENT_DATA,
                        f"Establishing baseline for {self.mode}: {n}/{self.cfg.baseline_readings} valid readings",
                        rid,
                        ts,
                    )
                return self._result(rid, v)
        else:
            entry = self._score(rid, ts, v.values)
            self.window.append(entry)
            if entry["abnormal"]:
                self.db.set_reading_abnormal(rid, entry["abnormal"])

        self._decide(rid, ts)
        return self._result(rid, v)

    def tick(self, now: Optional[float] = None, adapter_connected: Optional[bool] = None) -> str:
        """Called periodically (and by tests) to detect stale / disconnected sources."""
        now = time.time() if now is None else now
        if adapter_connected is False and self.state != DISCONNECTED:
            self._disconnect(now, "Data source reported disconnected")
            return self.state
        if self.last_received_wall is None:
            return self.state
        age = now - self.last_received_wall
        if age >= self.cfg.disconnect_after_s and self.state != DISCONNECTED:
            self._disconnect(now, f"No readings for {age:.0f} s (limit {self.cfg.disconnect_after_s:.0f} s)")
        elif self.cfg.stale_after_s <= age < self.cfg.disconnect_after_s and self.state not in (DISCONNECTED, INSUFFICIENT_DATA):
            self._transition(INSUFFICIENT_DATA, f"Data stale: last reading {age:.0f} s ago", self.last_reading_id,
                             self.last_ts or now)
        return self.state

    def status(self) -> dict:
        return {
            "source": self.source,
            "is_synthetic": self.is_synthetic,
            "is_hardware": self.source == "hardware",
            "is_emulator": self.source == "openvent",
            "state": self.state,
            "state_reason": self.state_reason,
            "mode": self.mode,
            "session_id": self.session_id,
            "baseline": self.baseline,
            "baseline_progress": None if self.baseline else len(self._baseline_buffer),
            "baseline_required": self.cfg.baseline_readings,
            "param_status": self.param_status,
            "active_event_id": self.active_event_id,
            "last_reading_ts": self.last_ts,
            "last_received_wall": self.last_received_wall,
            "last_reading_id": self.last_reading_id,
            "calibration_status": self.calibration_status,
        }

    # ================================================================ baseline
    def _establish_baseline(self, ts: float) -> None:
        baseline: dict[str, dict] = {}
        needed = max(3, int(0.8 * len(self._baseline_buffer)))
        for key, pdef in PARAMETERS.items():
            if key in NON_ANALYZED_PARAMETER_KEYS:
                continue
            vals = [b["values"][key] for b in self._baseline_buffer if b["values"].get(key) is not None]
            if len(vals) < needed:
                continue
            med = statistics.median(vals)
            mad = statistics.median([abs(x - med) for x in vals])
            sigma = max(1.4826 * mad, pdef.min_abs_delta / 4.0)
            baseline[key] = {"median": med, "mad": mad, "sigma": sigma, "n": len(vals)}
        self.baseline = baseline
        self.db.set_baseline(self.session_id, baseline, ts)
        # seed the rolling window with the baseline readings so analysis continues seamlessly
        for b in self._baseline_buffer[-self.cfg.window_readings:]:
            self.window.append(self._score(b["id"], b["ts"], b["values"]))
        self._baseline_buffer = []
        self.db.log_state(self.source, self.is_synthetic, self.session_id, ts, self.state, self.state,
                          f"Baseline established for {self.mode} ({len(baseline)} parameters)", self.last_reading_id)

    # ================================================================ scoring
    def _score(self, rid: int, ts: float, values: dict) -> dict:
        abnormal: dict[str, dict] = {}
        devs: dict[str, dict] = {}
        for key, pdef in PARAMETERS.items():
            if key in NON_ANALYZED_PARAMETER_KEYS:
                continue
            x = values.get(key)
            if x is None:
                continue
            dev = x - self.baseline[key]["median"] if self.baseline and key in self.baseline else 0
            sigma = self.baseline[key]["sigma"] if self.baseline and key in self.baseline else 1.0
            z = dev / sigma if sigma != 0 else 0
            thr = pdef.min_abs_delta
            devs[key] = {"dev": dev, "z": z}
            if abs(dev) >= thr and abs(z) >= self.cfg.z_threshold:
                abnormal[key] = {"direction": "up" if dev > 0 else "down", "deviation": round(dev, 3),
                                 "z": round(z, 2)}
        return {"id": rid, "ts": ts, "values": values, "abnormal": abnormal, "devs": devs}

    def _in_recovery_band(self, entry: dict) -> bool:
        f = self.cfg.recovery_band_factor
        for key, d in entry["devs"].items():
            if abs(d["dev"]) >= f * PARAMETERS[key].min_abs_delta and abs(d["z"]) >= f * self.cfg.z_threshold:
                return False
        return True

    def _param_status(self, latest_ts: float) -> dict[str, dict]:
        out: dict[str, dict] = {}
        entries = list(self.window)
        for key, b in (self.baseline or {}).items():
            avail = [e for e in entries if e["values"].get(key) is not None]
            st: dict[str, Any] = {"available": len(avail) >= max(1, len(entries) // 2), "persistent": False,
                                  "direction": None, "baseline": b["median"], "current": None,
                                  "deviation": None, "duration_s": 0.0, "onset_ts": None}
            if avail:
                recent = [e["values"][key] for e in avail[-6:]]
                st["current"] = statistics.median(recent)
                st["deviation"] = st["current"] - b["median"]
            if st["available"] and len(avail) >= self.cfg.min_persist_readings:
                need = max(self.cfg.min_persist_readings, math.ceil(self.cfg.min_abnormal_fraction * len(avail)))
                for direction in ("up", "down"):
                    hits = [e for e in avail if e["abnormal"].get(key, {}).get("direction") == direction]
                    if len(hits) >= need:
                        st["persistent"] = True
                        st["direction"] = direction
                        prev = self.onset.get(key)
                        if not prev or prev["direction"] != direction:
                            self.onset[key] = {"ts": hits[0]["ts"], "id": hits[0]["id"], "direction": direction}
                        st["onset_ts"] = self.onset[key]["ts"]
                        st["onset_reading_id"] = self.onset[key]["id"]
                        st["duration_s"] = latest_ts - self.onset[key]["ts"]
                        break
            if not st["persistent"]:
                self.onset[key] = None
            if not st["available"]:
                st["persistent"] = False
            out[key] = st
        # parameters with no baseline (never reported) are explicitly marked unavailable
        for key in PARAMETERS:
            out.setdefault(key, {"available": False, "persistent": False, "direction": None})
        return out

    # ================================================================ state machine
    @staticmethod
    def _reported_hardware_fault(reading: dict) -> Optional[str]:
        """Summarize an abnormal state or active alarm reported by hardware."""
        state = str(reading.get("reported_state") or "").strip()
        alarm = str(reading.get("reported_alarm") or "").strip().upper()
        abnormal_state = state and state.upper() not in {"NORMAL", "OK", "IDLE"}
        alarm_on = alarm in {"ON", "ACTIVE", "TRUE", "1"}
        if not abnormal_state and not alarm_on:
            return None
        parts = []
        if abnormal_state:
            parts.append(state)
        if alarm_on:
            parts.append("ALARM ON")
        return " / ".join(parts) or "ALARM ON"

    def _decide(self, rid: int, ts: float) -> None:
        self.param_status = self._param_status(ts)

        valid_frac = sum(self.quality_window) / len(self.quality_window)
        if len(self.quality_window) >= self.cfg.min_persist_readings and valid_frac < self.cfg.min_valid_fraction:
            self._transition(INSUFFICIENT_DATA,
                             f"Only {valid_frac:.0%} of recent readings were valid (minimum {self.cfg.min_valid_fraction:.0%})",
                             rid, ts)
            return
        if len(self.window) < self.cfg.min_persist_readings:
            self._transition(INSUFFICIENT_DATA,
                             f"Refilling analysis window ({len(self.window)}/{self.cfg.min_persist_readings} readings)",
                             rid, ts)
            return

        if self.source == "hardware":
            latest_reading = self.db.get_reading(rid) or {}
            reported_fault = self._reported_hardware_fault(latest_reading)
            if reported_fault:
                self.recovery_start_ts = None
                reason = f"Ventilator-reported possible fault: {reported_fault}"
                self._transition(POSSIBLE_FAULT, reason, rid, ts)
                self._upsert_fault_event(POSSIBLE_FAULT, rid, ts, ts)
                return

        trend = {k: s for k, s in self.param_status.items()
                 if s["persistent"] and s["duration_s"] >= self.cfg.trend_persist_s}
        if trend:
            self.recovery_start_ts = None
            earliest = min(s["onset_ts"] for s in trend.values())
            longest = ts - earliest
            if len(trend) >= 2 and longest >= self.cfg.fault_persist_s:
                new_state = POSSIBLE_FAULT
                reason = (f"{len(trend)} related parameters persistently abnormal for {longest:.0f} s: "
                          + ", ".join(PARAMETERS[k].label for k in trend))
            else:
                new_state = ABNORMAL_TREND
                reason = (f"Persistent abnormal trend for {longest:.0f} s: "
                          + ", ".join(PARAMETERS[k].label for k in trend))
            self._transition(new_state, reason, rid, ts)
            self._upsert_fault_event(new_state, rid, ts, earliest)
            return

        if self.active_event_id is not None:
            latest = self.window[-1]
            if self._in_recovery_band(latest):
                if self.recovery_start_ts is None:
                    self.recovery_start_ts = ts
                held = ts - self.recovery_start_ts
                if held >= self.cfg.recovery_s:
                    self._close_fault_event(ts, rid, held)
                    self._transition(NORMAL, f"Recovered: values within recovery band for {held:.0f} s", rid, ts)
                    return
                self._transition(RECOVERING, f"Values back within recovery band for {held:.0f}/{self.cfg.recovery_s:.0f} s",
                                 rid, ts)
            else:
                self.recovery_start_ts = None
                self._transition(RECOVERING, "Abnormality no longer persistent, values not yet back in recovery band",
                                 rid, ts)
            self._refresh_event_evidence(rid, ts)
            return

        flagged = sorted({k for e in self.window for k in e["abnormal"]})
        if flagged:
            self._transition(OBSERVING, "Isolated/non-persistent deviations in: "
                             + ", ".join(PARAMETERS[k].label for k in flagged), rid, ts)
        else:
            self._transition(NORMAL, "All parameters within baseline limits", rid, ts)

    def _evaluate_quality_only(self, rid: int, ts: float, notes: str) -> None:
        if self.state == DISCONNECTED:
            return
        valid_frac = sum(self.quality_window) / len(self.quality_window)
        if (len(self.quality_window) >= self.cfg.min_persist_readings and valid_frac < self.cfg.min_valid_fraction) \
                or self.baseline is None:
            self._transition(INSUFFICIENT_DATA, f"Invalid reading rejected ({notes}); valid share {valid_frac:.0%}",
                             rid, ts)

    def _transition(self, new_state: str, reason: str, rid: Optional[int], ts: float) -> None:
        self.state_reason = reason
        if new_state == self.state:
            return
        self.db.log_state(self.source, self.is_synthetic, self.session_id, ts, self.state, new_state, reason, rid)
        self.state = new_state

    # ================================================================ events
    def _evidence(self, rid: int, ts: float, onset_ts: float) -> tuple[dict, dict]:
        affected = {k: s for k, s in self.param_status.items() if s.get("persistent")}
        window_ids = [e["id"] for e in self.window]
        evidence = {
            "onset_ts": onset_ts,
            "latest_ts": ts,
            "persistence_s": round(ts - onset_ts, 1),
            "mode": self.mode,
            "data_source": self.source,
            "is_synthetic": self.is_synthetic,
            "window_reading_ids": window_ids,
            "current_basis": "median of the most recent (up to 6) stored readings in the analysis window",
            "parameters": {
                k: {
                    "label": PARAMETERS[k].label, "unit": PARAMETERS[k].unit,
                    "baseline_median": s["baseline"], "current_median": s["current"],
                    "deviation": s["deviation"], "direction": s["direction"],
                    "onset_ts": s["onset_ts"], "onset_reading_id": s.get("onset_reading_id"),
                    "duration_s": round(s["duration_s"], 1),
                } for k, s in affected.items()
            },
        }
        latest_reading = self.db.get_reading(rid) or {}
        if self.source == "hardware":
            evidence["ventilator_report"] = {
                "source": latest_reading.get("reported_source"),
                "state": latest_reading.get("reported_state"),
                "alarm": latest_reading.get("reported_alarm"),
            }
            report_reason = self._reported_hardware_fault(latest_reading)
            if report_reason:
                evidence["reported_fault"] = {
                    "reason": report_reason,
                    "state": latest_reading.get("reported_state"),
                    "alarm": latest_reading.get("reported_alarm"),
                }
            elif self.active_event_id is not None:
                prior_event = self.db.get_event(self.active_event_id) or {}
                prior_fault = (prior_event.get("evidence") or {}).get("reported_fault")
                if isinstance(prior_fault, dict):
                    evidence["reported_fault"] = prior_fault

        n_base = max((b["n"] for b in (self.baseline or {}).values()), default=0)
        explanation = differentiate(self.mode or "", self.param_status, ts - onset_ts,
                                    self.source, self.is_synthetic, n_base)
        return evidence, explanation

    def _upsert_fault_event(self, state: str, rid: int, ts: float, onset_ts: float) -> None:
        evidence, explanation = self._evidence(rid, ts, onset_ts)
        first_id = min(
            (s.get("onset_reading_id") or rid for s in self.param_status.values() if s.get("persistent")),
            default=rid,
        )
        # Generate possible-cause explanation labeled as such.
        cause_title, possible_causes, recommended_inspection = self._generate_possible_causes(
            state, explanation, evidence
        )
        title = cause_title
        reported_fault = evidence.get("reported_fault")
        if isinstance(reported_fault, dict) and reported_fault.get("reason"):
            title = f"Possible fault — {reported_fault['reason']} reported by ventilator"
        if self.active_event_id is None:
            self.active_event_id = self.db.create_event(
                source=self.source, is_synthetic=self.is_synthetic, session_id=self.session_id, kind="FAULT_TREND",
                state=state, status="ACTIVE", title=title, onset_ts=onset_ts, first_reading_id=first_id,
                last_reading_id=rid, evidence=evidence, explanation=explanation,
                possible_causes=possible_causes, recommended_inspection=recommended_inspection)
            self.active_event_level = None
        else:
            event = self.db.get_event(self.active_event_id)
            # event keeps its highest severity; it is never downgraded while open
            keep = POSSIBLE_FAULT if POSSIBLE_FAULT in (state, event["state"]) else state
            if keep != state and not (
                isinstance(reported_fault, dict) and reported_fault.get("reason")
            ):
                title = event["title"]
            self.db.update_event(self.active_event_id, state=keep, status="ACTIVE", title=title,
                                 last_reading_id=rid, end_ts=None, evidence=evidence, explanation=explanation,
                                 possible_causes=possible_causes,
                                 recommended_inspection=recommended_inspection,
                                 first_reading_id=min(first_id, event["first_reading_id"] or first_id),
                                 onset_ts=min(onset_ts, event["onset_ts"] or onset_ts))
            state = keep
        self._maybe_notify_fault(state, explanation, evidence)

    def _generate_possible_causes(self, state: str, explanation: dict, evidence: dict) -> tuple[str, str, str]:
        """Generate labeled possible technical reasons for a detected change.
        
        Returns: (title, possible_causes_text, recommended_inspection_text)
        All labels are POSSIBLE CAUSES, never confirmed faults.
        """
        mode = self.mode or ""
        affected = {k: s for k, s in self.param_status.items() if s.get("persistent")}
        
        possible_causes_parts = []
        recommended_inspection_parts = []
        
        reported_fault = evidence.get("reported_fault")
        if isinstance(reported_fault, dict) and reported_fault.get("reason"):
            possible_causes_parts.append(
                f"Ventilator-reported condition: {reported_fault['reason']} (reported by the hardware feed)"
            )
            recommended_inspection_parts.append(
                "Verify the ventilator status and alarm display, then review the measured parameter evidence"
            )

        if state == POSSIBLE_FAULT and len(affected) >= 2:
            # Only say multiple parameters deviated when the evidence shows that.
            possible_causes_parts.append("Multiple related parameters showing sustained deviation")
            recommended_inspection_parts.append("Compare readings with known reference measurements")
        
        if evidence.get("mode") == "VC-AC" or mode == "VC-AC":
            possible_causes_parts.append("Ventilation mode may affect pressure/volume relationships")
            recommended_inspection_parts.append("Verify ventilator mode settings match expected configuration")
        
        # Check which parameters are affected and generate source-specific reasons
        for key, param_info in affected.items():
            direction = param_info.get("direction", "up")
            deviation = param_info.get("deviation", 0)
            
            if key in ["hx710b_raw", "pressure_cmh2o"] and self.source == "hardware":
                # Hardware pressure changes
                if direction == "up":
                    possible_causes_parts.append(
                        "Increased pressure in the test setup or restricted pneumatic path")
                    recommended_inspection_parts.append(
                        "Inspect tubing and connections; verify sensor input conditions")
                else:
                    possible_causes_parts.append(
                        "Decreased pressure in the test setup or opened pneumatic path")
                    recommended_inspection_parts.append(
                        "Check for leaks in the system; verify sensor reference")
            elif key == "airway_pressure_kpa" and self.source == "hardware":
                possible_causes_parts.append(
                    f"Sensor-reported airway pressure changed {abs(deviation):.3f} kPa from baseline"
                )
                recommended_inspection_parts.append(
                    "Check the pressure sensor reading and its pneumatic connection"
                )
            elif key == "flow_rate_l_min" and self.source == "hardware":
                possible_causes_parts.append(
                    f"Sensor-reported flow changed {abs(deviation):.1f} L/min from baseline"
                )
                recommended_inspection_parts.append(
                    "Check the flow sensor signal and ventilator-reported operating state"
                )
            elif key == "sensor_tidal_volume_ml" and self.source == "hardware":
                possible_causes_parts.append(
                    f"Sensor-reported tidal volume changed {abs(deviation):.0f} mL from baseline"
                )
                recommended_inspection_parts.append(
                    "Verify the ventilator TV value and inspect the sensor/serial data source"
                )
            elif key in ["peak_inspiratory_pressure", "plateau_pressure", "peep"] and self.source == "openvent":
                # OpenVentSim parameter changes
                if direction == "up":
                    possible_causes_parts.append(
                        "Possible change in simulated pressure settings or emulator configuration")
                    recommended_inspection_parts.append(
                        "Verify emulator parameter settings; check for restricted-flow scenario")
                else:
                    possible_causes_parts.append(
                        "Possible decrease in simulated pressure or emulator parameter change")
                    recommended_inspection_parts.append(
                        "Check emulator PEEP and pressure settings; verify simulated conditions")
            elif key == "tidal_volume" and deviation > 50:
                possible_causes_parts.append(
                    f"Significant volume change ({abs(deviation):.0f} mL deviation from baseline)")
                recommended_inspection_parts.append(
                    "Inspect for simulated leaks or volume regulation changes")
            elif key == "respiration_rate":
                possible_causes_parts.append(
                    f"Respiration rate change to {abs(deviation):.1f} breaths/min from baseline")
                recommended_inspection_parts.append(
                    "Verify simulated respiratory rate settings; check for mode mismatch")
        
        # If we have very few specific causes, add a generic one
        if not possible_causes_parts:
            possible_causes_parts.append("Sustained experimental deviation observed - requires technician inspection")
            recommended_inspection_parts.append("Compare with known reference; inspect sensor and connection conditions")
        
        # Build the title based on state
        if state == POSSIBLE_FAULT:
            title_base = "Possible fault - "
        else:
            title_base = "Abnormal trend - "
        
        # Build summary from the differentiation engine if available
        summary = explanation.get("summary", "Persistent experimental trend detected") if explanation else "Persistent experimental trend detected"
        
        # Build possible causes text
        causes_text = " | ".join(possible_causes_parts) if possible_causes_parts else "Requires technician inspection"
        
        # Build recommended inspection text
        inspection_text = " | ".join(recommended_inspection_parts) if recommended_inspection_parts else "Requires technician inspection"
        
        return f"{title_base}{summary}", causes_text, inspection_text

    def _refresh_event_evidence(self, rid: int, ts: float) -> None:
        if self.active_event_id is None:
            return
        self.db.update_event(self.active_event_id, status="RECOVERING")

    def _close_fault_event(self, ts: float, rid: int, held: float) -> None:
        event = self.db.get_event(self.active_event_id) if self.active_event_id is not None else None
        if event is None:
            self.active_event_id = None
            self.active_event_level = None
            self.recovery_start_ts = None
            return
        evidence = event["evidence"] or {}
        evidence["recovery"] = {"recovery_started_ts": self.recovery_start_ts, "recovered_ts": ts,
                                "held_s": round(held, 1)}
        self.db.update_event(self.active_event_id, status="RECOVERED", closed_at=time.time(),
                             end_ts=self.recovery_start_ts, evidence=evidence,
                             resolution=f"Recovered: values within recovery band for {held:.0f} s")
        if self.notifier and self.cfg.notify_on_recovery:
            self.notifier(event_id=self.active_event_id, source=self.source, is_synthetic=self.is_synthetic,
                          level="info", title=f"Recovered: {event['title']}",
                          body=f"Readings returned to the baseline range and stayed there for {held:.0f} s. "
                               "Review the event history before closing the investigation.")
        self.active_event_id = None
        self.active_event_level = None
        self.recovery_start_ts = None

    def _maybe_notify_fault(self, state: str, explanation: dict, evidence: dict) -> None:
        if not self.notifier:
            return
        level = "warning" if state == POSSIBLE_FAULT else "advisory"
        rank = {None: 0, "advisory": 1, "warning": 2}
        if rank[level] <= rank[self.active_event_level]:
            return
        if state == POSSIBLE_FAULT and not self.cfg.notify_on_possible_fault:
            return
        if state == ABNORMAL_TREND and not self.cfg.notify_on_abnormal_trend:
            return
        self.active_event_level = level
        label = "SYNTHETIC TEST DATA" if self.is_synthetic else f"{self.source.upper()}"
        reported_fault = evidence.get("reported_fault")
        report_reason = (
            reported_fault.get("reason")
            if isinstance(reported_fault, dict) and isinstance(reported_fault.get("reason"), str)
            else None
        )
        body_lines = [f"Data source: {label}. Mode: {self.mode}."]
        if report_reason:
            body_lines.append(f"Ventilator-reported status/alarm: {report_reason}.")
        body_lines.extend([
            explanation["summary"],
            "Evidence: " + " | ".join(explanation["observed_evidence"]),
            "Verify: " + " / ".join(explanation["recommended_verification_steps"][:3]),
            "Educational prototype notice: possible-fault status is not a clinical alarm.",
        ])
        body = "\n".join(body_lines)
        title = (
            f"POSSIBLE FAULT — {report_reason} [HARDWARE]"
            if report_reason
            else ("POSSIBLE FAULT" if state == POSSIBLE_FAULT else "Abnormal trend") + f" [{label}]"
        )
        self.notifier(event_id=self.active_event_id, source=self.source, is_synthetic=self.is_synthetic,
                      level=level, title=title, body=body)

    # ================================================================ mode change / disconnection
    def _mode_change(self, new_mode: str, ts: float) -> None:
        old = self.mode
        if self.active_event_id is not None:
            self.db.update_event(self.active_event_id, status="SUPERSEDED", closed_at=time.time(), end_ts=ts,
                                 resolution=f"Baseline reset: simulation mode changed {old} -> {new_mode}. "
                                             "Evidence no longer comparable.")
            self.active_event_id = None
            self.active_event_level = None
        self.db.create_event(source=self.source, is_synthetic=self.is_synthetic, session_id=self.session_id,
                             kind="MODE_CHANGE", state=INSUFFICIENT_DATA, status="INFO",
                             title=f"Simulation mode changed {old} -> {new_mode}; baseline reset",
                             onset_ts=ts, end_ts=ts, closed_at=time.time(),
                             evidence={"from_mode": old, "to_mode": new_mode})
        if self.session_id is not None:
            self.db.end_session(self.session_id, ts, f"mode change to {new_mode}")
        self.mode = new_mode
        self.session_id = self.db.create_session(self.source, self.is_synthetic, new_mode, ts)
        self.baseline = None
        self._baseline_buffer = []
        self.window.clear()
        self.onset = {}
        self.recovery_start_ts = None
        self.param_status = {}
        self._transition(INSUFFICIENT_DATA, f"Mode changed {old} -> {new_mode}: re-establishing baseline", None, ts)

    def _disconnect(self, now: float, reason: str) -> None:
        self._transition(DISCONNECTED, reason, self.last_reading_id, self.last_ts or now)
        self.window.clear()          # never mix pre- and post-gap data in one window
        self.quality_window.clear()
        self.onset = {}
        self.recovery_start_ts = None
        if self.active_event_id is not None:
            self.db.update_event(self.active_event_id, status="ACTIVE",
                                 resolution="Assessment paused: data source disconnected")
        self.disconnect_event_id = self.db.create_event(
            source=self.source, is_synthetic=self.is_synthetic, session_id=self.session_id,
            kind="DATA_SOURCE", state=DISCONNECTED, status="ACTIVE",
            title=f"Data source disconnected: {self.source}", onset_ts=self.last_ts or now,
            last_reading_id=self.last_reading_id, evidence={"reason": reason, "last_reading_ts": self.last_ts})
        if self.notifier and self.cfg.notify_on_disconnect:
            if self.is_synthetic:
                label = "SYNTHETIC TEST DATA"
            elif self.source == "hardware":
                label = "HARDWARE"
            else:
                label = "EMULATOR"
            self.notifier(event_id=self.disconnect_event_id, source=self.source, is_synthetic=self.is_synthetic,
                          level="warning", title=f"Data source disconnected [{label}]",
                          body=f"{reason}. Trend analysis is paused; no conclusions are drawn from missing data. "
                               "Check that the simulator/bridge process is running and can reach the backend.")

    def _close_disconnect_event(self, ts: float) -> None:
        if self.disconnect_event_id is not None:
            self.db.update_event(self.disconnect_event_id, status="RESOLVED", closed_at=time.time(), end_ts=ts,
                                 resolution="Data source reconnected")
        self.disconnect_event_id = None
        self._transition(INSUFFICIENT_DATA, "Reconnected: refilling analysis window", None, ts)

    # ================================================================ helpers
    def _result(self, rid: int, v) -> dict:
        return {"reading_id": rid, "quality": v.quality, "notes": v.notes, "state": self.state,
                "state_reason": self.state_reason, "active_event_id": self.active_event_id}