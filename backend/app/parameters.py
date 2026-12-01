"""Canonical measurement definitions for V2 VentilatorIntelligence.

Each parameter maps to what the hardware or emulator reports.
Unlike V1, this V2 definition does NOT map to Pulse output names
(since V2 uses HX710B pressure + OpenVentSim), but keeps labels,
units, and detection groups for the analysis engine.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ParamDef:
    key: str
    label: str
    unit: str
    min_abs_delta: float  # Minimum absolute deviation from baseline to count as "change"
    group: str  # Related-parameter group used for multi-parameter reasoning


PARAMETERS: dict[str, ParamDef] = {
    # Hardware (HX710B pressure) parameters
    "hx710b_raw": ParamDef(
        key="hx710b_raw",
        label="HX710B raw count",
        unit="counts",
        min_abs_delta=1,
        group="pressure",
    ),
    "pressure_cmh2o": ParamDef(
        key="pressure_cmh2o",
        label="Calibrated pressure",
        unit="cmH2O",
        min_abs_delta=0.5,
        group="pressure",
    ),
    "pot_raw": ParamDef(
        key="pot_raw",
        label="Potentiometer ADC",
        unit="ADC",
        min_abs_delta=1,
        group="experimental",
    ),
    # Values reported by the V2 hardware serial feed.
    "airway_pressure_kpa": ParamDef(
        key="airway_pressure_kpa",
        label="Airway pressure (sensor reported)",
        unit="kPa",
        min_abs_delta=0.05,
        group="pressure",
    ),
    "flow_rate_l_min": ParamDef(
        key="flow_rate_l_min",
        label="Flow rate (sensor reported)",
        unit="L/min",
        min_abs_delta=2,
        group="flow",
    ),
    "volume_total_ml": ParamDef(
        key="volume_total_ml",
        label="Cumulative volume (sensor reported)",
        unit="mL",
        min_abs_delta=100,
        group="volume",
    ),
    "sensor_tidal_volume_ml": ParamDef(
        key="sensor_tidal_volume_ml",
        label="Tidal volume (sensor reported)",
        unit="mL",
        min_abs_delta=20,
        group="volume",
    ),
    # OpenVentSim parameters
    "peak_inspiratory_pressure": ParamDef(
        key="peak_inspiratory_pressure",
        label="Peak inspiratory pressure",
        unit="cmH2O",
        min_abs_delta=0.5,
        group="pressure",
    ),
    "plateau_pressure": ParamDef(
        key="plateau_pressure",
        label="Plateau pressure",
        unit="cmH2O",
        min_abs_delta=0.5,
        group="pressure",
    ),
    "peep": ParamDef(
        key="peep",
        label="PEEP",
        unit="cmH2O",
        min_abs_delta=0.2,
        group="pressure",
    ),
    "mean_airway_pressure": ParamDef(
        key="mean_airway_pressure",
        label="Mean airway pressure",
        unit="cmH2O",
        min_abs_delta=0.5,
        group="pressure",
    ),
    "tidal_volume": ParamDef(
        key="tidal_volume",
        label="Tidal volume",
        unit="mL",
        min_abs_delta=10,
        group="volume",
    ),
    "respiration_rate": ParamDef(
        key="respiration_rate",
        label="Respiration rate",
        unit="breaths/min",
        min_abs_delta=1,
        group="rate",
    ),
    "minute_ventilation": ParamDef(
        key="minute_ventilation",
        label="Minute ventilation",
        unit="L/min",
        min_abs_delta=0.5,
        group="volume",
    ),
    "peak_inspiratory_flow": ParamDef(
        key="peak_inspiratory_flow",
        label="Peak inspiratory flow",
        unit="L/min",
        min_abs_delta=1,
        group="flow",
    ),
    "end_tidal_co2": ParamDef(
        key="end_tidal_co2",
        label="End-tidal CO2",
        unit="mmHg",
        min_abs_delta=1,
        group="gas",
    ),
    "leak_fraction": ParamDef(
        key="leak_fraction",
        label="Leak fraction",
        unit="fraction",
        min_abs_delta=0.05,
        group="volume",
    ),
}


PARAM_KEYS: list[str] = list(PARAMETERS.keys())

# A cumulative volume counter is expected to rise every frame. Display it, but
# keep it out of baseline and anomaly scoring.
NON_ANALYZED_PARAMETER_KEYS = {"volume_total_ml"}

# Plausibility bounds for incoming values. Values outside these bounds are
# rejected (nulled + noted), never clamped or "repaired". These are broad
# engineering guards for an experimental prototype, not clinical limits.
PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "hx710b_raw": (-8388608.0, 8388607.0),
    "pressure_cmh2o": (-50.0, 200.0),
    "pot_raw": (0.0, 4095.0),
    "airway_pressure_kpa": (-20.0, 20.0),
    "flow_rate_l_min": (-300.0, 300.0),
    "volume_total_ml": (0.0, 100000000.0),
    # Preserve the firmware's reported TV value and let the baseline analyzer
    # flag sustained changes; the UI labels it as sensor-reported.
    "sensor_tidal_volume_ml": (0.0, 250000.0),
    "peak_inspiratory_pressure": (-20.0, 100.0),
    "plateau_pressure": (-20.0, 100.0),
    "peep": (-20.0, 60.0),
    "mean_airway_pressure": (-20.0, 100.0),
    "tidal_volume": (0.0, 3000.0),
    "respiration_rate": (0.0, 120.0),
    "minute_ventilation": (0.0, 60.0),
    "peak_inspiratory_flow": (-300.0, 300.0),
    "end_tidal_co2": (0.0, 150.0),
    "leak_fraction": (0.0, 1.0),
}

# Ventilation modes for V2 - hardware and emulator modes
MODES = ["VC-AC", "PC-AC", "CPAP"]

# Detection configuration defaults (V2 engineering choices)
DEFAULT_CONFIG = {
    # Baseline
    "baseline_readings": 20,
    # Rolling analysis
    "window_readings": 12,
    "z_threshold": 3.5,  # More tolerant than V1's 4.0 for experimental use
    "min_abnormal_fraction": 0.75,
    "min_persist_readings": 4,  # Reduced from V1's 6 for faster detection
    # Persistence (seconds of reading timestamps)
    "trend_persist_s": 15.0,  # Shorter than V1's 20s for responsive monitoring
    "fault_persist_s": 30.0,  # Shorter than V1's 40s
    # Recovery
    "recovery_band_factor": 0.5,
    "recovery_s": 15.0,  # Shorter than V1's 20s
    # Data quality
    "min_valid_fraction": 0.5,
    "stale_after_s": 5.0,
    "disconnect_after_s": 10.0,
    "max_future_skew_s": 5.0,
    # Notifications
    "notify_on_abnormal_trend": True,
    "notify_on_possible_fault": True,
    "notify_on_disconnect": True,
    "notify_on_recovery": True,
    # Runtime
    "synthetic_interval_s": 1.0,
    "db_path": "ventilator_intelligence_v2.db",
}