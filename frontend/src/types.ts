export type AlertState =
  | 'NORMAL'
  | 'OBSERVING'
  | 'ABNORMAL_TREND'
  | 'POSSIBLE_FAULT'
  | 'INSUFFICIENT_DATA'
  | 'DATA_SOURCE_DISCONNECTED'
  | 'RECOVERING'

export interface ParamMeta {
  key: string
  label: string
  unit: string
  min_abs_delta: number
  group: string
}

export interface Meta {
  disclaimer: string
  states: AlertState[]
  modes: string[]
  parameters: ParamMeta[]
  config: Record<string, number | boolean | string>
  email_configured: boolean
}

export interface ParamStatus {
  available: boolean
  persistent: boolean
  direction: 'up' | 'down' | null
  baseline?: number
  current?: number | null
  deviation?: number | null
  duration_s?: number
  onset_ts?: number | null
  onset_reading_id?: number | null
}

export interface CalibrationStatus {
  has_calibration: boolean
  pressure_available?: boolean
  basis?: string
  zero_reference?: number | null
  calibration_points?: Array<{ raw: number; cmh2o: number }>
  scale?: number | null
  offset?: number | null
  calibration_version: string
}

export interface SourceIntegration {
  name: string
  integration: string
  verified_in_this_build: boolean
  physical_hardware_verified?: boolean
  note: string
}

export interface QualitySummary {
  counts: { valid: number; partial: number; invalid: number }
  latest: {
    quality: 'valid' | 'partial' | 'invalid'
    quality_notes: string | null
    ts: number | null
    received_at: number
  } | null
}

export interface SourceStatus {
  source: string
  label: string
  is_hardware: boolean
  is_emulator: boolean
  is_synthetic: boolean
  state: AlertState
  state_reason: string
  mode?: string | null
  connected: boolean
  seconds_since_last_reading: number | null
  baseline?: Record<string, { median: number; sigma: number; n: number }> | null
  baseline_progress?: number | null
  baseline_required?: number
  param_status?: Record<string, ParamStatus>
  active_event_id?: number | null
  last_reading_ts?: number | null
  last_received_wall?: number | null
  reading_count?: number
  calibration_status?: CalibrationStatus
  quality?: QualitySummary
  integration?: SourceIntegration
  adapter?: Record<string, unknown>
}

export interface Reading {
  id: number
  source: string
  is_hardware: boolean
  is_emulator: boolean
  is_synthetic: boolean
  session_id: number | null
  mode: string | null
  ts: number | null
  received_at?: number
  quality: 'valid' | 'partial' | 'invalid'
  quality_notes: string | null
  abnormal: Record<string, { direction: 'up' | 'down'; deviation: number; z: number }>
  injected_fault: string | null
  calibrated?: boolean | null
  reported_source?: string | null
  reported_state?: string | null
  reported_alarm?: string | null
  [param: string]: unknown
}

export interface EventItem {
  id: number
  source: string
  is_hardware: boolean
  is_emulator: boolean
  is_synthetic: boolean
  kind: 'FAULT_TREND' | 'DATA_SOURCE' | 'MODE_CHANGE'
  state: AlertState
  status: string
  title: string
  opened_at: number
  updated_at: number
  closed_at: number | null
  onset_ts: number | null
  end_ts: number | null
  first_reading_id: number | null
  last_reading_id: number | null
  evidence: any
  explanation: any
  possible_causes?: string | null
  recommended_inspection?: string | null
  resolution: string | null
  acknowledged_by: string | null
  acknowledged_at: number | null
  ack_note: string | null
}

export interface NotificationItem {
  id: number
  event_id: number | null
  source: string
  is_hardware: boolean
  is_emulator: boolean
  is_synthetic: boolean
  created_at: number
  level: 'advisory' | 'warning' | 'info'
  title: string
  body: string
  email_status: string
}

export interface HardwareTelemetry {
  timestamp: number
  hx710b_raw: number | null
  pot_raw: number | null
  calibrated: boolean
  pressure_cmh2o?: number | null
}
