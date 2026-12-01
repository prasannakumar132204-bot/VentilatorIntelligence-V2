import type { EventItem, Meta, NotificationItem, Reading, SourceStatus } from './types'

// Empty base = same origin (Vite dev proxy or backend-served build).
const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* keep status text */
    }
    throw new Error(`${res.status} ${detail}`)
  }
  return res.json() as Promise<T>
}

const post = <T,>(path: string, body: unknown = {}) =>
  req<T>(path, { method: 'POST', body: JSON.stringify(body) })

export const api = {
  meta: () => req<Meta>('/api/meta'),
  sources: () => req<SourceStatus[]>('/api/sources'),
  readings: (source: string, limit = 300) =>
    req<Reading[]>(`/api/readings?source=${encodeURIComponent(source)}&limit=${limit}`),
  events: (source?: string) =>
    req<EventItem[]>(`/api/events${source ? `?source=${encodeURIComponent(source)}` : ''}`),
  eventReadings: (id: number) => req<Reading[]>(`/api/events/${id}/readings`),
  ack: (id: number, technician: string, note: string) =>
    post<EventItem>(`/api/events/${id}/ack`, { technician, note }),
  notifications: (sinceId: number) =>
    req<NotificationItem[]>(`/api/notifications?since_id=${sinceId}`),

  // V2-specific endpoints
  ingestHardware: (body: {
    hx710b_raw: number
    pot_raw: number
    timestamp?: number
    mode?: string
  }) => post('/api/v2/ingest/hardware', body),
  ingestOpenVent: (body: { readings: Array<Record<string, unknown>> }) =>
    post('/api/v2/ingest/openvent', body),
  openventState: (body: Record<string, unknown>) =>
    post<{ accepted: boolean; reading?: unknown; reason?: string }>('/api/v2/openvent/state', body),
  hardwareStatus: () =>
    req<{ connected: boolean; reading_count: number; error_count: number; calibration?: unknown }>(
      '/api/v2/hardware/status',
    ),
  hardwareCalibration: () => req<Record<string, unknown>>('/api/v2/hardware/calibration'),
  setHardwareCalibration: (body: {
    has_calibration: boolean
    zero_reference?: number | null
    calibration_points?: Array<{ raw: number; cmh2o: number }>
    scale?: number | null
    offset?: number
  }) => post('/api/v2/hardware/calibration', body),
  openventStatus: () =>
    req<{ connected: boolean; reading_count: number; error_count: number }>('/api/v2/openvent/status'),
  setOpenVentCalibration: (body: { has_calibration: boolean }) =>
    post('/api/v2/openvent/calibration', body),
}
