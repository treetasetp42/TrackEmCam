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
    return <div className="p-4 text-xs text-[#f87171]">Diagnostics error: {err}</div>
  }
  if (!diag) {
    return <div className="p-4 text-xs text-[#69788b]">Loading diagnostics…</div>
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-[#e6edf5]">
          System Diagnostics &amp; SQLite WAL Telemetry
        </h2>
        <button
          onClick={load}
          className="inline-flex items-center gap-1 border border-[#232d3b] bg-[#161d26] px-2.5 py-1 text-[11px] text-[#cbd5e1]"
        >
          <RefreshCw className="h-3 w-3" /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="border border-[#232d3b] bg-[#11161d] p-3 space-y-1.5 text-xs font-mono-tab">
          <div className="text-[10px] uppercase tracking-wider text-[#98a6b8]">SQLite Database</div>
          <div>journal_mode: <StatusBadge label={diag.database.journalMode.toUpperCase()} tone={diag.database.journalMode.toLowerCase() === 'wal' ? 'green' : 'amber'} /></div>
          <div>integrity: <StatusBadge label={diag.database.integrity.toUpperCase()} tone={diag.database.integrity === 'ok' ? 'green' : 'red'} /></div>
          <div className="text-[#98a6b8]">DB: {(diag.database.dbBytes / 1024).toFixed(1)} KB · WAL: {(diag.database.walBytes / 1024).toFixed(1)} KB</div>
          <div className="truncate text-[10px] text-[#69788b]">{diag.database.dbPath}</div>
        </div>

        <div className="border border-[#232d3b] bg-[#11161d] p-3 space-y-1 text-xs font-mono-tab">
          <div className="text-[10px] uppercase tracking-wider text-[#98a6b8] mb-1">Table Row Counts</div>
          {Object.entries(diag.database.tableCounts).map(([k, v]) => (
            <div key={k} className="flex justify-between">
              <span className="text-[#98a6b8]">{k}</span>
              <span className="text-[#e6edf5]">{v}</span>
            </div>
          ))}
        </div>

        <div className="border border-[#232d3b] bg-[#11161d] p-3 space-y-1.5 text-xs font-mono-tab">
          <div className="text-[10px] uppercase tracking-wider text-[#98a6b8]">Runtime &amp; Credentials</div>
          <div className="flex justify-between"><span className="text-[#98a6b8]">Revision</span><span className="text-[#e6edf5]">{diag.health.configRevision}</span></div>
          <div className="flex justify-between"><span className="text-[#98a6b8]">Disk Free</span><span className="text-[#e6edf5]">{diag.health.diskFreeGb} GB</span></div>
          <div className="flex justify-between"><span className="text-[#98a6b8]">Load (1m)</span><span className="text-[#e6edf5]">{diag.health.loadAvg1m}</span></div>
          {diag.credentials.length === 0 ? (
            <div className="pt-1 text-[10px] text-[#69788b]">No credentialRef bindings configured.</div>
          ) : (
            diag.credentials.map((c) => (
              <div key={c.scope} className="flex items-center justify-between pt-0.5 text-[10px]">
                <span className="truncate text-[#98a6b8]">{c.scope} ({c.credentialRef})</span>
                <StatusBadge label={c.present ? 'SET' : 'MISSING'} tone={c.present ? 'green' : 'amber'} />
              </div>
            ))
          )}
        </div>
      </div>

      <section className="flex flex-1 flex-col border border-[#232d3b] bg-[#11161d]">
        <div className="border-b border-[#232d3b] px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
          Recent Redacted Logs
        </div>
        <div className="flex-1 overflow-auto bg-[#0b0f14] p-3 font-mono-tab text-[11px] leading-relaxed">
          {diag.logs.length === 0 ? (
            <div className="text-[#69788b]">No warning/info log entries captured yet.</div>
          ) : (
            diag.logs.map((l, idx) => (
              <div key={idx} className="flex gap-2">
                <span className="text-[#69788b] shrink-0">{l.timestamp.slice(11, 23)}Z</span>
                <span className={l.level === 'ERROR' ? 'text-[#f87171]' : l.level === 'WARNING' ? 'text-[#fbbf24]' : 'text-[#38bdf8]'}>
                  {l.level}
                </span>
                <span className="text-[#cbd5e1]">{l.message}</span>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  )
}
