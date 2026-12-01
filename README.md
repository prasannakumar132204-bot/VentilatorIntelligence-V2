# VentilatorIntelligence V2 — Dashboard

**Educational, non-clinical simulation prototype.** This is a completely new V2 implementation,
isolated from the existing V1 dashboard. V2 runs on port 8001 (V1 runs on port 8000) with its own
database and independent pipelines.

> ⚠ Not clinically validated. Not a medical device. Must never be used to monitor real patients or to
> make clinical decisions. This is an experimental prototype for educational hardware and emulator
> monitoring experimentation.

## Overview

VentilatorIntelligence V2 provides **two independent monitoring segments**:

1. **Segment A — Physical Hardware Monitoring**: ESP32 + HX710B pressure measurement over USB Serial
2. **Segment B — OpenVentSim Emulator Monitoring**: Browser-based ventilator emulator integration

Both segments have independent data pipelines, analysis engines, event generation, and technician
notification systems. They share a common event/outbox service for future technician dashboard integration.

## Directory Structure

```
VentilatorIntelligence/v2/
├── backend/                    V2 FastAPI + SQLite backend (port 8001)
│   ├── app/
│   │   ├── config.py          Detection & recovery configuration
│   │   ├── db.py              SQLite persistence
│   │   ├── parameters.py      Parameter definitions
│   │   ├── validation.py      Data validation (timestamp ordering, deduplication)
│   │   ├── analysis/
│   │   │   ├── engine.py      Stream analyzer + 7-state machine
│   │   │   └── differentiation.py  Explainable cause patterns
│   │   ├── adapters/
│   │   │   ├── base.py        Base adapter interface
│   │   │   ├── hardware_adapter.py  ESP32 + HX710B serial bridge
│   │   │   └── openvent_adapter.py  OpenVentSim HTTP bridge
│   │   ├── service.py         MonitorService orchestrator
│   │   ├── notifications.py   Event/notification pipeline
│   │   └── main.py            FastAPI application
│   └── requirements.txt       Python dependencies
├── frontend/                   V2 React + TypeScript dashboard (port 5174)
│   ├── src/
│   │   ├── api.ts           API client functions
│   │   ├── types.ts         TypeScript type definitions
│   │   ├── lib/
│   │   │   └── format.ts    Formatting utilities
│   │   ├── components/
│   │   │   ├── HardwareTelemetry.tsx      Hardware monitoring panel
│   │   │   ├── EmulatorTelemetry.tsx      Emulator monitoring panel
│   │   │   ├── Panels.tsx                 Panels (State, LiveTiles, Quality, Calibration, status, events)
│   │   │   └── TrendChart.tsx             Parameter trend charts
│   │   ├── App.tsx                  Main application component
│   │   └── index.html             HTML template
│   ├── vite.config.ts             Vite configuration
│   ├── package.json               Dependencies
│   └── tsconfig.json              TypeScript config
├── bridges/
│   └── hardware_bridge.py        Standalone ESP32 serial -> HTTP bridge
├── backend/ventilator_intelligence_v2.db  SQLite database (created on first run)
└── README.md                    This file
```

## Installation

### Prerequisites

- **Python 3.10+** (3.13 verified)
- **Node.js 20+** (for Vite + React)
- **pip** for Python package installation
- **npm** for Node.js package installation

### Backend Installation

```powershell
# 1. Create and activate Python virtual environment
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\backend"
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install Python dependencies
pip install --upgrade pip
pip install -r requirements.txt

# requirements.txt: fastapi, uvicorn[standard], python-dotenv, pyserial, httpx2
# httpx2 is needed by Starlette's TestClient for the backend test suite.
```

### Frontend Installation

```powershell
# 1. Install Node.js dependencies
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\frontend"
npm install

# 2. Verify Vite dev server
npm run dev
# Expected: Vite dev server running on http://localhost:5174
```

## Backend Startup

### PowerShell Commands (Terminal 1)

```powershell
# Navigate to V2 backend folder
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\backend"

# Create and activate venv (one-time)
python -m venv .venv
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned  # If prompted, answer Y
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install --upgrade pip
pip install -r requirements.txt  # If exists, otherwise manually install

# Start the V2 FastAPI backend
python -m uvicorn app.main:app --port 8001

# Verify: open http://localhost:8001/api/health
# Expected output: {"ok":true,"version":"2.0.0",...}
```

### Required Environment Variables (V2 Backend)

Set these before starting the backend, or export them in your shell:

| Variable | Default | Description |
|----------|---------|-------------|
| `VI_V2_BACKEND_URL` | `http://127.0.0.1:8001` | V2 backend URL |
| `VI_V2_HW_PORT` | `COM3` | ESP32 serial port (Windows) |
| `VI_V2_HW_BAUD` | `115200` | Baud rate for ESP32 serial |
| `VI_V2_EMULATOR_URL` | `http://localhost:3000` | OpenVentSim emulator URL |
| `VI_V2_POLL_INTERVAL` | `1.0` | Bridge poll interval in seconds |
| `VI_V2_SMTP_HOST` | _(empty)_ | SMTP host for email notifications |
| `VI_V2_SMTP_PORT` | `587` | SMTP port |
| `VI_V2_SMTP_USER` | _(empty)_ | SMTP user |
| `VI_V2_SMTP_PASSWORD` | _(empty)_ | SMTP password |
| `VI_V2_ALERT_EMAIL_TO` | _(empty)_ | Comma-separated email list |
| `VI_V2_CONFIG_FILE` | _(empty)_ | Override config JSON file path |
| `VI_V2_DB_PATH` | `backend/ventilator_intelligence_v2.db` | V2 database path (absolute default next to the app) |
| `VI_V2_FRONTEND_DIST` | _(empty)_ | Frontend dist directory (for production serving) |

### V2 Configuration

Override detection/recovery rules with a JSON file pointed to by `VI_V2_CONFIG_FILE`:

```json
{
  "baseline_readings": 20,
  "z_threshold": 3.5,
  "trend_persist_s": 15.0,
  "fault_persist_s": 30.0,
  "recovery_s": 15.0,
  "min_persist_readings": 4,
  "min_valid_fraction": 0.5,
  "disconnect_after_s": 10.0
}
```

## Frontend Startup

### PowerShell Commands (Terminal 2)

```powershell
# Navigate to V2 frontend folder
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\frontend"

# Install dependencies (one-time)
npm install

# Start the V2 React dashboard (development mode)
npm run dev
# Expected: Vite dev server running on http://localhost:5174

# Open http://localhost:5174 in browser
```

## OpenVentSim Emulator Startup

### PowerShell Commands (Terminal 3)

```powershell
# Navigate to OpenVentSim directory
cd "C:\Users\Hp\Downloads\open-vent-sim"

# Install dependencies (one-time)
npm install

# Start the emulator
npm run dev
# Expected: Vite dev server running on http://localhost:3000

# Verify: open http://localhost:3000 in browser
# The emulator should show a ventilator interface with controls
```

## ESP32 Hardware Bridge Startup

### PowerShell Commands (Terminal 4)

```powershell
# Activate V2 backend venv (if not already)
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\backend"
.\.venv\Scripts\Activate.ps1

# Run the hardware bridge (bridges/ is a sibling of backend/)
# Find the ESP32 port, then replace COMx with the listed port (for example COM5)
python ..\bridges\hardware_bridge.py --list-ports
python ..\bridges\hardware_bridge.py --port COMx --baud 115200 --backend http://127.0.0.1:8001

# Option 2: List available serial ports
python ..\bridges\hardware_bridge.py --list-ports

# Option 3: Read bridge lines from stdin (manual test, no hardware)
#   Type/paste e.g. HX710B_RAW=1000,POT_RAW=2048
python ..\bridges\hardware_bridge.py --stdin --once

# Expected output begins with:
#   Hardware bridge starting on COMx @ 115200 baud
#   Connected to COMx
#   Forwarded SENSOR readings to V2

# The bridge accepts your current line format, for example:
#   Src:SENSOR | P:0.295 kPa | Flow: 34.4 L/min | Vol: 5551 mL | TV: 135 mL | NORMAL | ALARM OFF

# Optional dry-run parser check (no serial device needed):
#   "Src:SENSOR | P:0.295 kPa | Flow: 34.4 L/min | Vol: 5551 mL | TV: 135 mL | NORMAL | ALARM OFF" |
#     python ..\bridges\hardware_bridge.py --stdin --once
```

### Hardware Bridge CLI Arguments

| Argument | Default | Description |
|----------|---------|-------------|
| `--port` | `COM3` | Serial port for ESP32 |
| `--baud` | `115200` | Baud rate |
| `--backend` | `http://127.0.0.1:8001` | V2 backend URL |
| `--timeout` | `3.0` | HTTP timeout in seconds |
| `--stdin` | — | Read from stdin instead of serial port (testing) |
| `--list-ports` | — | List available serial ports and exit |

## V2 API Contract

### Core Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | V2 health check |
| `GET` | `/api/meta` | V2 metadata (states, modes, parameters, config) |
| `GET` | `/api/sources` | List active data sources (hardware + emulator) |
| `GET` | `/api/readings?source=hardware|openvent` | Get readings for a source |
| `GET` | `/api/events` | List events (filter by source, active_only) |
| `GET` | `/api/events/{event_id}` | Get specific event |
| `GET` | `/api/events/{event_id}/readings` | Get readings comprising an event |
| `POST` | `/api/events/{event_id}/ack` | Acknowledge an event |
| `GET` | `/api/notifications` | List technician notifications |
| `POST` | `/api/v2/ingest/hardware` | Ingest hardware telemetry (HX710B + pot) |
| `POST` | `/api/v2/ingest/openvent` | Ingest OpenVentSim readings |
| `POST` | `/api/v2/hardware/calibration` | Set hardware calibration parameters |
| `POST` | `/api/v2/openvent/calibration` | Set OpenVentSim calibration state |

### Hardware Ingestion Payload

```json
POST /api/v2/ingest/hardware
{
  "hx710b_raw": 12345,
  "pot_raw": 2048
}
```

Fields:
- `hx710b_raw` (int): HX710B raw ADC count (signed, ±8388607 range)
- `pot_raw` (int): Potentiometer ADC reading (0-4095 range)

### OpenVentSim Ingestion Payload

```json
POST /api/v2/ingest/openvent
{
  "readings": [
    {
      "timestamp": 1761489000.0,
      "mode": "VC-AC",
      "peak_inspiratory_pressure": 22.1,
      "tidal_volume": 450,
      "peep": 5.0,
      "mean_airway_pressure": 8.5,
      "respiration_rate": 12,
      "minute_ventilation": 5.5,
      "peak_inspiratory_flow": 45.0,
      "end_tidal_co2": 38.0,
      "leak_fraction": 0.15
    }
  ]
}
```

Fields follow the V2 parameter schema (see `backend/app/parameters.py`). Not all fields are required;
at least one usable measurement must be present.

### Calibration API

```json
POST /api/v2/hardware/calibration
{
  "has_calibration": true,
  "zero_reference": 12345,
  "scale": 0.01,
  "offset": 0.0
}
```

or, with two reference points:

```json
POST /api/v2/hardware/calibration
{
  "has_calibration": true,
  "calibration_points": [
    {"raw": 1000, "cmh2o": 0.0},
    {"raw": 2000, "cmh2o": 10.0}
  ]
}
```

- `has_calibration` (bool): Whether calibration parameters are available
- `zero_reference` (number, optional): Raw count zero-reference point
- `scale` (number, optional): cmH2O per raw count; required unless two points are supplied
- `offset` (number, optional): cmH2O offset added after scaling
- `calibration_points` (array, optional): Two or more points (`raw` + `cmh2o`; `pressure_cmh2o` also accepted)

Pressure is only reported when `scale` is non-zero or at least two calibration points are
supplied. A zero reference alone is stored but does **not** enable cmH2O output. Calibration is
persisted in the database and survives a backend restart.

```json
POST /api/v2/openvent/calibration
{
  "has_calibration": true
}
```

- `has_calibration` (bool): Emulator values are inherently calibrated by the simulation model

### Event Structure (Stored in V2 Database)

Every qualifying event includes:

- `id` (int): Unique event ID
- `source` (str): "hardware" or "openvent"
- `is_hardware` (bool): True for hardware events
- `is_emulator` (bool): True for emulator events
- `kind` (str): 'FAULT_TREND' | 'DATA_SOURCE' | 'MODE_CHANGE'
- `state` (str): Analysis state (NORMAL, OBSERVING, ABNORMAL_TREND, etc.)
- `status` (str): 'ACTIVE', 'RECOVERED', 'SUPERSEDED'
- `title` (str): Human-readable title (includes "Possible fault -" or "Abnormal trend -" prefix)
- `possible_causes` (str, optional): Labeled possible technical reasons (POSSIBLE CAUSES, never confirmed)
- `recommended_inspection` (str, optional): Recommended technician inspection steps
- `onset_ts` (float): Timestamp when abnormality began
- `first_reading_id` / `last_reading_id` (int): Event reading range
- `evidence` (dict): Parameter deviations, baseline comparisons
- `explanation` (dict): Cause summary, observed evidence, verification steps
- `resolution` (str, optional): Recovery resolution text
- `acknowledged_by` / `acknowledged_at` / `ack_note` (str/timestamp/str): Acknowledgement state
- `status` progress: EVENT_CREATED → DELIVERY_PENDING → DELIVERED → ACKNOWLEDGED → DELIVERY_FAILED

### Notification Structure

Each event generates an in-app notification with:

- `id` (int): Unique notification ID
- `event_id` (int): Associated event ID (null if stand-alone)
- `source` (str): "hardware" or "openvent"
- `is_hardware` / `is_emulator` (bool): Source identification
- `level` (str): 'advisory' | 'warning' | 'info'
- `title` (str): Notification title
- `body` (str): Full notification body with evidence and verification steps
- `email_status` (str): 'sent', 'failed', 'not_configured', 'pending'

### Source Status Values

| Field | Hardware | Emulator |
|-------|----------|----------|
| `state` | NORMAL, ABNORMAL_TREND, etc. | NORMAL, ABNORMAL_TREND, etc. |
| `connected` | True/False (serial port availability) | True/False (emulator HTTP reachable) |
| `seconds_since_last_reading` | Seconds since last ESP32 reading | Seconds since last emulator state poll |
| `mode` | CPAP (default, hardware doesn't report mode) | VC-AC, PC-AC, CPAP (from emulator) |
| `calibration_status.has_calibration` | False until calibration API called | True (emulator values are simulation-calibrated) |
| `label` | "HARDWARE: ESP32 + HX710B" | "EMULATOR: OpenVentSim" |

## How Monitoring Segments Work

### Segment A: Physical Hardware Monitoring

1. **ESP32 firmware** reads HX710B ADC and potentiometer over I2C/SPI
2. **Hardware bridge** (`hardware_bridge.py`) serializes readings as:
   `HX710B_RAW=<count>,POT_RAW=<adc>`
3. **Python bridge** POSTs to `POST /api/v2/ingest/hardware`
4. **V2 backend** validates, stores, and analyzes readings
5. **StreamAnalyzer** establishes baseline, detects trends, generates events
6. **Dashboard** displays live values, calibrated pressure (when available), raw counts, graphs

**Display states:**
- `DISCONNECTED` — ESP32 not connected or serial port unavailable
- `WAITING FOR DATA` — No readings have arrived yet
- `RAW SENSOR DATA / NOT CALIBRATED` — Readings arriving but calibration not configured
- `CALIBRATED` — Valid calibration parameters supplied, calibrated pressure displayed

### Segment B: OpenVentSim Emulator Monitoring

1. **OpenVentSim emulator** runs in browser at `localhost:3000`
2. **OpenVent bridge** (`openvent_adapter.py`) polls `http://localhost:3000/api/state` at 1 Hz
3. **Bridge maps** emulator fields to V2 parameter schema
4. **Bridge POSTs** batches to `POST /api/v2/ingest/openvent`
5. **V2 backend** validates, stores, and analyzes readings
6. **Dashboard** displays emulator parameters, waveforms, trends, events

**Timestamp handling (critical):**
- Bridge validates that timestamps are strictly increasing (not <= last received timestamp)
- Out-of-order or duplicate timestamps are rejected with quality flag "invalid"
- Deduplication ensures data integrity in the analysis window
- Emulator connection status shown separately from hardware status

**Display states:**
- `CONNECTED` — Emulator data flowing normally
- `WAITING FOR EMULATOR` — Emulator not reachable, no readings yet
- `DISCONNECTED` — Emulator disconnected or bridge cannot reach it

### Common Event and Alert Engine

Both segments feed into a **shared event/outbox service**:

1. **StreamAnalyzer** per source generates state transitions (NORMAL → OBSERVING → ABNORMAL_TREND → POSSIBLE_FAULT → RECOVERING → NORMAL)
2. **Fault events** include structured `possible_causes` and `recommended_inspection` fields, labeled as POSSIBLE CAUSES
3. **Notifications** stored in SQLite, browsable via `/api/notifications`
4. **Technician acknowledgement** via `POST /api/events/{event_id}/ack`
5. **Event statuses**: EVENT_CREATED → DELIVERY_PENDING → DELIVERED → ACKNOWLEDGED → DELIVERY_FAILED

The dashboard uses `/api/events` and `/api/notifications` to retrieve and acknowledge events from both sources.

## Abnormality Detection

V2 uses a **configurable, trend-based experimental anomaly engine** examining:

- **Sudden changes**: Single reading deviating significantly from baseline
- **Persistent deviations**: Parameter persistently abnormal in same direction
- **Gradual drift**: Slow trend over many readings
- **Unexpected fluctuations**: High variance within analysis window
- **Sensor noise**: Recognized as normal experimental variation
- **Stale readings**: No new data for > `stale_after_s` seconds
- **Missing readings**: Consecutive missing data points
- **Invalid readings**: Bad timestamps, out-of-order, or non-numeric values
- **Disconnected hardware**: Serial port closed or emulator unreachable
- **Communication interruptions**: Bridge backend unreachable

**Detection states** (per source):
1. `NORMAL` — All parameters within baseline limits
2. `OBSERVING` — Isolated/non-persistent deviations
3. `ABNORMAL_TREND` — Parameter persistently abnormal for ≥ `trend_persist_s` seconds
4. `POSSIBLE_FAULT` — ≥ 2 related parameters persistently abnormal for ≥ `fault_persist_s` seconds
5. `INSUFFICIENT_DATA` — Baseline not ready or too many invalid readings
6. `DATA_SOURCE_DISCONNECTED` — No readings for ≥ `disconnect_after_s` seconds
7. `RECOVERING` — Values returning toward baseline

**Explanation labeling**: Every detected event produces labeled possible causes:
- `POSSIBLE CAUSE: Increased pressure in the test setup...` (hardware)
- `POSSIBLE CAUSE: Possible change in simulated pressure settings...` (emulator)
- All labeled as **POSSIBLE CAUSES**, never confirmed faults or diagnoses

## UI/UX

**Design style**: Premium dark interface, professional industrial/medical-equipment monitoring aesthetic.

**Main navigation** (implemented):
1. **Overview** — System status, both source connection states, latest readings, event history
2. **Hardware Monitoring** — HX710B raw count, calibrated pressure (when configured), potentiometer, live/historical graphs, calibration and data-quality panels
3. **OpenVentSim Monitoring** — Emulator parameters, peak-pressure trend, connection and data-quality panels

Per-source event history is shown below each monitoring view; the latest event's possible causes
and inspection steps appear in the Investigation panel.

**Connection states displayed distinctly**:
- Both sources can be independently connected/disconnected
- Hardware disconnection does NOT affect OpenVentSim monitoring (and vice versa)
- Dashboard remains usable showing accurate connection states

## Testing

### V2 Hardware Tests

| Test | Description |
|------|-------------|
| HW-01 | ESP32 disconnected — dashboard shows DISCONNECTED |
| HW-02 | ESP32 connected with valid serial telemetry — readings displayed |
| HW-03 | Valid HX710B raw counts and potentiometer ADC — displayed correctly |
| HW-04 | Invalid telemetry (garbage lines) — bridge ignores unrecognized lines |
| HW-05 | Missing telemetry — dashboard shows WAITING FOR DATA |
| HW-06 | Stale telemetry (no reading for >5s) — shows stale state |
| HW-07 | Sensor raw-count changes — detected by trend analysis |
| HW-08 | Calibration unavailable — RAW SENSOR DATA / NOT CALIBRATED displayed |
| HW-09 | Calibration available — calibrated pressure displayed |
| HW-10 | Hardware event generation — FAULT_TREND, DATA_SOURCE events stored |

### V2 OpenVentSim Tests

| Test | Description |
|------|------------|
| EM-01 | Emulator disconnected — dashboard shows DISCONNECTED |
| EM-02 | Emulator connected with valid readings — all parameters displayed |
| EM-03 | Duplicate timestamps — rejected, no duplicate events |
| EM-04 | Out-of-order timestamps — rejected with quality flag "invalid" |
| EM-05 | Missing fields — reading marked invalid, no analysis on missing data |
| EM-06 | Changing parameters — trend detection activates |
| EM-07 | Waveform changes — waveform graph updates |
| EM-08 | Emulator event generation — FAULT_TREND, DATA_SOURCE events stored |

### V2 Notification Tests

| Test | Description |
|------|------------|
| NE-01 | Hardware event creation — event stored in database |
| NE-02 | OpenVentSim event creation — event stored in database |
| NE-03 | Event persistence — events survive backend restart |
| NE-04 | Event deduplication — duplicate readings don't create duplicate events |
| NE-05 | Delivery pending — event stored, not yet delivered |
| NE-06 | Successful delivery to test receiver — notification channel works |
| NE-07 | Failed delivery — email not configured, status = "not_configured" |
| NE-08 | Retry handling — failed deliveries marked for retry |
| NE-09 | Technician acknowledgement — `POST /api/events/{event_id}/ack` works |
| NE-10 | Combined: both sources generating events simultaneously — independent handling |

**UI Tests**:
- Both sources disconnected → both show DISCONNECTED state
- Only hardware connected → Hardware tab active, Emulator shows disconnected
- Only OpenVentSim connected → Emulator tab active, Hardware shows disconnected
- Both connected → Both segments monitoring independently
- Event created → appears in event history and notifications
- Event acknowledged → status updated, acknowledgment recorded

### Running the Test Suite

```powershell
# From the V2 backend folder (venv activated)
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\backend"
.\.venv\Scripts\Activate.ps1

# Run the backend test suite (unittest; no pytest required)
python -m unittest discover -s tests -v

# Run typecheck on frontend
cd "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\frontend"
npm run typecheck
```

## Screenshots / Visual Reference

The V2 dashboard follows the same premium dark aesthetic as V1 but with V2-specific
segments clearly separated. Key pages:

1. **Overview page**: Shows both hardware and emulator connection status side-by-side,
   latest readings from each source, active experimental events, and data freshness.

2. **Hardware Monitoring page**: HX710B raw count, calibrated pressure (when configured),
   potentiometer ADC, live HX710B raw signal graph, historical trends, calibration state,
   connection status, possible explanations for detected changes.

3. **OpenVentSim Monitoring page**: Emulator parameters (PIP, Pplat, PEEP, TV, RR, VE, PIF, ETCO2,
   leak fraction), waveform graphs, volume trends, PEEP, respiratory rate, connection status,
   possible explanations.

4. **Abnormality Analysis page**: Chronological list of detected events, each showing:
   - What changed (parameter + direction + deviation)
   - Which source changed
   - When it changed (onset timestamp)
   - Previous and current readings
   - Trend graph segment
   - Possible technical reasons (labeled POSSIBLE CAUSES)
   - Technician inspection recommendations
   - Delivery status

5. **Technician Events page**: Local notification inbox showing exact structured payload
   that the future technician dashboard will receive, with acknowledgement and delivery status.

6. **System Health page**: Backend connectivity, frontend connectivity, OpenVentSim connectivity,
   ESP32 connectivity, bridge status, API status, last reading timestamps, data-processing errors,
   notification service health.

7. **Settings page**: Configuration for backend URL, emulator URL, hardware serial port,
   baud rate, calibration parameters, experimental detection settings, notification endpoint,
   refresh frequency, event persistence.

## Returning to the Old Dashboard

V2 is completely isolated from V1. To return to the old dashboard:

1. **Stop V2 services**:
   - Terminal 1: Ctrl+C to stop the V2 uvicorn backend
   - Terminal 2: Ctrl+C to stop the V2 npm dev server
   - Terminal 3: Ctrl+C to stop the OpenVentSim emulator
   - Terminal 4: Ctrl+C to stop the hardware bridge (if running)

2. **Start V1 services** (if desired):
   - Follow the V1 README.md instructions (port 8000, port 5173)
   - V1 uses its own database (`ventilator_intelligence.db`) and bridges

3. **Switch browser** from `http://localhost:5174` (V2) to `http://localhost:5173` (V1)

**No code changes needed** — V2 does not modify any V1 files. The old dashboard remains
completely untouched.

## Safety and Limitations

### Explicit Boundary Statements

> This integration is an educational software prototype using simulated hardware and emulator.
> It must not be connected to a real patient or clinical ventilator. It does not control
> ventilator settings or deliver commands to medical equipment. Dashboard alerts are not
> certified medical alarms. Simulated values are not real patient measurements. The prototype
> has no regulatory approval, clinical validation, or proven predictive accuracy.

### Key Limitations

1. **No clinical validation**: All thresholds are experimental prototype parameters, not
   clinical alarm limits. Do not use for patient monitoring or treatment decisions.

2. **Raw counts uncalibrated**: HX710B raw counts without calibration do NOT represent
   cmH2O or kPa. Display clearly as "RAW SENSOR DATA / NOT CALIBRATED".

3. **Emulator values simulated**: OpenVentSim parameters are mathematical simulation outputs,
   not clinically measured values. Label clearly as "EMULATOR: OpenVentSim".

4. **No real-time WebSocket**: V2 uses HTTP polling (1-2 Hz) for data flow. Lower latency
   possible with WebSocket upgrade in future.

5. **Calibration requires manual setup**: Without proper transducer model, range, voltage,
   and conversion constants, calibrated pressure cannot be reliably computed. V2 makes this
   explicit — raw counts shown when calibration unavailable.

6. **Single calibration reference**: V2 supports zero-reference calibration (raw counts minus
   offset). Multi-point calibration configurable but requires user-supplied reference data.

7. **No medical-grade alarms**: Alerts are experimental indicators only, labeled as POSSIBLE
   CAUSES. Never confirm faults or diagnose conditions.

8. **Timestamp validation enforced**: Out-of-order and duplicate timestamps are rejected,
   not silently accepted. Ensures data integrity in analysis windows.

## Troubleshooting

### Common Errors

| Problem | Fix |
|---------|-----|
| `Cannot reach the backend` | Terminal 1 must show `Uvicorn running on http://127.0.0.1:8001`; open http://localhost:8001/api/health |
| `Port 8001 busy` | `Get-NetTCPConnection -LocalPort 8001 \| Select-Object OwningProcess` then stop process |
| `Port 5174 busy` | Vite picks the next port; use the URL it prints |
| `npm errors about Node version` | Install Node.js LTS (22.x) from nodejs.org |
| `Hardware bridge: serial port not found` | Check ESP32 is connected; use `--list-ports` to discover actual COM port |
| `Emulator data not arriving` | Ensure OpenVentSim is running at http://localhost:3000; enable ventilation in emulator |
| `Hardware shows RAW SENSOR DATA` | Configure calibration via `POST /api/v2/hardware/calibration` or supply zero_reference |
| `Emulator shows no data` | Check emulator is ventilation-enabled; verify bridge can reach http://localhost:3000/api/state |
| `Events not generating` | Ensure sufficient readings for baseline establishment (≥20 valid readings) |
| `Duplicate event IDs` | V2 enforces timestamp ordering; check for out-of-order readings in bridge output |
| `V2 backend won't start` | Verify Python venv is activated; check all imports in .py files |

### Serial Port Troubleshooting (Hardware)

1. **COM port not found**: Run `python ..\bridges\hardware_bridge.py --list-ports` from `backend` to discover the actual port
2. **Baud rate mismatch**: Ensure ESP32 firmware and bridge agree on baud rate (default 115200)
3. **Garbage in serial monitor**: Ensure ESP32 sends lines matching `HX710B_RAW=<int>,POT_RAW=<int>`
4. **Esp32 keeps resetting**: Check USB power; add external power to breadboard if needed
5. **No readings despite connected bridge**: Verify ESP32 is powered and running firmware

### Emulator Troubleshooting

1. **Emulator won't start**: `npm install` then `npm run dev` in open-vent-sim directory
2. **/api/state endpoint not found**: Ensure running with `npm run dev` (Vite dev server), not `npm run build`
3. **Emulator shows no ventilation**: Select a ventilation mode and ensure `isVentilationActive` is true
4. **Parameters missing from dashboard**: Check bridge logs for validation errors (missing fields, bad values)
5. **Timestamps out of order**: This should not happen with the bridge; check emulator clock sync

## Development Notes

### Adding New Parameters

To add a new parameter to V2:

1. **`backend/app/parameters.py`**: Add a `ParamDef` entry with key, label, unit, min_abs_delta, group
2. **`backend/app/validation.py`**: Ensure the parameter is handled in `validate_reading()`
3. **`frontend/src/types.ts`**: Add to `SourceStatus` or `Reading` if needed
4. **`frontend/src/lib/format.ts`**: Add unit handling in `digitsFor()` if needed
5. **Frontend panels**: Reference the new parameter key in LiveTiles, TrendChart, or EmulatorTelemetry

### Adding New Detection Patterns

To add new anomaly detection patterns:

1. **`backend/app/analysis/engine.py`**: Modify `_decide()` or add new state transition logic
2. **`backend/app/analysis/differentiation.py`**: Add new cause patterns in `differentiate()`
3. **`frontend/src/components/TrendChart.tsx`**: Add visual indicators for new pattern types

### Calibration Subsystem

V2's calibration is intentionally configurable because:

- The HX710B transducer model, range, and conversion formula are NOT assumed
- Without proper calibration constants, displaying counts as cmH2O would be misleading
- Users must supply zero-reference and optionally multi-point calibration data
- V2 explicitly shows raw counts when calibration is unavailable, with clear labeling

When calibration is supplied:
- Scale: `pressure_cmh2o = (raw - zero_reference) * scale + offset`
- Two-point: a linear fit over the supplied `(raw, cmh2o)` points provides scale and offset
- Calibration is stored in the database (`calibration` table) and applies to new hardware frames only
- Calibration metadata (version, points) is exposed in `calibration_status`

## License

Educational prototype. Based on VentilatorIntelligence V1 (same educational non-clinical license).
Do not use for patient monitoring, clinical decisions, or real ventilator control.