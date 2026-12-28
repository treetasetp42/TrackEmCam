import React, { useEffect, useState } from 'react'
import { AlertTriangle, Download, PlugZap, Save, Upload } from 'lucide-react'
import type { DestinationRecord } from '../types'
import { api } from '../api'
import { StatusBadge } from './StatusBadge'

export function SettingsView({
  notify,
  onChanged,
}: {
  notify: (msg: string, tone?: 'ok' | 'err') => void
  onChanged: () => Promise<void>
}) {
  const [destinations, setDestinations] = useState<DestinationRecord[]>([])
  const [selectedDest, setSelectedDest] = useState<DestinationRecord | null>(null)
  const [probeMsg, setProbeMsg] = useState<string | null>(null)
  const [configText, setConfigText] = useState('')
  const [diffSummary, setDiffSummary] = useState<string | null>(null)
  const [globalMode, setGlobalMode] = useState<'simulation' | 'local' | 'webhook'>('local')
  const [globalPrefix, setGlobalPrefix] = useState('')
  const [evidenceSettings, setEvidenceSettings] = useState({
    captureCrop: true,
    captureFrame: false,
    retentionDays: 14,
    storagePath: 'data/evidence',
  })

  const loadAll = async () => {
    const [dests, cfgPayload] = await Promise.all([api.destinations(), api.getConfig()])
    setDestinations(dests)
    setSelectedDest((prev) => dests.find((d) => d.destinationId === prev?.destinationId) ?? dests[0] ?? null)
    setConfigText(JSON.stringify(cfgPayload.config, null, 2))
    const s = (cfgPayload.config.settings ?? {}) as {
      mode?: 'simulation' | 'local' | 'webhook'
      globalPrefixFilter?: string
      evidence?: typeof evidenceSettings
    }
    if (s.mode) setGlobalMode(s.mode)
    setGlobalPrefix(s.globalPrefixFilter ?? '')
    if (s.evidence) setEvidenceSettings(s.evidence)
  }

  const handleSaveGlobalSettings = async () => {
    try {
      const res = await api.saveSettings({
        mode: globalMode,
        globalPrefixFilter: globalPrefix,
        evidence: evidenceSettings,
      })
      await loadAll()
      await onChanged()
      notify(`Saved global settings (rev ${res.configRevision.slice(0, 8)})`, 'ok')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to save settings', 'err')
    }
  }

  useEffect(() => {
    loadAll().catch((err) => notify(String(err), 'err'))
  }, [])

  const handleSaveDest = async () => {
    if (!selectedDest) return
    try {
      const res = await api.saveDestination(selectedDest)
      await loadAll()
      await onChanged()
      if (res.warnings?.length) {
        notify(`Saved with warning: ${res.warnings[0]}`, 'err')
      } else {
        notify(`Saved destination ${selectedDest.destinationId}`, 'ok')
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to save destination', 'err')
    }
  }

  const handleProbe = async () => {
    if (!selectedDest) return
    setProbeMsg('Probing capabilities…')
    try {
      const res = await api.probeDestination(selectedDest.destinationId)
      setProbeMsg(
        res.ok
          ? `OK (${res.httpStatus ?? 'local'}) ${res.durationMs ? `${res.durationMs}ms` : ''} ${res.message ?? ''}`.trim()
          : `FAILED: ${res.error ?? `HTTP ${res.httpStatus}`}`,
      )
    } catch (err) {
      setProbeMsg(`ERROR: ${err instanceof Error ? err.message : String(err)}`)
    }
  }

  const handleDiff = async () => {
    try {
      const parsed = JSON.parse(configText)
      const diff = await api.diffConfig(parsed)
      setDiffSummary(
        `Cameras +${diff.cameras.added.length} / ~${diff.cameras.updated.length} / -${diff.cameras.removed.length} · ` +
          `Destinations +${diff.destinations.added.length} / ~${diff.destinations.updated.length} / -${diff.destinations.removed.length}` +
          (diff.warnings.length ? `\nWARNINGS:\n- ${diff.warnings.join('\n- ')}` : ''),
      )
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Invalid JSON config', 'err')
    }
  }

  const handleImport = async () => {
    try {
      const parsed = JSON.parse(configText)
      const res = await api.importConfig(parsed)
      await loadAll()
      await onChanged()
      setDiffSummary(null)
      notify(`Imported config (rev ${res.configRevision.slice(0, 8)})`, res.diff.warnings.length ? 'err' : 'ok')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Import rejected', 'err')
    }
  }

  const handleExportDownload = () => {
    const blob = new Blob([configText], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'trackemcam-config.json'
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto p-4">
      {/* Global Detection Settings */}
      <section className="flex flex-col gap-3 border border-[#232d3b] bg-[#11161d] p-4">
        <div className="flex items-center justify-between border-b border-[#232d3b] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#e6edf5]">
            Global Detection Settings
          </h2>
          <button
            onClick={handleSaveGlobalSettings}
            className="inline-flex items-center gap-1 border border-[#38bdf8]/60 bg-[#38bdf8]/15 px-3 py-1 text-[11px] font-semibold text-[#7dd3fc]"
          >
            <Save className="h-3 w-3" /> Save Settings
          </button>
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <label className="block space-y-1">
            <span className="text-[11px] text-[#98a6b8]">Global Prefix Filter (blank = accept all QR &amp; ArUco tags)</span>
            <input
              value={globalPrefix}
              onChange={(e) => setGlobalPrefix(e.target.value)}
              placeholder="e.g. PALLET_ID_ or leave blank for all"
              className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 font-mono-tab text-xs text-[#e6edf5]"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-[11px] text-[#98a6b8]">Default Mode</span>
            <select
              value={globalMode}
              onChange={(e) => setGlobalMode(e.target.value as 'simulation' | 'local' | 'webhook')}
              className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#e6edf5]"
            >
              <option value="simulation">simulation</option>
              <option value="local">local</option>
              <option value="webhook">webhook</option>
            </select>
          </label>
        </div>
        <p className="text-[11px] text-[#69788b]">
          Applies to every camera set to &quot;Inherit global filter&quot;. For ArUco markers, match the camera&apos;s ArUco Payload Prefix (e.g. <code>PALLET_ID_</code>) or leave this filter blank.
        </p>
      </section>

      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 xl:grid-cols-2">
      {/* Destinations & Output Adapters */}
      <section className="flex flex-col gap-3 border border-[#232d3b] bg-[#11161d] p-4">
        <div className="flex items-center justify-between border-b border-[#232d3b] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#e6edf5]">
            Output Adapters &amp; Webhook Destinations
          </h2>
          <button
            onClick={() =>
              setSelectedDest({
                destinationId: `webhook-${destinations.length + 1}`,
                name: 'HTTP Receiver v1',
                adapterType: 'http_receiver_v1',
                baseUrl: 'https://receiver.example.test',
                enabled: true,
                tlsVerify: true,
                allowRedirects: false,
                timeoutSeconds: 10,
                retryPolicy: { maxAttempts: 10, initialBackoffSeconds: 2, maxBackoffSeconds: 300, jitterRatio: 0.2 },
                credentialRef: null,
                config: {},
                pendingCount: 0,
                credentialPresent: false,
              })
            }
            className="border border-[#38bdf8]/50 bg-[#38bdf8]/12 px-2 py-1 text-[11px] text-[#7dd3fc]"
          >
            + Add Receiver
          </button>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {destinations.map((d) => (
            <button
              key={d.destinationId}
              onClick={() => {
                setSelectedDest(structuredClone(d))
                setProbeMsg(null)
              }}
              className={`border px-2.5 py-1 text-xs ${
                selectedDest?.destinationId === d.destinationId
                  ? 'border-[#38bdf8] bg-[#1c2430] text-[#e6edf5]'
                  : 'border-[#232d3b] bg-[#161d26] text-[#98a6b8]'
              }`}
            >
              {d.name} ({d.adapterType})
            </button>
          ))}
        </div>

        {selectedDest && (
          <div className="space-y-3 border border-[#232d3b] bg-[#161d26] p-3">
            {selectedDest.pendingCount > 0 && (
              <div className="flex items-start gap-2 border border-[#f59e0b]/45 bg-[#f59e0b]/10 p-2 text-[11px] text-[#fbbf24]">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  {selectedDest.pendingCount} pending outbox item(s) exist. Changing <code>baseUrl</code> will never redirect already-queued items.
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="text-[11px] text-[#98a6b8]">Destination ID</span>
                <input
                  value={selectedDest.destinationId}
                  onChange={(e) => setSelectedDest({ ...selectedDest, destinationId: e.target.value })}
                  className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 font-mono-tab text-xs text-[#e6edf5]"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-[#98a6b8]">Display Name</span>
                <input
                  value={selectedDest.name}
                  onChange={(e) => setSelectedDest({ ...selectedDest, name: e.target.value })}
                  className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#e6edf5]"
                />
              </label>
            </div>

            <label className="block space-y-1">
              <span className="text-[11px] text-[#98a6b8]">Adapter Type</span>
              <select
                value={selectedDest.adapterType}
                onChange={(e) =>
                  setSelectedDest({
                    ...selectedDest,
                    adapterType: e.target.value as DestinationRecord['adapterType'],
                  })
                }
                className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#e6edf5]"
              >
                <option value="local_only">local_only (default)</option>
                <option value="http_receiver_v1">http_receiver_v1 (durable 202 webhook)</option>
              </select>
            </label>

            {selectedDest.adapterType === 'http_receiver_v1' && (
              <>
                <label className="block space-y-1">
                  <span className="text-[11px] text-[#98a6b8]">Base URL (strict TLS, no redirects)</span>
                  <input
                    value={selectedDest.baseUrl ?? ''}
                    onChange={(e) => setSelectedDest({ ...selectedDest, baseUrl: e.target.value })}
                    placeholder="https://receiver.example.test"
                    className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 font-mono-tab text-xs text-[#e6edf5]"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-[11px] text-[#98a6b8]">Credential Ref (env var name only)</span>
                  <input
                    value={selectedDest.credentialRef ?? ''}
                    onChange={(e) =>
                      setSelectedDest({ ...selectedDest, credentialRef: e.target.value.trim() || null })
                    }
                    placeholder="TRACKEM_WEBHOOK_TOKEN"
                    className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 font-mono-tab text-xs text-[#e6edf5]"
                  />
                </label>
              </>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex items-center gap-2">
                <StatusBadge label="TLS STRICT" tone="green" />
                <StatusBadge label="NO REDIRECTS" tone="green" />
                {selectedDest.credentialRef && (
                  <StatusBadge
                    label={selectedDest.credentialPresent ? 'CRED PRESENT' : 'CRED MISSING'}
                    tone={selectedDest.credentialPresent ? 'green' : 'amber'}
                  />
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={handleProbe}
                  className="inline-flex items-center gap-1 border border-[#324052] bg-[#11161d] px-2.5 py-1 text-[11px] text-[#cbd5e1]"
                >
                  <PlugZap className="h-3 w-3" /> Probe Capabilities
                </button>
                <button
                  onClick={handleSaveDest}
                  className="inline-flex items-center gap-1 border border-[#38bdf8]/60 bg-[#38bdf8]/15 px-3 py-1 text-[11px] font-semibold text-[#7dd3fc]"
                >
                  <Save className="h-3 w-3" /> Save
                </button>
              </div>
            </div>
            {probeMsg && (
              <div className="border border-[#232d3b] bg-[#0b0f14] p-2 font-mono-tab text-[11px] text-[#cbd5e1]">
                {probeMsg}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Secret-free JSON Config Import / Export */}
      <section className="flex flex-col gap-3 border border-[#232d3b] bg-[#11161d] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232d3b] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#e6edf5]">
            JSON Config Import / Export (Secret-Free)
          </h2>
          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={handleExportDownload}
              className="inline-flex items-center gap-1 whitespace-nowrap border border-[#324052] bg-[#161d26] px-2 py-1 text-[11px] text-[#cbd5e1]"
            >
              <Download className="h-3 w-3" /> Download
            </button>
            <button
              onClick={handleDiff}
              className="whitespace-nowrap border border-[#324052] bg-[#161d26] px-2 py-1 text-[11px] text-[#cbd5e1]"
            >
              Preview Diff
            </button>
            <button
              onClick={handleImport}
              className="inline-flex items-center gap-1 whitespace-nowrap border border-[#22c55e]/50 bg-[#22c55e]/12 px-2.5 py-1 text-[11px] font-semibold text-[#4ade80]"
            >
              <Upload className="h-3 w-3" /> Import
            </button>
          </div>
        </div>
        {diffSummary && (
          <pre className="whitespace-pre-wrap border border-[#f59e0b]/40 bg-[#f59e0b]/10 p-2 font-mono-tab text-[11px] text-[#fbbf24]">
            {diffSummary}
          </pre>
        )}
        <textarea
          value={configText}
          onChange={(e) => setConfigText(e.target.value)}
          spellCheck={false}
          className="min-h-80 flex-1 border border-[#232d3b] bg-[#0b0f14] p-2.5 font-mono-tab text-[11px] leading-relaxed text-[#cbd5e1] outline-none focus:border-[#38bdf8]"
        />
        <p className="text-[11px] text-[#69788b]">
          Inline secrets (passwords, API keys, URL userinfo credentials) are automatically rejected on import and never exported.
        </p>
      </section>
      </div>
    </div>
  )
}
