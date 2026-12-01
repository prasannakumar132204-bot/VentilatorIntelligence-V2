import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import type { Meta, Reading, SourceStatus } from '../types'
import { OPENVENT_PARAM_KEYS, digitsFor, fmtNum, fmtTime } from '../lib/format'

interface SeriesPoint {
  ts: number
  value: number
}

function ParameterHistoryGraph({
  data,
  label,
  unit,
}: {
  data: SeriesPoint[]
  label: string
  unit: string
}) {
  if (data.length === 0) {
    return <p className="muted small">No stored values for this parameter yet.</p>
  }

  const values = data.map((point) => point.value)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = max - min || 1
  const points = data
    .map((point, index) => {
      const x = 8 + (index / Math.max(data.length - 1, 1)) * 584
      const y = 148 - ((point.value - min) / range) * 128
      return `${x},${y}`
    })
    .join(' ')

  return (
    <div className="hardware-graph">
      <div className="hardware-graph-heading">
        <span>
          {label} ({unit})
        </span>
        <span>{data.length} samples</span>
      </div>
      <svg viewBox="0 0 600 160" role="img" aria-label={`${label} stored readings graph`}>
        <line x1="8" y1="20" x2="592" y2="20" className="grid" />
        <line x1="8" y1="84" x2="592" y2="84" className="grid" />
        <line x1="8" y1="148" x2="592" y2="148" className="grid" />
        {data.length > 1 && (
          <polyline
            points={points}
            className="waveform-line"
            stroke="var(--series-1)"
            strokeWidth={2}
            fill="none"
          />
        )}
      </svg>
      <div className="hardware-graph-heading">
        <span>{fmtTime(data[0].ts)}</span>
        <span>{fmtTime(data[data.length - 1].ts)}</span>
      </div>
    </div>
  )
}

export default function EmulatorTelemetry({ src, meta }: { src: SourceStatus; meta: Meta }) {
  const [readings, setReadings] = useState<Reading[]>([])
  const [error, setError] = useState<string | null>(null)
  const [state, setState] = useState<'disconnected' | 'waiting' | 'connected'>('waiting')

  const refresh = useCallback(async () => {
    try {
      const rows = await api.readings('openvent', 60)
      setReadings(rows)
      setError(null)
      setState(rows.length > 0 ? 'connected' : 'waiting')
    } catch (err) {
      setError(String(err))
      setState('disconnected')
    }
  }, [])

  useEffect(() => {
    refresh()
    const timer = window.setInterval(refresh, 1500)
    return () => window.clearInterval(timer)
  }, [refresh])

  const latest = readings[readings.length - 1]
  const pressureHistory: SeriesPoint[] = readings
    .filter((reading) => typeof reading.peak_inspiratory_pressure === 'number' && reading.ts != null)
    .map((reading) => ({
      ts: reading.ts as number,
      value: reading.peak_inspiratory_pressure as number,
    }))

  const statusEntries = meta.parameters
    .filter((param) => OPENVENT_PARAM_KEYS.includes(param.key))
    .map((param) => {
      const status = src.param_status?.[param.key]
      const raw = latest?.[param.key]
      return {
        param,
        status,
        value: typeof raw === 'number' ? raw : status?.current ?? null,
      }
    })

  return (
    <section className="panel emulator-panel">
      <div className="panel-head">
        <h2>Emulator monitoring</h2>
        <span className="src-tag emulator">{src.label}</span>
      </div>

      <div className="emulator-status">
        <span
          className={
            state === 'connected'
              ? 'emulator-status online'
              : 'emulator-status offline'
          }
        >
          {state === 'disconnected'
            ? 'DISCONNECTED'
            : state === 'waiting'
              ? 'WAITING FOR EMULATOR'
              : 'CONNECTED'}
        </span>
        <span className="muted small">
          {src.seconds_since_last_reading != null
            ? `last reading ${src.seconds_since_last_reading.toFixed(0)} s ago`
            : 'no readings yet'}
        </span>
      </div>

      {error && <p className="small muted">Readings endpoint unavailable: {error}</p>}

      {latest ? (
        <div className="emulator-parameters">
          <h3>Latest emulator parameters</h3>
          <div className="parameters-grid">
            <div className="param-list">
              {statusEntries.map(({ param, status, value }) => {
                const unit = param.unit
                const baseline =
                  status?.baseline != null ? fmtNum(status.baseline, digitsFor(unit)) : '—'
                const direction = status?.direction
                return (
                  <div key={param.key} className="param-item">
                    <span className="param-label">{param.label}</span>
                    <span className="param-value">
                      {value != null ? fmtNum(value, digitsFor(unit)) : '—'} {unit}
                    </span>
                    <span className={direction ? `chip chip-${direction === 'up' ? 'warn' : 'crit'}` : 'muted'}>
                      {direction ? (direction === 'up' ? '▲' : '▼') : '—'}
                    </span>
                    <span className="muted small">baseline {baseline}</span>
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      ) : (
        <p className="small muted">
          No emulator readings yet. Start OpenVentSim, enable ventilation, and make sure the
          emulator is running on port 3000.
        </p>
      )}

      <div className="waveform-section">
        <h3>Stored peak pressure readings</h3>
        <ParameterHistoryGraph
          data={pressureHistory}
          label="Peak inspiratory pressure"
          unit="cmH2O"
        />
        <p className="small muted">
          This graph shows stored snapshot values, not a raw waveform. OpenVentSim exposes a
          single instantaneous waveform point, so no waveform is reconstructed here.
        </p>
      </div>

      <p className="small muted">
        Emulator values are simulation-derived. All parameters are labeled as EMULATOR source and
        are not physical measurements.
      </p>
    </section>
  )
}
