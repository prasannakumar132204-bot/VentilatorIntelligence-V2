import { useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import type {
  AlertState,
  EventItem,
  Meta,
  NotificationItem,
  ParamMeta,
  Reading,
  SourceStatus,
} from '../types'
import { STATE_INFO, STATE_ORDER, digitsFor, fmtDateTime, fmtNum, fmtTime } from '../lib/format'

export function StateBadge({ state, large = false }: { state: AlertState; large?: boolean }) {
  const info = STATE_INFO[state] ?? STATE_INFO.INSUFFICIENT_DATA
  return (
    <span className={`badge tone-${info.tone} ${large ? 'badge-lg' : ''}`} title={info.help}>
      <span aria-hidden="true" className="badge-icon">{info.icon}</span>
      {info.label}
    </span>
  )
}

export function StatePanel({ src }: { src: SourceStatus }) {
  const info = STATE_INFO[src.state] ?? STATE_INFO.INSUFFICIENT_DATA
  return (
    <section className="panel state-panel" aria-live="polite">
      <div className="state-head">
        <StateBadge state={src.state} large />
        <div>
          <div className="state-reason">{src.state_reason}</div>
          <div className="muted small">{info.help}</div>
        </div>
      </div>
      <ol className="state-strip" aria-label="Alert state machine">
        {STATE_ORDER.map((state) => (
          <li key={state} className={state === src.state ? `on tone-${STATE_INFO[state].tone}` : ''}>
            <span aria-hidden="true">{STATE_INFO[state].icon}</span> {STATE_INFO[state].label}
          </li>
        ))}
      </ol>
      {src.baseline == null && src.baseline_progress != null && (
        <div className="progress" aria-label="Baseline progress">
          <div
            style={{
              width: `${Math.min(100, (100 * src.baseline_progress) / (src.baseline_required || 1))}%`,
            }}
          />
          <span>
            Baseline {src.baseline_progress}/{src.baseline_required} readings
            ({src.mode ?? 'mode unknown'})
          </span>
        </div>
      )}
    </section>
  )
}

export function LiveTiles({
  meta,
  src,
  latest,
  params,
}: {
  meta: Meta
  src: SourceStatus
  latest?: Reading
  params?: ParamMeta[]
}) {
  const shown = params ?? meta.parameters
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Live measurements</h2>
        <span className="muted small">
          Last reading {fmtTime(latest?.ts as number | null)} · #{latest?.id ?? '—'} ·
          mode {latest?.mode ?? '—'} · quality {latest?.quality ?? '—'}
        </span>
      </div>
      <div className="tiles">
        {shown.map((param) => {
          const value = latest?.[param.key]
          const status = src.param_status?.[param.key]
          const flag = latest?.abnormal?.[param.key]
          const baseline = src.baseline?.[param.key]?.median
          return (
            <div key={param.key} className={`tile ${status?.persistent ? 'tile-alert' : flag ? 'tile-flag' : ''}`}>
              <div className="tile-label">{param.label}</div>
              <div className="tile-value">
                {fmtNum(value, digitsFor(param.unit))} <span className="tile-unit">{param.unit}</span>
              </div>
              <div className="tile-foot">
                {baseline != null ? (
                  <>baseline {fmtNum(baseline, digitsFor(param.unit))}</>
                ) : (
                  <span className="muted">no baseline</span>
                )}
                {status?.persistent && (
                  <span className="chip chip-crit">
                    persistent {status.direction === 'up' ? '▲' : '▼'}
                  </span>
                )}
                {!status?.persistent && flag && (
                  <span className="chip chip-warn">
                    flagged {flag.direction === 'up' ? '▲' : '▼'}
                  </span>
                )}
                {value == null && latest && <span className="chip">not reported</span>}
              </div>
            </div>
          )
        })}
      </div>
    </section>
  )
}

function IntegrationNote({ src }: { src: SourceStatus }) {
  if (!src.integration) return null
  return (
    <>
      <p>
        <b>{src.integration.name}</b> via {src.integration.integration}
      </p>
      <p className={src.integration.verified_in_this_build ? 'small' : 'small warn-text'}>
        {src.integration.note}
      </p>
    </>
  )
}

export function EmulatorInfo({ src }: { src: SourceStatus }) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Emulator connection</h2>
        <span className="src-tag emulator">{src.label}</span>
      </div>
      <IntegrationNote src={src} />
      <p className="small">
        Status: <b>{src.connected ? 'receiving data' : 'no data received'}</b>
        {src.seconds_since_last_reading != null && (
          <> · last reading {src.seconds_since_last_reading.toFixed(0)} s ago</>
        )}
      </p>
      {!src.connected && (
        <p className="small muted">Start the OpenVentSim emulator as described in the README.</p>
      )}
    </section>
  )
}

export function HardwareStatusPanel({ src }: { src: SourceStatus }) {
  const calibration = src.calibration_status
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Hardware status</h2>
        <span className="src-tag hardware">{src.label}</span>
      </div>
      <IntegrationNote src={src} />
      <p className="small">
        Status: <b>{src.connected ? 'Connected' : 'Disconnected'}</b>
        {src.seconds_since_last_reading != null && (
          <> · last reading {src.seconds_since_last_reading.toFixed(0)} s ago</>
        )}
      </p>
      <p className="small">
        Calibration:{' '}
        <b>{calibration?.pressure_available ? 'pressure conversion configured' : 'raw counts only'}</b>
        {calibration?.basis && calibration.basis !== 'none' ? ` (${calibration.basis})` : ''}
      </p>
      {!src.connected && <p className="small muted">Check the ESP32 serial connection and bridge process.</p>}
    </section>
  )
}

export function EmulatorStatusPanel({ src }: { src: SourceStatus }) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Emulator status</h2>
        <span className="src-tag emulator">{src.label}</span>
      </div>
      <IntegrationNote src={src} />
      <p className="small">
        Status: <b>{src.connected ? 'Connected' : 'Disconnected'}</b>
        {src.seconds_since_last_reading != null && (
          <> · last reading {src.seconds_since_last_reading.toFixed(0)} s ago</>
        )}
      </p>
      <p className="small muted">
        Values are simulation-derived. They are not physical measurements.
      </p>
      {!src.connected && <p className="small muted">Start the OpenVentSim dev server (port 3000).</p>}
    </section>
  )
}

export function QualityPanel({ src }: { src: SourceStatus }) {
  const quality = src.quality
  const counts = quality?.counts
  const total = counts ? counts.valid + counts.partial + counts.invalid : 0
  const latest = quality?.latest
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Data quality</h2>
        <span className="muted small">
          {src.seconds_since_last_reading != null
            ? `last frame ${src.seconds_since_last_reading.toFixed(1)} s ago`
            : 'no frames yet'}
        </span>
      </div>
      {counts && total > 0 ? (
        <div className="quality-grid">
          <div>
            <span className="label">Valid</span>
            <strong>{counts.valid}</strong>
          </div>
          <div>
            <span className="label">Partial</span>
            <strong>{counts.partial}</strong>
          </div>
          <div>
            <span className="label">Invalid</span>
            <strong className={counts.invalid ? 'warn-text' : ''}>{counts.invalid}</strong>
          </div>
        </div>
      ) : (
        <p className="small muted">No stored frames for this source yet.</p>
      )}
      {latest && (
        <p className="small">
          Latest frame: <b>{latest.quality}</b>
          {latest.quality_notes ? ` — ${latest.quality_notes}` : ''}
        </p>
      )}
      {src.baseline == null && src.baseline_progress != null && (
        <p className="small muted">
          Baseline {src.baseline_progress}/{src.baseline_required} valid frames
          {src.mode ? ` · mode ${src.mode}` : ''}
        </p>
      )}
      <p className="small muted">
        Invalid frames are stored with their quality notes but are excluded from analysis and charts.
      </p>
    </section>
  )
}

export function CalibrationPanel({
  src,
  onChanged,
}: {
  src: SourceStatus
  onChanged: () => void
}) {
  const cal = src.calibration_status
  const [scale, setScale] = useState('')
  const [zero, setZero] = useState('')
  const [offset, setOffset] = useState('')
  const [raw1, setRaw1] = useState('')
  const [p1, setP1] = useState('')
  const [raw2, setRaw2] = useState('')
  const [p2, setP2] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const run = async (action: () => Promise<unknown>, message: string) => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await action()
      setNotice(message)
      onChanged()
    } catch (exc) {
      setError(String(exc))
    } finally {
      setBusy(false)
    }
  }

  const saveScale = (event: FormEvent) => {
    event.preventDefault()
    const scaleValue = Number(scale)
    if (!Number.isFinite(scaleValue) || scaleValue === 0) {
      setError('Enter a non-zero scale in cmH2O per raw count.')
      return
    }
    const zeroValue = zero.trim() === '' ? null : Number(zero)
    const offsetValue = offset.trim() === '' ? 0 : Number(offset)
    if ((zeroValue != null && !Number.isFinite(zeroValue)) || !Number.isFinite(offsetValue)) {
      setError('Zero reference and offset must be numeric.')
      return
    }
    void run(
      () =>
        api.setHardwareCalibration({
          has_calibration: true,
          scale: scaleValue,
          zero_reference: zeroValue,
          offset: offsetValue,
        }),
      'Scale calibration saved.',
    )
  }

  const savePoints = (event: FormEvent) => {
    event.preventDefault()
    const values = [raw1, p1, raw2, p2].map(Number)
    if (!values.every((value) => Number.isFinite(value)) || values[0] === values[2]) {
      setError('Enter two numeric points with different raw counts.')
      return
    }
    void run(
      () =>
        api.setHardwareCalibration({
          has_calibration: true,
          calibration_points: [
            { raw: values[0], cmh2o: values[1] },
            { raw: values[2], cmh2o: values[3] },
          ],
        }),
      'Two-point calibration saved.',
    )
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Calibration</h2>
        <span className={`chip ${cal?.pressure_available ? 'chip-ok' : 'chip-warn'}`}>
          {cal?.pressure_available ? 'pressure enabled' : 'raw counts only'}
        </span>
      </div>
      <p className="small">
        {cal?.pressure_available
          ? `Pressure conversion is active (${cal.basis ?? 'configured'}).`
          : 'Raw counts are not pressure. Supply a scale or two reference points to enable cmH2O.'}
      </p>
      <p className="small muted">
        zero reference {cal?.zero_reference ?? '—'} · scale {cal?.scale ?? '—'} · offset{' '}
        {cal?.offset ?? 0} · points {cal?.calibration_points?.length ?? 0}
      </p>

      <form className="calibration-form" onSubmit={saveScale}>
        <label>
          Scale (cmH2O/count)
          <input value={scale} onChange={(event) => setScale(event.target.value)} inputMode="decimal" />
        </label>
        <label>
          Zero reference (counts)
          <input value={zero} onChange={(event) => setZero(event.target.value)} inputMode="numeric" />
        </label>
        <label>
          Offset (cmH2O)
          <input value={offset} onChange={(event) => setOffset(event.target.value)} inputMode="decimal" />
        </label>
        <button className="primary" type="submit" disabled={busy}>
          Save scale
        </button>
      </form>

      <details className="calibration-points">
        <summary>Two-point calibration</summary>
        <form className="calibration-form" onSubmit={savePoints}>
          <label>
            Raw 1
            <input value={raw1} onChange={(event) => setRaw1(event.target.value)} inputMode="numeric" />
          </label>
          <label>
            cmH2O 1
            <input value={p1} onChange={(event) => setP1(event.target.value)} inputMode="decimal" />
          </label>
          <label>
            Raw 2
            <input value={raw2} onChange={(event) => setRaw2(event.target.value)} inputMode="numeric" />
          </label>
          <label>
            cmH2O 2
            <input value={p2} onChange={(event) => setP2(event.target.value)} inputMode="decimal" />
          </label>
          <button type="submit" disabled={busy}>
            Save two points
          </button>
        </form>
      </details>

      <div className="controls">
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void run(
              () => api.setHardwareCalibration({ has_calibration: false }),
              'Calibration cleared; raw counts only.',
            )
          }
        >
          Clear calibration
        </button>
      </div>
      {error && <p className="small warn-text">{error}</p>}
      {notice && <p className="small">{notice}</p>}
      <p className="small muted">
        Calibration is stored on the backend and applies only to new hardware frames. It is never
        written to the ESP32.
      </p>
    </section>
  )
}

export function OverviewPanel({
  sources,
  meta,
  onSourceSelect,
}: {
  sources: SourceStatus[]
  meta: Meta
  onSourceSelect: (source: string) => void
}) {
  const hardwareSource = sources.find((s) => s.source === 'hardware')
  const emulatorSource = sources.find((s) => s.source === 'openvent')
  const [activeSource, setActiveSource] = useState<'hardware' | 'openvent' | null>(null)

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Overview</h2>
        <span className="muted small">Two independent pipelines · one backend</span>
      </div>
      <div className="overview-grid">
        <div className={`overview-card ${activeSource === 'hardware' ? 'active' : ''}`}>
          <div className="overview-header">
            <h3>HARDWARE MONITORING</h3>
            <span className={`status-dot ${hardwareSource?.connected ? 'dot-on' : 'dot-off'}`} />
          </div>
          <div className="overview-body">
            <p>{hardwareSource?.state_reason || 'Waiting for hardware data'}</p>
            <div>
              <strong>Latest reading:</strong>{' '}
              {hardwareSource?.last_reading_ts != null ? fmtTime(hardwareSource.last_reading_ts) : '—'}
              <br />
              <strong>Status:</strong> {hardwareSource?.connected ? 'Connected' : 'Disconnected'}
              <br />
              <strong>Calibration:</strong>{' '}
              {hardwareSource?.calibration_status?.pressure_available ? 'configured' : 'raw counts only'}
            </div>
          </div>
        </div>

        <div className={`overview-card ${activeSource === 'openvent' ? 'active' : ''}`}>
          <div className="overview-header">
            <h3>OPENVENTSIM MONITORING</h3>
            <span className={`status-dot ${emulatorSource?.connected ? 'dot-on' : 'dot-off'}`} />
          </div>
          <div className="overview-body">
            <p>{emulatorSource?.state_reason || 'Waiting for emulator data'}</p>
            <div>
              <strong>Mode:</strong> {emulatorSource?.mode ?? '—'}
              <br />
              <strong>Status:</strong> {emulatorSource?.connected ? 'Connected' : 'Disconnected'}
              <br />
              <strong>Source:</strong> simulation-derived
            </div>
          </div>
        </div>
      </div>

      <div className="summary-panel">
        <h3>System status</h3>
        <div className="summary-grid">
          <div className="summary-item">
            <strong>Hardware</strong>
            <span>{hardwareSource?.connected ? 'Online' : 'Offline'}</span>
          </div>
          <div className="summary-item">
            <strong>Emulator</strong>
            <span>{emulatorSource?.connected ? 'Online' : 'Offline'}</span>
          </div>
          <div className="summary-item">
            <strong>Backend</strong>
            <span>{meta ? 'Running' : 'Not reachable'}</span>
          </div>
        </div>
      </div>

      <div className="source-selector">
        <h3>Select monitoring segment</h3>
        <button
          className={activeSource === 'hardware' ? 'selected' : ''}
          onClick={() => {
            setActiveSource('hardware')
            onSourceSelect('hardware')
          }}
        >
          <span>Hardware monitoring</span>
          <span className="count">{hardwareSource?.reading_count ?? 0} readings</span>
        </button>
        <button
          className={activeSource === 'openvent' ? 'selected' : ''}
          onClick={() => {
            setActiveSource('openvent')
            onSourceSelect('openvent')
          }}
        >
          <span>OpenVentSim monitoring</span>
          <span className="count">{emulatorSource?.reading_count ?? 0} readings</span>
        </button>
      </div>
    </section>
  )
}

export function Investigation({
  event,
  meta,
  onAck,
}: {
  event: EventItem | null
  meta: Meta
  onAck: () => void
}) {
  const [technician, setTechnician] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (!event) {
    return (
      <section className="panel investigation">
        <h2>Investigation</h2>
        <p className="muted small">No fault event selected yet.</p>
      </section>
    )
  }

  const explanation = event.explanation ?? {}
  const evidenceParams: Record<string, any> = event.evidence?.parameters ?? {}
  const possibleCauses: string[] = (event.possible_causes ?? '')
    .split(' | ')
    .map((s) => s.trim())
    .filter(Boolean)
  const inspection: string[] = (event.recommended_inspection ?? '')
    .split(' | ')
    .map((s) => s.trim())
    .filter(Boolean)
  const observed: string[] = Array.isArray(explanation.observed_evidence)
    ? explanation.observed_evidence
    : []
  const alternatives: string[] = Array.isArray(explanation.alternative_explanations)
    ? explanation.alternative_explanations
    : []
  const limitations: string[] = Array.isArray(explanation.limitations)
    ? explanation.limitations
    : []
  const verification: string[] = Array.isArray(explanation.recommended_verification_steps)
    ? explanation.recommended_verification_steps
    : []
  const ventilatorReport = event.evidence?.ventilator_report
  const reportedFault = event.evidence?.reported_fault

  const submit = async (submitEvent: FormEvent) => {
    submitEvent.preventDefault()
    if (!technician.trim()) return
    setBusy(true)
    setError(null)
    try {
      await api.ack(event.id, technician.trim(), note.trim())
      setTechnician('')
      setNote('')
      onAck()
    } catch (exc) {
      setError(String(exc))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel investigation">
      <div className="panel-head">
        <h2>Investigation · event #{event.id}</h2>
        <span className="muted small">
          {event.source === 'hardware' ? 'HARDWARE' : 'EMULATOR'} · opened {fmtDateTime(event.opened_at)}
        </span>
      </div>
      <div className="inv-top">
        <StateBadge state={event.state} />
        <b>{event.title}</b>
        <span className="chip">{event.status}</span>
        {event.acknowledged_by && (
          <span className="chip">acknowledged by {event.acknowledged_by}</span>
        )}
      </div>

      {(ventilatorReport || reportedFault) && (
        <div className="hardware-report-detail">
          <h3>Ventilator-reported status</h3>
          {reportedFault?.reason && (
            <p><b>Possible fault reason:</b> {reportedFault.reason}</p>
          )}
          <p>
            Source: <b>{ventilatorReport?.source || 'SENSOR'}</b>
            {' · '}State: <b>{ventilatorReport?.state || '—'}</b>
            {' · '}Alarm: <b>{ventilatorReport?.alarm || '—'}</b>
          </p>
          <span className="muted small">This is the hardware's reported status, not a confirmed diagnosis.</span>
        </div>
      )}

      <div className="cause">
        <b>Possible causes (not confirmed)</b>
        {possibleCauses.length > 0 ? (
          <ul>
            {possibleCauses.map((cause) => (
              <li key={cause}>{cause}</li>
            ))}
          </ul>
        ) : (
          <p className="muted small">No cause text was stored for this event.</p>
        )}
      </div>

      {inspection.length > 0 && (
        <div>
          <h3>Recommended technical inspection</h3>
          <ul>
            {inspection.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}

      {observed.length > 0 && (
        <div>
          <h3>Observed evidence</h3>
          <ul>
            {observed.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="inv-grid">
        <div className="table-wrap">
          <h3>Affected parameters</h3>
          {Object.keys(evidenceParams).length === 0 ? (
            <p className="muted small">No per-parameter evidence stored.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Parameter</th>
                  <th>Baseline</th>
                  <th>Current</th>
                  <th>Deviation</th>
                  <th>Direction</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(evidenceParams).map(([key, value]) => {
                  const paramMeta = meta.parameters.find((p) => p.key === key)
                  const unit = paramMeta?.unit ?? ''
                  const digits = digitsFor(unit)
                  return (
                    <tr key={key}>
                      <td>{value?.label ?? paramMeta?.label ?? key}</td>
                      <td>{fmtNum(value?.baseline_median, digits)} {unit}</td>
                      <td>{fmtNum(value?.current_median, digits)} {unit}</td>
                      <td>{fmtNum(value?.deviation, digits)} {unit}</td>
                      <td>{value?.direction ?? '—'}</td>
                      <td>{value?.duration_s != null ? `${value.duration_s} s` : '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>

        <div>
          <h3>Alternative explanations</h3>
          {alternatives.length > 0 ? (
            <ul>{alternatives.map((item) => <li key={item}>{item}</li>)}</ul>
          ) : (
            <p className="muted small">None stored.</p>
          )}
          {verification.length > 0 && (
            <>
              <h3>Verification steps</h3>
              <ul>{verification.map((item) => <li key={item}>{item}</li>)}</ul>
            </>
          )}
          {limitations.length > 0 && (
            <>
              <h3>Limitations</h3>
              <ul>{limitations.map((item) => <li key={item}>{item}</li>)}</ul>
            </>
          )}
        </div>
      </div>

      <p className="small muted">
        These are possible technical causes, not confirmed faults or diagnoses. This prototype is
        not clinically validated.
      </p>

      {event.acknowledged_at ? (
        <p className="small">
          Acknowledged by <b>{event.acknowledged_by}</b> at {fmtDateTime(event.acknowledged_at)}
          {event.ack_note ? ` — ${event.ack_note}` : ''}
        </p>
      ) : (
        <form className="ack-form" onSubmit={submit}>
          <input
            value={technician}
            onChange={(e) => setTechnician(e.target.value)}
            placeholder="Technician name"
            maxLength={80}
            required
          />
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Optional note"
            maxLength={1000}
          />
          <button className="primary" type="submit" disabled={busy || !technician.trim()}>
            {busy ? 'Saving…' : 'Acknowledge event'}
          </button>
        </form>
      )}
      {error && <p className="small warn-text">{error}</p>}
    </section>
  )
}

export function EventHistory({
  events,
  selected,
  onSelect,
}: {
  events: EventItem[]
  selected: number | null
  onSelect: (id: number) => void
}) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Event history</h2>
        <span className="muted small">{events.length} stored events (both sources)</span>
      </div>
      <div className="table-wrap">
        <table className="history">
          <thead>
            <tr>
              <th>Time</th>
              <th>Source</th>
              <th>Kind</th>
              <th>State</th>
              <th>Status</th>
              <th>Title</th>
              <th>Ack</th>
            </tr>
          </thead>
          <tbody>
            {events.length === 0 && (
              <tr>
                <td colSpan={7} className="muted">No events yet.</td>
              </tr>
            )}
            {events.map((event) => (
              <tr
                key={event.id}
                className={event.id === selected ? 'sel' : ''}
                onClick={() => onSelect(event.id)}
              >
                <td>{fmtDateTime(event.opened_at)}</td>
                <td>{event.is_hardware ? 'HARDWARE' : 'EMULATOR'}</td>
                <td>{event.kind}</td>
                <td>{event.state}</td>
                <td>{event.status}</td>
                <td>{event.title}</td>
                <td>{event.acknowledged_by ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function NotificationsPanel({
  items,
  emailConfigured,
}: {
  items: NotificationItem[]
  emailConfigured: boolean
}) {
  const supported = typeof window !== 'undefined' && 'Notification' in window
  const [permission, setPermission] = useState<string>(
    supported ? Notification.permission : 'unsupported',
  )
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Technician notifications</h2>
        <span className="small muted">Email: {emailConfigured ? 'configured' : 'not configured'}</span>
      </div>
      <div className="controls">
        <span className="small">Browser notifications: <b>{permission}</b></span>
        <span className="small muted">
          Physical buzzer: unavailable · Email: {emailConfigured ? 'configured' : 'not configured'}
        </span>
        {supported && permission === 'default' && (
          <button onClick={() => Notification.requestPermission().then(setPermission)}>
            Enable browser notifications
          </button>
        )}
      </div>
      <ul className="notes">
        {items.length === 0 && <li className="muted">No notifications yet.</li>}
        {[...items].reverse().slice(0, 30).map((item) => (
          <li key={item.id} className={`note note-${item.level}`}>
            <div className="note-head">
              <b>{item.title}</b>
              <span className="muted small">
                {fmtDateTime(item.created_at)}
                {item.event_id ? ` · event #${item.event_id}` : ''}
              </span>
            </div>
            <pre className="note-body">{item.body}</pre>
            <span className="small muted">email: {item.email_status}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
