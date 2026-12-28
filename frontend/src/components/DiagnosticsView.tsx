import React, { useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import type { DiagnosticsPayload } from '../types'
import { api } from '../api'
import { StatusBadge } from './StatusBadge'

export function DiagnosticsView() {
  const [diag, setDiag] = useState<DiagnosticsPayload | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const load = () => {
    api
      .diagnostics()
      .then((d) => {
        setDiag(d)
        setErr(null)
      })
      .catch((e) => setErr(String(e)))
  }

  useEffect(() => {
    load()
    const t = window.setInterval(load, 4000)
    return () => window.clearInterval(t)
  }, [])

  if (err) {
    return <div className="p-4 text-xs text-[var(--sem-red-text)]">Diagnostics error: {err}</div>
  }
  if (!diag) {
    return <div className="p-4 text-xs text-[var(--text-muted)]">Loading diagnostics…</div>
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
          System Diagnostics &amp; SQLite WAL Telemetry
        </h2>
        <button
          onClick={load}
          className="inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2.5 py-1 text-[11px] text-[var(--text-body)]"
        >
          <RefreshCw className="h-3 w-3" /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-3 space-y-1.5 text-xs font-mono-tab">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">SQLite Database</div>
          <div>journal_mode: <StatusBadge label={diag.database.journalMode.toUpperCase()} tone={diag.database.journalMode.toLowerCase() === 'wal' ? 'green' : 'amber'} /></div>
          <div>integrity: <StatusBadge label={diag.database.integrity.toUpperCase()} tone={diag.database.integrity === 'ok' ? 'green' : 'red'} /></div>
          <div className="text-[var(--text-secondary)]">DB: {(diag.database.dbBytes / 1024).toFixed(1)} KB · WAL: {(diag.database.walBytes / 1024).toFixed(1)} KB</div>
          <div className="truncate text-[10px] text-[var(--text-muted)]">{diag.database.dbPath}</div>
        </div>

        <div className="border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-3 space-y-1 text-xs font-mono-tab">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)] mb-1">Table Row Counts</div>
          {Object.entries(diag.database.tableCounts).map(([k, v]) => (
            <div key={k} className="flex justify-between">
              <span className="text-[var(--text-secondary)]">{k}</span>
              <span className="text-[var(--text-primary)]">{v}</span>
            </div>
          ))}
        </div>

        <div className="border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-3 space-y-1.5 text-xs font-mono-tab">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Runtime &amp; Credentials</div>
          <div className="flex justify-between"><span className="text-[var(--text-secondary)]">Revision</span><span className="text-[var(--text-primary)]">{diag.health.configRevision}</span></div>
          <div className="flex justify-between"><span className="text-[var(--text-secondary)]">Disk Free</span><span className="text-[var(--text-primary)]">{diag.health.diskFreeGb} GB</span></div>
          <div className="flex justify-between"><span className="text-[var(--text-secondary)]">Load (1m)</span><span className="text-[var(--text-primary)]">{diag.health.loadAvg1m}</span></div>
          {diag.credentials.length === 0 ? (
            <div className="pt-1 text-[10px] text-[var(--text-muted)]">No credentialRef bindings configured.</div>
          ) : (
            diag.credentials.map((c) => (
              <div key={c.scope} className="flex items-center justify-between pt-0.5 text-[10px]">
                <span className="truncate text-[var(--text-secondary)]">{c.scope} ({c.credentialRef})</span>
                <StatusBadge label={c.present ? 'SET' : 'MISSING'} tone={c.present ? 'green' : 'amber'} />
              </div>
            ))
          )}
        </div>
      </div>

      <section className="flex flex-1 flex-col border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
        <div className="border-b border-[var(--border-subtle)] px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-secondary)]">
          Recent Redacted Logs
        </div>
        <div className="flex-1 overflow-auto bg-[var(--bg-canvas)] p-3 font-mono-tab text-[11px] leading-relaxed">
          {diag.logs.length === 0 ? (
            <div className="text-[var(--text-muted)]">No warning/info log entries captured yet.</div>
          ) : (
            diag.logs.map((l, idx) => (
              <div key={idx} className="flex gap-2">
                <span className="text-[var(--text-muted)] shrink-0">{l.timestamp.slice(11, 23)}Z</span>
                <span className={l.level === 'ERROR' ? 'text-[var(--sem-red-text)]' : l.level === 'WARNING' ? 'text-[var(--sem-amber-text)]' : 'text-[var(--sem-cyan)]'}>
                  {l.level}
                </span>
                <span className="text-[var(--text-body)]">{l.message}</span>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  )
}
