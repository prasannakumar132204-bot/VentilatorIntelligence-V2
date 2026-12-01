import type { AlertState, EventItem, Reading } from '../types'

export const STATE_INFO: Record<AlertState, { label: string; icon: string; tone: string; help: string }> = {
  NORMAL: { label: 'Normal', icon: '✓', tone: 'good', help: 'All parameters within the baseline range for this mode.' },
  OBSERVING: { label: 'Observing', icon: '◔', tone: 'neutral', help: 'Isolated deviation seen; waiting for persistent evidence before alerting.' },
  ABNORMAL_TREND: { label: 'Abnormal trend', icon: '▲', tone: 'warning', help: 'A parameter has been persistently abnormal for the configured time.' },
  POSSIBLE_FAULT: { label: 'Possible fault', icon: '!', tone: 'critical', help: 'Two or more related parameters persistently abnormal. Unverified – investigate.' },
  INSUFFICIENT_DATA: { label: 'Insufficient data', icon: '?', tone: 'muted', help: 'Baseline not ready, data stale, or too many invalid readings to assess.' },
  DATA_SOURCE_DISCONNECTED: { label: 'Data source disconnected', icon: '⨯', tone: 'serious', help: 'No readings arriving. No conclusions are drawn from missing data.' },
  RECOVERING: { label: 'Recovering', icon: '↺', tone: 'info', help: 'Values returning toward baseline; must hold before returning to Normal.' },
}

export const HARDWARE_PARAM_KEYS = [
  'airway_pressure_kpa',
  'flow_rate_l_min',
  'volume_total_ml',
  'sensor_tidal_volume_ml',
  'hx710b_raw',
  'pressure_cmh2o',
  'pot_raw',
]
export const OPENVENT_PARAM_KEYS = [
  'peak_inspiratory_pressure',
  'plateau_pressure',
  'peep',
  'mean_airway_pressure',
  'tidal_volume',
  'respiration_rate',
  'minute_ventilation',
  'peak_inspiratory_flow',
  'end_tidal_co2',
  'leak_fraction',
]

export const STATE_ORDER: AlertState[] = [
  'NORMAL', 'OBSERVING', 'ABNORMAL_TREND', 'POSSIBLE_FAULT', 'RECOVERING', 'INSUFFICIENT_DATA', 'DATA_SOURCE_DISCONNECTED',
]

export function fmtTime(ts: number | null | undefined): string {
  if (ts == null) return '—'
  return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function fmtDateTime(ts: number | null | undefined): string {
  if (ts == null) return '—'
  return new Date(ts * 1000).toLocaleString([], { dateStyle: 'short', timeStyle: 'medium' })
}

export function fmtNum(v: unknown, digits = 1): string {
  return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(digits) : '—'
}

export function digitsFor(unit: string): number {
  if (unit === 'kPa') return 3
  if (unit === 'fraction') return 2
  if (unit === 'counts' || unit === 'ADC') return 0
  if (unit === 'mL' || unit === 'breaths/min' || unit === 'mmHg') return 0
  return 1
}

export interface Interval {
  eventId: number
  start: number
  end: number
  state: AlertState
  open: boolean
  params: string[]
}

/**
 * Abnormal intervals to highlight on the graphs. They come straight from stored fault
 * events (onset_ts = timestamp of the stored reading where the abnormality began;
 * end_ts = when values returned to the recovery band, or the newest reading if still open),
 * so the shading and the alert evidence describe the same stored readings.
 */
export function abnormalIntervals(events: EventItem[], latestTs: number | null): Interval[] {
  return events
    .filter((e) => e.kind === 'FAULT_TREND' && e.onset_ts != null)
    .map((e) => {
      const open = e.closed_at == null
      const end = e.end_ts ?? (open ? latestTs ?? e.onset_ts! : e.evidence?.latest_ts ?? e.onset_ts!)
      return {
        eventId: e.id,
        start: e.onset_ts!,
        end: Math.max(end, e.onset_ts!),
        state: e.state,
        open,
        params: e.explanation?.affected_parameters ?? Object.keys(e.evidence?.parameters ?? {}),
      }
    })
}

/** Intervals relevant to one parameter (events that list it as affected). */
export function intervalsForParam(intervals: Interval[], param: string): Interval[] {
  return intervals.filter((i) => i.params.includes(param))
}

/** Chart rows: only stored readings with a timestamp; invalid values stay null (gaps, never interpolated). */
export function chartRows(readings: Reading[], param: string) {
  return readings
    .filter((r) => r.ts != null)
    .map((r) => ({
      id: r.id,
      ts: r.ts as number,
      value: typeof r[param] === 'number' ? (r[param] as number) : null,
      abnormal: r.abnormal?.[param]?.direction ?? null,
      quality: r.quality,
    }))
}