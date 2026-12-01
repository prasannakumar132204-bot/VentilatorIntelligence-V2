import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import type { EventItem, Meta, NotificationItem, SourceStatus } from '../types'
import { STATE_INFO, STATE_ORDER } from '../lib/format'
import { EventHistory, Investigation, NotificationsPanel } from './Panels'

interface TechnicianDashboardProps {
  sources: SourceStatus[]
  meta: Meta | null
  events: EventItem[]
  allEvents: EventItem[]
  notes: NotificationItem[]
}

export function TechnicianDashboard({
  sources,
  meta,
  events,
  allEvents,
  notes,
}: TechnicianDashboardProps) {
  const [selectedEvent, setSelectedEvent] = useState<number | null>(null)
  const [technician, setTechnician] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [filterSource, setFilterSource] = useState<'hardware' | 'openvent' | 'all'>('all')
  const [filterState, setFilterState] = useState<'all' | 'ACTIVE' | 'RECOVERING' | 'RESOLVED'>('all')

  // Filter events
  const filteredEvents = allEvents.filter((event) => {
    const sourceMatch = filterSource === 'all' ||
      (filterSource === 'hardware' ? event.is_hardware : !event.is_hardware)
    const stateMatch = filterState === 'all' || event.state === filterState
    return sourceMatch && stateMatch
  })

  const handleAck = async (eventId: number) => {
    setBusy(true)
    setError(null)
    try {
      await api.ack(eventId, technician.trim(), note.trim())
      setTechnician('')
      setNote('')
      setSelectedEvent(null)
    } catch (exc) {
      setError(String(exc))
    } finally {
      setBusy(false)
    }
  }

  const noActive = filteredEvents.filter((e) => e.status !== 'RECOVERED' && e.status !== 'RESOLVED' && e.status !== 'SUPERSEDED').length === 0

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Technician Dashboard</h2>
        <span className="muted small">Connected sources: {sources.filter(s => s.connected).length}/{sources.length}</span>
      </div>

      <div className="technologist-grid">
        <div className="tech-panel">
          <h3>Active Alerts</h3>
          {noActive ? (
            <p className="muted">No active alerts</p>
          ) : (
            <div>
              {filteredEvents
                .filter((e) => e.status !== 'RECOVERED' && e.status !== 'RESOLVED' && e.status !== 'SUPERSEDED')
                .map((event) => (
                  <div
                    key={event.id}
                    className="tech-alert-item"
                    onClick={() => setSelectedEvent(event.id)}
                    style={{ cursor: 'pointer', borderBottom: '1px solid var(--border-color)', padding: '8px 0', margin: '8px 0' }}
                  >
                    <div className="tech-alert-header">
                      <span className={`badge badge-${event.state === 'POSSIBLE_FAULT' ? 'crit' : event.state === 'ABNORMAL_TREND' ? 'warn' : 'info'}`}>
                        {event.state}
                      </span>
                      <span className="muted small">{event.source === 'hardware' ? 'HARDWARE' : 'EMULATOR'} • {new Date(event.opened_at * 1000).toLocaleString()}</span>
                    </div>
                    <div className="tech-alert-details">
                      <strong>{event.title}</strong>
                      {event.possible_causes && event.possible_causes.length > 0 && (
                        <div style={{ fontSize: '0.75rem', marginTop: '4px' }}>
                          Causes: {event.possible_causes.split(' | ').slice(0, 3).join(', ')}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
            </div>
          )}
        </div>
      </div>

      <div className="tech-panel-right">
        {selectedEvent && meta ? (
          <div>
            <Investigation
              event={allEvents.find((e) => e.id === selectedEvent) || null}
              meta={meta}
              onAck={() => setSelectedEvent(null)}
            />
          </div>
        ) : (
          <div className="tech-empty-state">
            <h3>Select an alert to view details</h3>
            <p>Click on any active alert to see technical explanations, evidence, and acknowledgement form.</p>
          </div>
        )}
      </div>

      <div className="tech-sidebar">
        <h3>Event History</h3>
        <p>{allEvents.length} total events</p>
        <EventHistory
          events={allEvents}
          selected={selectedEvent}
          onSelect={(id) => setSelectedEvent(id)}
        />
      </div>
    </section>
  )
}