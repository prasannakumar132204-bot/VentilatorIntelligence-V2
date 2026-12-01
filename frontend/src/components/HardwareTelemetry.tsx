import type { Reading } from '../types'

function asNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function format(value: number | null, digits = 1): string {
  return value == null ? '—' : value.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

export default function HardwareTelemetry({
  readings,
  connected,
}: {
  readings: Reading[]
  connected: boolean
}) {
  const latest = readings[readings.length - 1]
  const state = typeof latest?.reported_state === 'string' ? latest.reported_state : null
  const alarm = typeof latest?.reported_alarm === 'string' ? latest.reported_alarm : null
  const reportIsActive =
    (state != null && !['NORMAL', 'OK', 'IDLE'].includes(state.toUpperCase())) ||
    (alarm != null && ['ON', 'ACTIVE', 'TRUE', '1'].includes(alarm.toUpperCase()))

  const metrics = [
    {
      label: 'Airway pressure',
      value: format(asNumber(latest?.airway_pressure_kpa), 3) + ' kPa',
      detail: 'Reported directly by the sensor',
    },
    {
      label: 'Flow rate',
      value: format(asNumber(latest?.flow_rate_l_min), 1) + ' L/min',
      detail: 'Reported directly by the sensor',
    },
    {
      label: 'Cumulative volume',
      value: format(asNumber(latest?.volume_total_ml), 0) + ' mL',
      detail: 'Displayed as reported; not anomaly-scored',
    },
    {
      label: 'Tidal volume (sensor report)',
      value: format(asNumber(latest?.sensor_tidal_volume_ml), 0) + ' mL',
      detail: 'Displayed exactly as received',
    },
  ]

  if (asNumber(latest?.hx710b_raw) != null) {
    metrics.push({
      label: 'HX710B raw count',
      value: format(asNumber(latest?.hx710b_raw), 0),
      detail: 'Raw count; not calibrated',
    })
  }
  if (asNumber(latest?.pot_raw) != null) {
    metrics.push({
      label: 'Potentiometer ADC',
      value: format(asNumber(latest?.pot_raw), 0),
      detail: 'Raw ADC count',
    })
  }

  return (
    <section className="panel hardware-panel">
      <div className="panel-head">
        <div>
          <h2>Hardware measurements</h2>
          <span className="small muted">
            {typeof latest?.reported_source === 'string' ? latest.reported_source + ' · ' : ''}
            USB serial → V2 backend · {readings.length} recent frames
          </span>
        </div>
        <span className={'hardware-status ' + (connected ? 'online' : 'offline')}>
          {connected ? 'LIVE DATA' : latest ? 'STALE DATA' : 'WAITING FOR DATA'}
        </span>
      </div>

      <div className="hardware-values">
        {metrics.map((metric) => (
          <div className="hardware-value" key={metric.label}>
            <span>{metric.label}</span>
            <strong>{metric.value}</strong>
            <small>{metric.detail}</small>
          </div>
        ))}
      </div>

      <div className={'hardware-report ' + (reportIsActive ? 'alert' : 'normal')} aria-live="polite">
        <div>
          <span className="small muted">Ventilator-reported state</span>
          <div><strong>{state || 'Waiting for status'}</strong></div>
        </div>
        <div>
          <span className="small muted">Ventilator-reported alarm</span>
          <div><strong>{alarm ? 'ALARM ' + alarm : 'Not reported'}</strong></div>
        </div>
        {reportIsActive && (
          <strong className="warn-text">Possible hardware fault reported</strong>
        )}
      </div>

      <p className="small muted hardware-disclaimer">
        Sensor values and status are displayed as received. Possible faults are unconfirmed
        indications for this educational prototype, not clinical alarms.
      </p>
    </section>
  )
}
