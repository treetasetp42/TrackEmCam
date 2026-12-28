import React, { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  Camera,
  FileSearch,
  ListChecks,
  Monitor,
  Settings,
  AlertTriangle,
  Bell,
} from 'lucide-react'
import type { CameraRecord, EventRow, HealthSnapshot, OutboxItem, ViewKey } from './types'
import { api, fmtTime } from './api'
import { MonitorView } from './components/MonitorView'
import { CamerasZonesView } from './components/CamerasZonesView'
import { EventsEvidenceView } from './components/EventsEvidenceView'
import { DeliveryQueueView } from './components/DeliveryQueueView'
import { SettingsView } from './components/SettingsView'
import { DiagnosticsView } from './components/DiagnosticsView'
import { StatusBadge } from './components/StatusBadge'

const NAV_ITEMS: { key: ViewKey; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { key: 'monitor', label: 'Monitor', icon: Monitor },
  { key: 'cameras', label: 'Cameras & Zones', icon: Camera },
  { key: 'events', label: 'Events & Evidence', icon: FileSearch },
  { key: 'queue', label: 'Delivery Queue', icon: ListChecks },
  { key: 'settings', label: 'Settings', icon: Settings },
  { key: 'diagnostics', label: 'Diagnostics', icon: Activity },
]

export function App() {
  const [view, setView] = useState<ViewKey>('monitor')
  const [health, setHealth] = useState<HealthSnapshot | null>(null)
  const [cameras, setCameras] = useState<CameraRecord[]>([])
  const [events, setEvents] = useState<EventRow[]>([])
  const [selectedEvent, setSelectedEvent] = useState<EventRow | null>(null)
  const [outboxItems, setOutboxItems] = useState<OutboxItem[]>([])
  const [outboxFilter, setOutboxFilter] = useState('')
  const [outboxSummary, setOutboxSummary] = useState<HealthSnapshot['outbox']>({
    queued: 0,
    retrying: 0,
    accepted: 0,
    needs_review: 0,
    skipped: 0,
  })
  const [toast, setToast] = useState<{ msg: string; tone: 'ok' | 'err' } | null>(null)
  const [wsConnected, setWsConnected] = useState(false)

  const notify = useCallback((msg: string, tone: 'ok' | 'err' = 'ok') => {
    setToast({ msg, tone })
    window.setTimeout(() => {
      setToast((prev) => (prev?.msg === msg ? null : prev))
    }, 4500)
  }, [])

  const refreshAll = useCallback(async () => {
    const [h, c, e, ob] = await Promise.all([
      api.health(),
      api.cameras(),
      api.events({ limit: 120 }),
      api.outbox(outboxFilter || undefined),
    ])
    setHealth(h)
    setCameras(c)
    setEvents(e)
    setOutboxSummary(ob.summary)
    setOutboxItems(ob.items)
  }, [outboxFilter])

  const refreshQueue = useCallback(async () => {
    const ob = await api.outbox(outboxFilter || undefined)
    setOutboxSummary(ob.summary)
    setOutboxItems(ob.items)
  }, [outboxFilter])

  useEffect(() => {
    refreshAll().catch((err) => notify(String(err), 'err'))
  }, [refreshAll, notify])

  useEffect(() => {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/live`)
    let refreshTimer: number | null = null
    const scheduleRefresh = () => {
      if (refreshTimer !== null) return
      refreshTimer = window.setTimeout(() => {
        refreshTimer = null
        api.events({ limit: 120 }).then(setEvents).catch(() => undefined)
        refreshQueue().catch(() => undefined)
      }, 1200)
    }
    ws.onopen = () => setWsConnected(true)
    ws.onclose = () => setWsConnected(false)
    ws.onmessage = (msg) => {
      try {
        const data = JSON.parse(msg.data)
        if (data.health) {
          setHealth(data.health)
          setOutboxSummary(data.health.outbox)
        }
        if (Array.isArray(data.cameras)) {
          const rtMap = new Map<string, CameraRecord['runtime']>(
            data.cameras.map((rt: CameraRecord['runtime']) => [rt!.cameraId, rt]),
          )
          setCameras((prev) =>
            prev.map((cam) => ({ ...cam, runtime: rtMap.get(cam.cameraId) ?? cam.runtime })),
          )
        }
        if (Array.isArray(data.events) && data.events.length > 0) {
          scheduleRefresh()
        }
      } catch {
        // ignore malformed tick
      }
    }
    return () => {
      if (refreshTimer !== null) window.clearTimeout(refreshTimer)
      ws.close()
    }
  }, [refreshQueue])

  const alertCount = (outboxSummary.needs_review ?? 0) + (health?.cameras.error ?? 0)
  const pendingCount = (outboxSummary.queued ?? 0) + (outboxSummary.retrying ?? 0)
  const lastEvent = events[0] ?? null
  const modeTone = health?.mode === 'WEBHOOK' ? 'cyan' : health?.mode === 'LOCAL' ? 'green' : 'gray'

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#0b0f14] text-[#e6edf5]">
      {/* 1. Top status bar */}
      <header className="flex h-11 shrink-0 items-center justify-between gap-3 border-b border-[#232d3b] bg-[#11161d] px-3">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 font-semibold tracking-tight text-[#e6edf5]">
            <span className="inline-block h-2.5 w-2.5 bg-[#38bdf8]" />
            <span className="text-sm">TrackEmCam</span>
            <span className="text-[10px] font-mono-tab text-[#69788b]">v{health?.version ?? '0.1.0'}</span>
          </div>
          <span className="h-4 w-px bg-[#232d3b]" />
          <StatusBadge label={`MODE: ${health?.mode ?? 'SIM'}`} tone={modeTone} />
          <StatusBadge
            label={`CAMS: ${health?.cameras.live ?? 0}/${health?.cameras.enabled ?? 0} LIVE`}
            tone={(health?.cameras.error ?? 0) > 0 ? 'red' : (health?.cameras.live ?? 0) > 0 ? 'green' : 'gray'}
            dot
          />
          <StatusBadge
            label={
              health?.webhookConfigured
                ? `HOOK: Q:${pendingCount}`
                : `LOCAL · Q:${pendingCount}`
            }
            tone={
              outboxSummary.needs_review > 0
                ? 'amber'
                : pendingCount > 0
                  ? 'cyan'
                  : 'green'
            }
          />
        </div>

        <div className="flex items-center gap-3">
          <span
            className="hidden items-center gap-1.5 font-mono-tab text-[11px] text-[#98a6b8] sm:inline-flex"
            title="Live telemetry link"
          >
            <span className={`h-1.5 w-1.5 rounded-full ${wsConnected ? 'bg-[#22c55e]' : 'bg-[#f59e0b]'}`} />
            {wsConnected ? 'WS LIVE' : 'WS RECONNECTING'}
          </span>
          <span className="font-mono-tab text-[11px] text-[#e6edf5]">
            {fmtTime(health?.utcNow)}
          </span>
          <button
            onClick={() => setView('queue')}
            className={`inline-flex items-center gap-1 border px-2 py-0.5 text-[11px] font-mono-tab ${
              alertCount > 0
                ? 'border-[#f59e0b]/60 bg-[#f59e0b]/15 text-[#fbbf24]'
                : 'border-[#232d3b] bg-[#161d26] text-[#98a6b8]'
            }`}
          >
            {alertCount > 0 ? <AlertTriangle className="h-3 w-3" /> : <Bell className="h-3 w-3" />}
            {alertCount}
          </button>
        </div>
      </header>

      {/* Main body: Left rail + workspace */}
      <div className="flex min-h-0 flex-1">
        {/* 2. Left navigation rail */}
        <nav className="flex w-48 shrink-0 flex-col border-r border-[#232d3b] bg-[#0e1319] py-2">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            const active = view === item.key
            const showQueueBadge = item.key === 'queue' && (outboxSummary.needs_review > 0 || pendingCount > 0)
            return (
              <button
                key={item.key}
                id={`nav-${item.key}`}
                onClick={() => setView(item.key)}
                className={`flex items-center justify-between gap-2 border-l-2 px-3 py-2 text-left text-xs font-medium transition-colors ${
                  active
                    ? 'border-l-[#38bdf8] bg-[#161d26] text-[#e6edf5]'
                    : 'border-l-transparent text-[#98a6b8] hover:bg-[#141a22] hover:text-[#e6edf5]'
                }`}
              >
                <span className="flex items-center gap-2.5 truncate">
                  <Icon className="h-4 w-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                </span>
                {showQueueBadge && (
                  <span className="font-mono-tab text-[10px] text-[#fbbf24]">
                    {outboxSummary.needs_review > 0 ? `!${outboxSummary.needs_review}` : pendingCount}
                  </span>
                )}
              </button>
            )
          })}
          <div className="mt-auto border-t border-[#232d3b] px-3 pt-2.5 pb-1 text-[10px] font-mono-tab text-[#69788b]">
            rev: {health?.configRevision ?? '—'}
          </div>
        </nav>

        {/* 3. Main workspace */}
        <main className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
          {view === 'monitor' && (
            <MonitorView
              cameras={cameras}
              events={events}
              onStartAll={async () => {
                await api.startAll()
                await refreshAll()
                notify('Started all enabled cameras', 'ok')
              }}
              onStopAll={async () => {
                await api.stopAll()
                await refreshAll()
                notify('Stopped all camera feeds', 'ok')
              }}
              onStartCam={async (id) => {
                await api.startCamera(id)
                await refreshAll()
                notify(`Started ${id}`, 'ok')
              }}
              onStopCam={async (id) => {
                await api.stopCamera(id)
                await refreshAll()
                notify(`Stopped ${id}`, 'ok')
              }}
              onOpenEvent={(row) => {
                setSelectedEvent(row)
                setView('events')
              }}
            />
          )}
          {view === 'cameras' && (
            <CamerasZonesView cameras={cameras} onRefresh={refreshAll} notify={notify} />
          )}
          {view === 'events' && (
            <EventsEvidenceView
              events={events}
              selectedEvent={selectedEvent}
              onSelectEvent={setSelectedEvent}
              onRefresh={() => {
                refreshAll().catch((err) => notify(String(err), 'err'))
              }}
            />
          )}
          {view === 'queue' && (
            <DeliveryQueueView
              summary={outboxSummary}
              items={outboxItems}
              statusFilter={outboxFilter}
              onStatusFilter={setOutboxFilter}
              onRefresh={refreshQueue}
              notify={notify}
            />
          )}
          {view === 'settings' && <SettingsView notify={notify} onChanged={refreshAll} />}
          {view === 'diagnostics' && <DiagnosticsView />}

          {/* Toast feedback */}
          {toast && (
            <div
              className={`absolute bottom-3 right-3 border px-3 py-2 text-xs font-medium ${
                toast.tone === 'ok'
                  ? 'border-[#22c55e]/50 bg-[#11161d] text-[#4ade80]'
                  : 'border-[#f59e0b]/60 bg-[#11161d] text-[#fbbf24]'
              }`}
            >
              {toast.msg}
            </div>
          )}
        </main>
      </div>

      {/* 4. Bottom micro-strip */}
      <footer className="flex h-7 shrink-0 items-center justify-between border-t border-[#232d3b] bg-[#0e1319] px-3 text-[10px] font-mono-tab text-[#98a6b8]">
        <div className="truncate">
          {lastEvent
            ? `Last: ${lastEvent.event.cameraId} / ${lastEvent.event.zoneName} / ${lastEvent.event.qrPayload} (${lastEvent.event.eventType})`
            : 'Last: No observations yet'}
        </div>
        <div className="flex items-center gap-4 shrink-0">
          <span>Load: {health?.loadAvg1m ?? 0}</span>
          <span>Disk Free: {health?.diskFreeGb ?? 0} GB</span>
          <span>WAL SQLite</span>
        </div>
      </footer>
    </div>
  )
}
export default App
