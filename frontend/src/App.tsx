import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'
import type { EventItem, Meta, NotificationItem, Reading, SourceStatus } from './types'
import {
  HARDWARE_PARAM_KEYS,
  OPENVENT_PARAM_KEYS,
  abnormalIntervals,
  fmtDateTime,
} from './lib/format'
import { TrendChart } from './components/TrendChart'
import {
  CalibrationPanel,
  EmulatorStatusPanel,
  EventHistory,
  HardwareStatusPanel,
  Investigation,
  LiveTiles,
  NotificationsPanel,
  StateBadge,
  StatePanel,
  OverviewPanel,
  QualityPanel,
} from './components/Panels'
import { TechnicianDashboard } from './components/TechnicianDashboard'
import HardwareTelemetry from './components/HardwareTelemetry'
import EmulatorTelemetry from './components/EmulatorTelemetry'

const POLL_MS = 1500
type View = 'overview' | 'hardware' | 'openvent' | 'technician'

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null)
  const [sources, setSources] = useState<SourceStatus[]>([])
  const [view, setView] = useState<View>('overview')
  const [readings, setReadings] = useState<Reading[]>([])
  const [events, setEvents] = useState<EventItem[]>([])
  const [allEvents, setAllEvents] = useState<EventItem[]>([])
  const [notes, setNotes] = useState<NotificationItem[]>([])
  const [selected, setSelected] = useState<number | null>(null)
  const [backendError, setBackendError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const lastNoteId = useRef<number | null>(null)
  const viewRef = useRef(view)

  const dataSource = view === 'openvent' ? 'openvent' : 'hardware'

  useEffect(() => {
    viewRef.current = view
  }, [view])

  useEffect(() => {
    api.meta().then(setMeta).catch((err) => setBackendError(String(err)))
  }, [])

  const poll = useCallback(async () => {
    const requestedView = view
    try {
      const [nextSources, nextReadings, nextEvents, everyEvent] = await Promise.all([
        api.sources(),
        view === 'overview' ? Promise.resolve<Reading[]>([]) : api.readings(dataSource, 300),
        view === 'overview' ? Promise.resolve<EventItem[]>([]) : api.events(dataSource),
        api.events(),
      ])
      if (viewRef.current !== requestedView) return
      setSources(nextSources)
      setReadings(nextReadings)
      setEvents(nextEvents)
      setAllEvents(everyEvent)

      const fresh = await api.notifications(lastNoteId.current ?? 0)
      if (fresh.length) {
        const firstLoad = lastNoteId.current === null
        lastNoteId.current = fresh[fresh.length - 1].id
        setNotes((previous) => [...previous, ...fresh].slice(-200))
        if (!firstLoad && 'Notification' in window && Notification.permission === 'granted') {
          for (const notification of fresh) {
            new Notification(notification.title, {
              body: notification.body.slice(0, 300),
              tag: `vi-${notification.id}`,
            })
          }
        }
      } else if (lastNoteId.current === null) {
        lastNoteId.current = 0
      }
      setBackendError(null)
    } catch (err) {
      setBackendError(String(err))
    }
  }, [view, dataSource])

  useEffect(() => {
    poll()
    const timer = window.setInterval(poll, POLL_MS)
    return () => window.clearInterval(timer)
  }, [poll])

  const src = sources.find((source) => source.source === view)
  const latest = readings.length ? readings[readings.length - 1] : undefined
  const latestTs = useMemo(() => {
    for (let i = readings.length - 1; i >= 0; i--) {
      if (readings[i].ts != null) return readings[i].ts
    }
    return null
  }, [readings])
  const intervals = useMemo(() => abnormalIntervals(events, latestTs), [events, latestTs])
  const faultEvents = events.filter((event) => event.kind === 'FAULT_TREND')
  const selectedEvent =
    faultEvents.find((event) => event.id === selected) ??
    faultEvents.find((event) => event.closed_at == null) ??
    faultEvents[0] ??
    null

  const chooseView = (next: View) => {
    setView(next)
    setReadings([])
    setEvents([])
    setSelected(null)
  }

  const sourceParams = view === 'hardware' ? HARDWARE_PARAM_KEYS : OPENVENT_PARAM_KEYS
  const params = useMemo(
    () =>
      meta
        ? meta.parameters.filter(
            (param) =>
              sourceParams.includes(param.key) &&
              (view !== 'hardware' || !latest || typeof latest[param.key] === 'number'),
          )
        : [],
    [meta, sourceParams, view, latest],
  )

  if (!meta) {
    return (
      <main className="boot">
        <h1>VentilatorIntelligence V2</h1>
        <p>{backendError ? `Cannot reach the backend: ${backendError}` : 'Connecting to backend…'}</p>
        <p className="muted small">
          Start it with: <code>python -m uvicorn app.main:app --host 127.0.0.1 --port 8001</code>
          {' '}(see README).
        </p>
      </main>
    )
  }

  const sourceLabel = view === 'hardware' ? 'HARDWARE' : 'EMULATOR'

  return (
    <div className="app">
      <header className="top">
        <div>
          <h1>VentilatorIntelligence V2</h1>
          <p className="disclaimer" role="note">⚠ {meta.disclaimer}</p>
        </div>
        <nav className="source-tabs" aria-label="Data source">
          <button className={view === 'overview' ? 'active' : ''} onClick={() => chooseView('overview')}>
            <span className="src-tag">OVERVIEW</span>
          </button>
          <button
            className={view === "technician" ? "active" : ""}
            onClick={() => chooseView("technician")}
          >
            <span className="src-tag">TECHNICIAN</span>
          </button>
          {sources.map((source) => (
            <button
              key={source.source}
              className={source.source === view ? 'active' : ''}
              onClick={() => chooseView(source.source as View)}
            >
              <span className={`dot ${source.connected ? 'dot-on' : 'dot-off'}`} aria-hidden="true" />
              <span className={`src-tag ${source.is_hardware ? 'hardware' : 'emulator'}`}>
                {source.label}
              </span>
              <StateBadge state={source.state} />
            </button>
          ))}
        </nav>
      </header>

      {backendError && (
        <div className="banner banner-error">
          Backend unreachable: {backendError}. Showing the last received data.
        </div>
      )}
      {actionError && (
        <div className="banner banner-error" onClick={() => setActionError(null)}>
          Action failed: {actionError} (click to dismiss)
        </div>
      )}

      {view === 'overview' && (
        <div className="layout">
          <div className="col-main">
            <OverviewPanel
              sources={sources}
              meta={meta}
              onSourceSelect={(source) => chooseView(source as View)}
            />
            <EventHistory
              events={allEvents}
              selected={selected}
              onSelect={(id) => {
                const event = allEvents.find((candidate) => candidate.id === id)
                if (event) {
                  if (event.source !== view) chooseView(event.source as View)
                  setSelected(id)
                }
              }}
            />
          </div>
          <aside className="col-side">
            <NotificationsPanel items={notes} emailConfigured={meta.email_configured} />
          </aside>
        </div>
      )}

      {view !== 'overview' && !src && (
        <section className="panel">
          <h2>Connecting to source…</h2>
          <p className="small muted">
            Waiting for source status from the backend. The backend must be running on port 8001.
          </p>
        </section>
      )}

      {view === 'hardware' && src && (
        <div className="layout">
          <div className="col-main">
            <StatePanel src={src} />
            <LiveTiles meta={meta} src={src} latest={latest} params={params} />
            <HardwareTelemetry readings={readings} connected={src.connected} />
            <section className="panel">
              <div className="panel-head">
                <h2>Trends</h2>
                <span className="small muted">
                  Last {readings.length} stored readings · dashed = baseline · shaded = event
                  interval · red dots = flagged readings
                </span>
              </div>
              <div className="charts">
                {params.map((param) => (
                  <TrendChart
                    key={param.key}
                    param={param}
                    readings={readings}
                    baseline={src.baseline?.[param.key]?.median}
                    intervals={intervals}
                    sourceLabel={sourceLabel}
                    isEmulator={false}
                    selectedEventId={selectedEvent?.id ?? null}
                  />
                ))}
              </div>
              <Investigation event={selectedEvent} meta={meta} onAck={poll} />
            </section>
            <HardwareStatusPanel src={src} />
            <NotificationsPanel items={notes} emailConfigured={meta.email_configured} />
          </div>
          <aside className="col-side">
            <section className="panel">
              <h2>Hardware details</h2>
              <div className="details">
                <div>
                  <span className="label">Airway pressure (reported)</span>
                  <strong>
                    {typeof latest?.airway_pressure_kpa === 'number'
                      ? latest.airway_pressure_kpa.toFixed(3) + ' kPa'
                      : '—'}
                  </strong>
                </div>
                <div>
                  <span className="label">Flow rate (reported)</span>
                  <strong>
                    {typeof latest?.flow_rate_l_min === 'number'
                      ? latest.flow_rate_l_min.toFixed(1) + ' L/min'
                      : '—'}
                  </strong>
                </div>
                <div>
                  <span className="label">Cumulative volume (reported)</span>
                  <strong>
                    {typeof latest?.volume_total_ml === 'number'
                      ? latest.volume_total_ml.toLocaleString() + ' mL'
                      : '—'}
                  </strong>
                </div>
                <div>
                  <span className="label">Tidal volume (reported)</span>
                  <strong>
                    {typeof latest?.sensor_tidal_volume_ml === 'number'
                      ? latest.sensor_tidal_volume_ml.toLocaleString() + ' mL'
                      : '—'}
                  </strong>
                </div>
                <div>
                  <span className="label">Ventilator report</span>
                  <strong>
                    {typeof latest?.reported_state === 'string' ? latest.reported_state : '—'}
                    {' · '}
                    {typeof latest?.reported_alarm === 'string'
                      ? 'ALARM ' + latest.reported_alarm
                      : 'No alarm status'}
                  </strong>
                </div>
                {typeof latest?.hx710b_raw === 'number' && (
                  <div>
                    <span className="label">HX710B raw count</span>
                    <strong>{latest.hx710b_raw.toLocaleString()}</strong>
                  </div>
                )}
                {typeof latest?.pot_raw === 'number' && (
                  <div>
                    <span className="label">Potentiometer ADC</span>
                    <strong>{latest.pot_raw.toLocaleString()}</strong>
                  </div>
                )}
                {typeof latest?.pressure_cmh2o === 'number' && (
                  <div>
                  <span className="label">Calibrated pressure</span>
                  <strong>
                    {typeof latest?.pressure_cmh2o === 'number'
                      ? `${latest.pressure_cmh2o.toFixed(2)} cmH2O`
                      : '—'}
                  </strong>
                  {latest?.calibrated === false && (
                    <span className="muted small">(raw counts — not calibrated)</span>
                  )}
                  </div>
                )}
                <div>
                  <span className="label">Connection state</span>
                  <strong>{src.connected ? 'Connected' : 'Disconnected'}</strong>
                </div>
                <div>
                  <span className="label">Last reading</span>
                  <strong>
                    {src.seconds_since_last_reading != null
                      ? `${src.seconds_since_last_reading.toFixed(0)} s ago`
                      : '—'}
                  </strong>
                </div>
                <div>
                  <span className="label">Stored readings</span>
                  <strong>{src.reading_count ?? readings.length}</strong>
                </div>
              </div>
            </section>
            <QualityPanel src={src} />
            <CalibrationPanel src={src} onChanged={poll} />
          </aside>
        </div>
      )}

      {view === 'openvent' && src && (
        <div className="layout">
          <div className="col-main">
            <StatePanel src={src} />
            <LiveTiles meta={meta} src={src} latest={latest} params={params} />
            <EmulatorTelemetry src={src} meta={meta} />
            <section className="panel">
              <div className="panel-head">
                <h2>Trends</h2>
                <span className="small muted">
                  Last {readings.length} stored readings · dashed = baseline · shaded = event
                  interval · red dots = flagged readings
                </span>
              </div>
              <div className="charts">
                {params.map((param) => (
                  <TrendChart
                    key={param.key}
                    param={param}
                    readings={readings}
                    baseline={src.baseline?.[param.key]?.median}
                    intervals={intervals}
                    sourceLabel={sourceLabel}
                    isEmulator
                    selectedEventId={selectedEvent?.id ?? null}
                  />
                ))}
              </div>
              <Investigation event={selectedEvent} meta={meta} onAck={poll} />
              <EmulatorStatusPanel src={src} />
            </section>
            <EmulatorStatusPanel src={src} />
          </div>
          <aside className="col-side">
            <section className="panel">
              <h2>Emulator details</h2>
              <div className="details">
                <div>
                  <span className="label">Emulator connection</span>
                  <strong>{src.connected ? 'Connected' : 'Disconnected'}</strong>
                </div>
                <div>
                  <span className="label">Last reading</span>
                  <strong>
                    {src.seconds_since_last_reading != null
                      ? `${src.seconds_since_last_reading.toFixed(0)} s ago`
                      : 'No readings yet'}
                  </strong>
                </div>
                <div>
                  <span className="label">Emulator mode</span>
                  <strong>{src.mode ?? '—'}</strong>
                </div>
                <div>
                  <span className="label">Parameters received</span>
                  <strong>
                    {latest
                      ? OPENVENT_PARAM_KEYS.filter((key) => typeof latest[key] === 'number').length + ' parameters'
                      : '—'}
                  </strong>
                </div>
                <div>
                  <span className="label">Stored readings</span>
                  <strong>{src.reading_count ?? readings.length}</strong>
                </div>
                <div>
                  <span className="label">Latest stored at</span>
                  <strong>{latest?.ts != null ? fmtDateTime(latest.ts) : '—'}</strong>
                </div>
              </div>
            </section>
            <QualityPanel src={src} />
            <NotificationsPanel items={notes} emailConfigured={meta.email_configured} />
          </aside>
        </div>
      )}

      {view !== 'overview' && (
        <EventHistory
          events={allEvents}
          selected={selectedEvent?.id ?? null}
          onSelect={(id) => {
            const event = allEvents.find((candidate) => candidate.id === id)
            if (event) {
              if (event.source !== view) chooseView(event.source as View)
              setSelected(id)
            }
          }}
        />
      )}

      {view === 'technician' && (
        <TechnicianDashboard
          sources={sources}
          meta={meta}
          events={events}
          allEvents={allEvents}
          notes={notes}
        />
      )}

      <footer className="muted small">
        Educational prototype · No clinical validation · No confidence scores are computed ·
        Trend: {String(meta.config.trend_persist_s)} s · Possible fault:{' '}
        {String(meta.config.fault_persist_s)} s · Recovery: {String(meta.config.recovery_s)} s
      </footer>
    </div>
  )
}