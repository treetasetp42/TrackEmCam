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
      <div className="flex min-w-0 flex-1 flex-col border-r border-[var(--border-subtle)]">
        {/* Tab bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-panel)] px-3 py-2">
          <div className="flex items-center gap-1">
            {TABS.map((t) => {
              const cnt = t.key ? summary[t.key as keyof typeof summary] : Object.values(summary).reduce((a, b) => a + b, 0)
              return (
                <button
                  key={t.key || 'all'}
                  onClick={() => onStatusFilter(t.key)}
                  className={`border px-2.5 py-1 text-[11px] font-mono-tab ${
                    statusFilter === t.key
                      ? 'border-[var(--sem-cyan)] bg-[var(--sem-cyan-bg)] text-[var(--sem-cyan-text)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {t.label} <span className="text-[var(--text-muted)]">({cnt})</span>
                </button>
              )
            })}
          </div>
          <button
            onClick={() => onRefresh()}
            className="inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-1 text-[11px] text-[var(--text-body)]"
          >
            <RefreshCw className="h-3 w-3" /> Refresh
          </button>
        </div>

        <div className="flex-1 overflow-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 bg-[var(--bg-header)] text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
              <tr className="border-b border-[var(--border-subtle)]">
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Destination / Bound URL</th>
                <th className="px-3 py-2">Tag / Zone</th>
                <th className="px-3 py-2">Attempts</th>
                <th className="px-3 py-2">Next Retry / Receipt</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-row)]">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-8 text-center text-[var(--text-muted)]">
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
                      className={`cursor-pointer ${isSel ? 'bg-[var(--bg-hover)]' : 'hover:bg-[var(--bg-header)]'}`}
                    >
                      <td className="px-3 py-2">
                        <StatusBadge
                          label={item.adapterType === 'local_only' ? 'LOCAL' : item.status.replace('_', ' ')}
                          tone={item.adapterType === 'local_only' ? 'gray' : deliveryTone(item.status)}
                        />
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex items-center gap-1.5 font-medium text-[var(--text-primary)]">
                          {item.destinationName}
                          {item.urlDrifted && (
                            <span title="Bound URL differs from current destination URL" className="text-[var(--sem-amber-text)]">
                              <AlertTriangle className="h-3.5 w-3.5" />
                            </span>
                          )}
                        </div>
                        <div className="max-w-xs truncate font-mono-tab text-[10px] text-[var(--text-muted)]">
                          {item.boundBaseUrl}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <div className="font-mono-tab font-semibold text-[var(--text-primary)]">{item.qrPayload}</div>
                        <div className="text-[10px] text-[var(--text-secondary)]">{item.zoneName}</div>
                      </td>
                      <td className="px-3 py-2 font-mono-tab text-[var(--text-body)]">
                        {item.attemptCount}
                        {item.lastHttpStatus ? ` · HTTP ${item.lastHttpStatus}` : ''}
                      </td>
                      <td className="px-3 py-2 font-mono-tab text-[10px] text-[var(--text-secondary)]">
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
      <aside className="flex w-96 shrink-0 flex-col overflow-auto bg-[var(--bg-panel)] p-3 gap-3">
        {!selected ? (
          <div className="p-4 text-xs text-[var(--text-muted)]">Select an outbox entry to inspect attempts or run operator actions.</div>
        ) : (
          <>
            <section className="space-y-2 border-b border-[var(--border-subtle)] pb-3">
              <div className="flex items-center justify-between">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-secondary)]">
                  Outbox Item
                </h3>
                <StatusBadge label={selected.status.replace('_', ' ')} tone={deliveryTone(selected.status)} />
              </div>
              <div className="space-y-1 text-[11px] font-mono-tab text-[var(--text-secondary)]">
                <div className="truncate">eventId: <span className="text-[var(--text-primary)]">{selected.eventId}</span></div>
                <div className="truncate">bound: <span className="text-[var(--text-body)]">{selected.boundBaseUrl}</span></div>
                {selected.urlDrifted && (
                  <div className="border border-[var(--sem-amber-border)] bg-[var(--sem-amber-bg)] p-1.5 text-[10px] text-[var(--sem-amber-text)]">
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
                    className="inline-flex items-center gap-1 border border-[var(--sem-cyan-border)] bg-[var(--sem-cyan-bg)] px-2 py-1 text-[11px] text-[var(--sem-cyan-text)]"
                  >
                    <RotateCcw className="h-3 w-3" /> Retry Now
                  </button>
                  <button
                    onClick={() =>
                      doAction('Receipt check completed', () => api.checkReceipt(selected.eventId, selected.destinationId), selected)
                    }
                    className="inline-flex items-center gap-1 border border-[var(--sem-green-border)] bg-[var(--sem-green-bg)] px-2 py-1 text-[11px] text-[var(--sem-green-text)]"
                  >
                    <SearchCheck className="h-3 w-3" /> Check Receipt
                  </button>
                  <button
                    onClick={() =>
                      doAction('Marked as reviewed', () => api.reviewOutbox(selected.eventId, selected.destinationId), selected)
                    }
                    className="inline-flex items-center gap-1 border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2 py-1 text-[11px] text-[var(--text-body)]"
                  >
                    <Check className="h-3 w-3" /> Mark Reviewed
                  </button>
                </div>
              )}
            </section>

            <section className="space-y-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-secondary)]">
                Attempt Audit Log ({attempts.length})
              </h3>
              {attempts.length === 0 ? (
                <div className="text-xs text-[var(--text-muted)]">No HTTP attempts recorded yet (local-only or queued).</div>
              ) : (
                <div className="space-y-2">
                  {attempts.map((a) => (
                    <div key={a.attempt_id} className="border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-2 text-[10px] font-mono-tab">
                      <div className="flex items-center justify-between">
                        <span className="text-[var(--text-primary)]">
                          #{a.attempt_number} {a.request_method} {a.http_status ?? 'ERR'}
                        </span>
                        <span className="text-[var(--text-muted)]">{a.duration_ms} ms</span>
                      </div>
                      <div className="mt-1 truncate text-[var(--text-secondary)]">{a.outcome} · {a.request_url}</div>
                      {a.error_detail && <div className="mt-1 text-[var(--sem-amber-text)]">{a.error_detail}</div>}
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
