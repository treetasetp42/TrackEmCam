import React, { useState } from 'react'
import { Check, RefreshCw, RotateCcw, SearchCheck, AlertTriangle } from 'lucide-react'
import type { DeliveryAttempt, HealthSnapshot, OutboxItem } from '../types'
import { api, fmtDateTime } from '../api'
import { StatusBadge, deliveryTone } from './StatusBadge'

const TABS: { key: string; label: string }[] = [
  { key: '', label: 'All' },
  { key: 'queued', label: 'Queued' },
  { key: 'retrying', label: 'Retrying' },
  { key: 'accepted', label: 'Accepted' },
  { key: 'needs_review', label: 'Needs Review' },
]

export function DeliveryQueueView({
  summary,
  items,
  statusFilter,
  onStatusFilter,
  onRefresh,
  notify,
}: {
  summary: HealthSnapshot['outbox']
  items: OutboxItem[]
  statusFilter: string
  onStatusFilter: (s: string) => void
  onRefresh: () => Promise<void>
  notify: (msg: string, tone?: 'ok' | 'err') => void
}) {
  const [selected, setSelected] = useState<OutboxItem | null>(null)
  const [attempts, setAttempts] = useState<DeliveryAttempt[]>([])

  const loadAttempts = async (item: OutboxItem) => {
    setSelected(item)
    try {
      setAttempts(await api.attempts(item.eventId, item.destinationId))
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to load attempts', 'err')
    }
  }

  const doAction = async (label: string, fn: () => Promise<unknown>, item: OutboxItem) => {
    try {
      await fn()
      await onRefresh()
      await loadAttempts(item)
      notify(label, 'ok')
    } catch (err) {
      notify(err instanceof Error ? err.message : `${label} failed`, 'err')
    }
  }

  return (
    <div className="flex h-full min-h-0">
      <div className="flex min-w-0 flex-1 flex-col border-r border-[#232d3b]">
        {/* Tab bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232d3b] bg-[#11161d] px-3 py-2">
          <div className="flex items-center gap-1">
            {TABS.map((t) => {
              const cnt = t.key ? summary[t.key as keyof typeof summary] : Object.values(summary).reduce((a, b) => a + b, 0)
              return (
                <button
                  key={t.key || 'all'}
                  onClick={() => onStatusFilter(t.key)}
                  className={`border px-2.5 py-1 text-[11px] font-mono-tab ${
                    statusFilter === t.key
                      ? 'border-[#38bdf8] bg-[#38bdf8]/15 text-[#7dd3fc]'
                      : 'border-[#232d3b] bg-[#161d26] text-[#98a6b8] hover:text-[#e6edf5]'
                  }`}
                >
                  {t.label} <span className="text-[#69788b]">({cnt})</span>
                </button>
              )
            })}
          </div>
          <button
            onClick={() => onRefresh()}
            className="inline-flex items-center gap-1 border border-[#232d3b] bg-[#161d26] px-2 py-1 text-[11px] text-[#cbd5e1]"
          >
            <RefreshCw className="h-3 w-3" /> Refresh
          </button>
        </div>

        <div className="flex-1 overflow-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 bg-[#141a22] text-[10px] uppercase tracking-wider text-[#98a6b8]">
              <tr className="border-b border-[#232d3b]">
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Destination / Bound URL</th>
                <th className="px-3 py-2">Tag / Zone</th>
                <th className="px-3 py-2">Attempts</th>
                <th className="px-3 py-2">Next Retry / Receipt</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1f2835]">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-8 text-center text-[#69788b]">
                    Queue is empty for this filter.
                  </td>
                </tr>
              ) : (
                items.map((item) => {
                  const isSel =
                    selected?.eventId === item.eventId && selected?.destinationId === item.destinationId
                  return (
                    <tr
                      key={`${item.eventId}-${item.destinationId}`}
                      onClick={() => loadAttempts(item)}
                      className={`cursor-pointer ${isSel ? 'bg-[#1c2430]' : 'hover:bg-[#141a22]'}`}
                    >
                      <td className="px-3 py-2">
                        <StatusBadge
                          label={item.adapterType === 'local_only' ? 'LOCAL' : item.status.replace('_', ' ')}
                          tone={item.adapterType === 'local_only' ? 'gray' : deliveryTone(item.status)}
                        />
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex items-center gap-1.5 font-medium text-[#e6edf5]">
                          {item.destinationName}
                          {item.urlDrifted && (
                            <span title="Bound URL differs from current destination URL" className="text-[#fbbf24]">
                              <AlertTriangle className="h-3.5 w-3.5" />
                            </span>
                          )}
                        </div>
                        <div className="max-w-xs truncate font-mono-tab text-[10px] text-[#69788b]">
                          {item.boundBaseUrl}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <div className="font-mono-tab font-semibold text-[#e6edf5]">{item.qrPayload}</div>
                        <div className="text-[10px] text-[#98a6b8]">{item.zoneName}</div>
                      </td>
                      <td className="px-3 py-2 font-mono-tab text-[#cbd5e1]">
                        {item.attemptCount}
                        {item.lastHttpStatus ? ` · HTTP ${item.lastHttpStatus}` : ''}
                      </td>
                      <td className="px-3 py-2 font-mono-tab text-[10px] text-[#98a6b8]">
                        {item.acceptedAt
                          ? `Accepted ${fmtDateTime(item.acceptedAt)}`
                          : item.nextAttemptAt
                            ? `Retry @ ${fmtDateTime(item.nextAttemptAt)}`
                            : item.lastError || '—'}
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Attempt inspector drawer */}
      <aside className="flex w-96 shrink-0 flex-col overflow-auto bg-[#11161d] p-3 gap-3">
        {!selected ? (
          <div className="p-4 text-xs text-[#69788b]">Select an outbox entry to inspect attempts or run operator actions.</div>
        ) : (
          <>
            <section className="space-y-2 border-b border-[#232d3b] pb-3">
              <div className="flex items-center justify-between">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                  Outbox Item
                </h3>
                <StatusBadge label={selected.status.replace('_', ' ')} tone={deliveryTone(selected.status)} />
              </div>
              <div className="space-y-1 text-[11px] font-mono-tab text-[#98a6b8]">
                <div className="truncate">eventId: <span className="text-[#e6edf5]">{selected.eventId}</span></div>
                <div className="truncate">bound: <span className="text-[#cbd5e1]">{selected.boundBaseUrl}</span></div>
                {selected.urlDrifted && (
                  <div className="border border-[#f59e0b]/40 bg-[#f59e0b]/10 p-1.5 text-[10px] text-[#fbbf24]">
                    URL drifted: destination now points to {selected.currentBaseUrl}, but this event stays bound to {selected.boundBaseUrl}.
                  </div>
                )}
              </div>
              {selected.adapterType === 'http_receiver_v1' && (
                <div className="flex flex-wrap gap-2 pt-2">
                  <button
                    onClick={() =>
                      doAction('Requeued and processed delivery', () => api.retryOutbox(selected.eventId, selected.destinationId), selected)
                    }
                    className="inline-flex items-center gap-1 border border-[#38bdf8]/50 bg-[#38bdf8]/12 px-2 py-1 text-[11px] text-[#7dd3fc]"
                  >
                    <RotateCcw className="h-3 w-3" /> Retry Now
                  </button>
                  <button
                    onClick={() =>
                      doAction('Receipt check completed', () => api.checkReceipt(selected.eventId, selected.destinationId), selected)
                    }
                    className="inline-flex items-center gap-1 border border-[#22c55e]/50 bg-[#22c55e]/12 px-2 py-1 text-[11px] text-[#4ade80]"
                  >
                    <SearchCheck className="h-3 w-3" /> Check Receipt
                  </button>
                  <button
                    onClick={() =>
                      doAction('Marked as reviewed', () => api.reviewOutbox(selected.eventId, selected.destinationId), selected)
                    }
                    className="inline-flex items-center gap-1 border border-[#324052] bg-[#161d26] px-2 py-1 text-[11px] text-[#cbd5e1]"
                  >
                    <Check className="h-3 w-3" /> Mark Reviewed
                  </button>
                </div>
              )}
            </section>

            <section className="space-y-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                Attempt Audit Log ({attempts.length})
              </h3>
              {attempts.length === 0 ? (
                <div className="text-xs text-[#69788b]">No HTTP attempts recorded yet (local-only or queued).</div>
              ) : (
                <div className="space-y-2">
                  {attempts.map((a) => (
                    <div key={a.attempt_id} className="border border-[#232d3b] bg-[#161d26] p-2 text-[10px] font-mono-tab">
                      <div className="flex items-center justify-between">
                        <span className="text-[#e6edf5]">
                          #{a.attempt_number} {a.request_method} {a.http_status ?? 'ERR'}
                        </span>
                        <span className="text-[#69788b]">{a.duration_ms} ms</span>
                      </div>
                      <div className="mt-1 truncate text-[#98a6b8]">{a.outcome} · {a.request_url}</div>
                      {a.error_detail && <div className="mt-1 text-[#fbbf24]">{a.error_detail}</div>}
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        )}
      </aside>
    </div>
  )
}
