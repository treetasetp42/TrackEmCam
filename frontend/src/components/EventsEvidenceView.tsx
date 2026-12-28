import React, { useMemo, useState } from 'react'
import { Search, RefreshCw } from 'lucide-react'
import type { EventRow } from '../types'
import { fmtDateTime } from '../api'
import { StatusBadge, deliveryTone } from './StatusBadge'

export function EventsEvidenceView({
  events,
  selectedEvent,
  onSelectEvent,
  onRefresh,
}: {
  events: EventRow[]
  selectedEvent: EventRow | null
  onSelectEvent: (row: EventRow | null) => void
  onRefresh: () => void
}) {
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [cameraFilter, setCameraFilter] = useState('')

  const cameras = useMemo(
    () => Array.from(new Set(events.map((r) => r.event.cameraId))).sort(),
    [events],
  )

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return events.filter((row) => {
      if (cameraFilter && row.event.cameraId !== cameraFilter) return false
      if (q) {
        const hay = `${row.event.qrPayload} ${row.event.zoneName} ${row.event.eventId} ${row.event.eventType}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      if (statusFilter) {
        if (!row.deliveries.some((d) => d.status === statusFilter)) return false
      }
      return true
    })
  }, [events, query, statusFilter, cameraFilter])

  const active = selectedEvent ?? filtered[0] ?? null
  const evidence = active?.evidence?.[0] ?? null

  return (
    <div className="flex h-full min-h-0">
      {/* Left table */}
      <div className="flex min-w-0 flex-1 flex-col border-r border-[#232d3b]">
        <div className="flex flex-wrap items-center gap-2 border-b border-[#232d3b] bg-[#11161d] px-3 py-2">
          <div className="relative flex-1 min-w-44 max-w-xs">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#69788b]" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter tag, zone, event ID…"
              className="w-full border border-[#232d3b] bg-[#0b0f14] py-1 pl-7 pr-2 text-xs text-[#e6edf5] outline-none focus:border-[#38bdf8]"
            />
          </div>
          <select
            value={cameraFilter}
            onChange={(e) => setCameraFilter(e.target.value)}
            className="border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#cbd5e1] outline-none"
          >
            <option value="">All cameras</option>
            {cameras.map((cid) => (
              <option key={cid} value={cid}>
                {cid}
              </option>
            ))}
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#cbd5e1] outline-none"
          >
            <option value="">All delivery states</option>
            <option value="accepted">Accepted</option>
            <option value="queued">Queued</option>
            <option value="retrying">Retrying</option>
            <option value="needs_review">Needs review</option>
          </select>
          <button
            onClick={onRefresh}
            className="ml-auto inline-flex items-center gap-1 border border-[#232d3b] bg-[#161d26] px-2 py-1 text-[11px] text-[#cbd5e1] hover:border-[#324052]"
          >
            <RefreshCw className="h-3 w-3" /> Refresh
          </button>
        </div>

        <div className="flex-1 overflow-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 bg-[#141a22] text-[10px] uppercase tracking-wider text-[#98a6b8]">
              <tr className="border-b border-[#232d3b]">
                <th className="px-3 py-2">Confirmed (UTC)</th>
                <th className="px-3 py-2">Event</th>
                <th className="px-3 py-2">Tag Payload</th>
                <th className="px-3 py-2">Camera / Zone</th>
                <th className="px-3 py-2">Delivery</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1f2835]">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-8 text-center text-[#69788b]">
                    No observation events match the current filters.
                  </td>
                </tr>
              ) : (
                filtered.map((row) => {
                  const isSel = active?.event.eventId === row.event.eventId
                  const d = row.deliveries[0]
                  const label = d?.adapterType === 'local_only' ? 'LOCAL' : (d?.status ?? 'LOCAL').replace('_', ' ')
                  const tone = d?.adapterType === 'local_only' ? 'gray' : deliveryTone(d?.status ?? 'local')
                  return (
                    <tr
                      key={row.event.eventId}
                      onClick={() => onSelectEvent(row)}
                      className={`cursor-pointer ${isSel ? 'bg-[#1c2430]' : 'hover:bg-[#141a22]'}`}
                    >
                      <td className="px-3 py-2 font-mono-tab text-[11px] text-[#98a6b8] whitespace-nowrap">
                        {fmtDateTime(row.event.confirmedAt)}
                      </td>
                      <td className="px-3 py-2 font-mono-tab text-[11px] text-[#38bdf8] whitespace-nowrap">
                        {row.event.eventType}
                      </td>
                      <td className="px-3 py-2 font-mono-tab font-semibold text-[#e6edf5]">
                        {row.event.qrPayload}
                      </td>
                      <td className="px-3 py-2 text-[#cbd5e1]">
                        {row.event.cameraId} · {row.event.zoneName}
                      </td>
                      <td className="px-3 py-2">
                        <StatusBadge label={label} tone={tone} />
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Right inspector: Evidence crop + v1 JSON payload */}
      <aside className="flex w-96 shrink-0 flex-col overflow-auto bg-[#11161d] p-3 gap-3">
        {!active ? (
          <div className="p-4 text-xs text-[#69788b]">Select an event to inspect evidence and payload.</div>
        ) : (
          <>
            <section className="space-y-2 border-b border-[#232d3b] pb-3">
              <div className="flex items-center justify-between">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                  Evidence Snapshot
                </h3>
                {evidence && (
                  <StatusBadge
                    label={evidence.purged_at ? 'PURGED' : evidence.kind.toUpperCase()}
                    tone={evidence.purged_at ? 'amber' : 'cyan'}
                  />
                )}
              </div>
              {evidence && !evidence.purged_at ? (
                <div className="border border-[#232d3b] bg-[#080b0f] p-1">
                  <img
                    src={`/api/evidence/${encodeURIComponent(evidence.evidence_id)}`}
                    alt="Evidence crop"
                    className="max-h-60 w-full object-contain"
                  />
                </div>
              ) : (
                <div className="flex h-36 items-center justify-center border border-dashed border-[#324052] text-xs text-[#69788b]">
                  {evidence?.purged_at ? 'Evidence expired & purged' : 'No snapshot stored'}
                </div>
              )}
              {evidence && (
                <div className="space-y-1 text-[10px] font-mono-tab text-[#98a6b8]">
                  <div className="break-all">
                    sha256: <span className="text-[#cbd5e1]">{evidence.sha256}</span>
                  </div>
                  <div>
                    size: {evidence.width}×{evidence.height} · {(evidence.byte_size / 1024).toFixed(1)} KB
                  </div>
                  <div>expires: {fmtDateTime(evidence.expires_at)}</div>
                </div>
              )}
            </section>

            <section className="space-y-2 border-b border-[#232d3b] pb-3">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                Delivery Receipts
              </h3>
              <div className="space-y-1.5">
                {active.deliveries.map((d) => (
                  <div key={d.destinationId} className="border border-[#232d3b] bg-[#161d26] p-2 text-[11px]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-[#e6edf5]">{d.destinationName}</span>
                      <StatusBadge
                        label={d.adapterType === 'local_only' ? 'LOCAL' : d.status.replace('_', ' ')}
                        tone={d.adapterType === 'local_only' ? 'gray' : deliveryTone(d.status)}
                      />
                    </div>
                    <div className="mt-1 truncate font-mono-tab text-[10px] text-[#69788b]">{d.boundBaseUrl}</div>
                    {d.lastError && <div className="mt-1 text-[10px] text-[#fbbf24]">{d.lastError}</div>}
                  </div>
                ))}
              </div>
            </section>

            <section className="space-y-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                Observation JSON (v1)
              </h3>
              <pre className="overflow-auto whitespace-pre-wrap break-all border border-[#232d3b] bg-[#0b0f14] p-2.5 text-[10px] leading-relaxed font-mono-tab text-[#cbd5e1]">
                {JSON.stringify(active.event, null, 2)}
              </pre>
            </section>
          </>
        )}
      </aside>
    </div>
  )
}
