import React, { useEffect, useState } from 'react'
import { AlertTriangle, Download, Monitor, Moon, PlugZap, Save, Sun, Upload } from 'lucide-react'
import type { DestinationRecord } from '../types'
import type { ResolvedTheme, ThemePreference } from '../theme'
import { api } from '../api'
import { StatusBadge } from './StatusBadge'

const THEME_OPTIONS: { key: ThemePreference; label: string; desc: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { key: 'dark', label: 'Dark', desc: 'Low-glare SCADA slate for 24/7 control rooms', icon: Moon },
  { key: 'light', label: 'Light', desc: 'High-contrast daylight console for bright floors', icon: Sun },
  { key: 'system', label: 'System', desc: 'Follow OS appearance automatically', icon: Monitor },
]

export function SettingsView({
  notify,
  onChanged,
  themePreference,
  resolvedTheme,
  onChangeTheme,
}: {
  notify: (msg: string, tone?: 'ok' | 'err') => void
  onChanged: () => Promise<void>
  themePreference: ThemePreference
  resolvedTheme: ResolvedTheme
  onChangeTheme: (pref: ThemePreference) => void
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

  const logoHorizontalSrc =
    resolvedTheme === 'dark' ? '/brand/logo-horizontal-dark.png' : '/brand/logo-horizontal-light.png'
  const logoMarkSrc =
    resolvedTheme === 'dark' ? '/brand/logo-mark-dark.png' : '/brand/logo-mark-light.png'

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto p-4">
      {/* Appearance & Brand Theme */}
      <section className="flex flex-col gap-3 border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
            Appearance &amp; Theme
          </h2>
          <StatusBadge label={`Active: ${resolvedTheme.toUpperCase()}`} tone="cyan" />
        </div>
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_auto] lg:items-center">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {THEME_OPTIONS.map((opt) => {
              const Icon = opt.icon
              const active = themePreference === opt.key
              return (
                <button
                  key={opt.key}
                  id={`theme-option-${opt.key}`}
                  onClick={() => {
                    onChangeTheme(opt.key)
                    notify(`Theme set to ${opt.label}`, 'ok')
                  }}
                  className={`flex flex-col gap-1 border p-3 text-left transition-colors ${
                    active
                      ? 'border-[var(--sem-cyan)] bg-[var(--sem-cyan-bg)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)]'
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
                    <Icon className="h-3.5 w-3.5" />
                    <span>{opt.label}</span>
                  </div>
                  <span className="text-[11px] text-[var(--text-secondary)]">{opt.desc}</span>
                </button>
              )
            })}
          </div>
          <div className="flex items-center gap-4 border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-4 py-2.5">
            <img src={logoHorizontalSrc} alt="TrackEmCam horizontal logo" className="h-9 w-auto object-contain" />
            <span className="h-7 w-px bg-[var(--border-subtle)]" />
            <img src={logoMarkSrc} alt="TrackEmCam icon mark" className="h-8 w-8 object-contain" />
          </div>
        </div>
      </section>

      {/* Global Detection Settings */}
      <section className="flex flex-col gap-3 border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-4">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
            Global Detection Settings
          </h2>
          <button
            onClick={handleSaveGlobalSettings}
            className="inline-flex items-center gap-1 border border-[var(--sem-cyan-border)] bg-[var(--sem-cyan-bg)] px-3 py-1 text-[11px] font-semibold text-[var(--sem-cyan-text)]"
          >
            <Save className="h-3 w-3" /> Save Settings
          </button>
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <label className="block space-y-1">
            <span className="text-[11px] text-[var(--text-secondary)]">Global Prefix Filter (blank = accept all QR &amp; ArUco tags)</span>
            <input
              value={globalPrefix}
              onChange={(e) => setGlobalPrefix(e.target.value)}
              placeholder="e.g. PALLET_ID_ or leave blank for all"
              className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 font-mono-tab text-xs text-[var(--text-primary)] outline-none focus:border-[var(--sem-cyan)]"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-[11px] text-[var(--text-secondary)]">Default Mode</span>
            <select
              value={globalMode}
              onChange={(e) => setGlobalMode(e.target.value as 'simulation' | 'local' | 'webhook')}
              className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--sem-cyan)]"
            >
              <option value="simulation">simulation</option>
              <option value="local">local</option>
              <option value="webhook">webhook</option>
            </select>
          </label>
        </div>
        <p className="text-[11px] text-[var(--text-muted)]">
          Applies to every camera set to &quot;Inherit global filter&quot;. For ArUco markers, match the camera&apos;s ArUco Payload Prefix (e.g. <code>PALLET_ID_</code>) or leave this filter blank.
        </p>
      </section>

      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 xl:grid-cols-2">
      {/* Destinations & Output Adapters */}
      <section className="flex flex-col gap-3 border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-4">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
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
            className="border border-[var(--sem-cyan-border)] bg-[var(--sem-cyan-bg)] px-2 py-1 text-[11px] text-[var(--sem-cyan-text)]"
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
                  ? 'border-[var(--sem-cyan)] bg-[var(--bg-hover)] text-[var(--text-primary)]'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]'
              }`}
            >
              {d.name} ({d.adapterType})
            </button>
          ))}
        </div>

        {selectedDest && (
          <div className="space-y-3 border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3">
            {selectedDest.pendingCount > 0 && (
              <div className="flex items-start gap-2 border border-[var(--sem-amber-border)] bg-[var(--sem-amber-bg)] p-2 text-[11px] text-[var(--sem-amber-text)]">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  {selectedDest.pendingCount} pending outbox item(s) exist. Changing <code>baseUrl</code> will never redirect already-queued items.
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="text-[11px] text-[var(--text-secondary)]">Destination ID</span>
                <input
                  value={selectedDest.destinationId}
                  onChange={(e) => setSelectedDest({ ...selectedDest, destinationId: e.target.value })}
                  className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 font-mono-tab text-xs text-[var(--text-primary)]"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-[var(--text-secondary)]">Display Name</span>
                <input
                  value={selectedDest.name}
                  onChange={(e) => setSelectedDest({ ...selectedDest, name: e.target.value })}
                  className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 text-xs text-[var(--text-primary)]"
                />
              </label>
            </div>

            <label className="block space-y-1">
              <span className="text-[11px] text-[var(--text-secondary)]">Adapter Type</span>
              <select
                value={selectedDest.adapterType}
                onChange={(e) =>
                  setSelectedDest({
                    ...selectedDest,
                    adapterType: e.target.value as DestinationRecord['adapterType'],
                  })
                }
                className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 text-xs text-[var(--text-primary)]"
              >
                <option value="local_only">local_only (default)</option>
                <option value="http_receiver_v1">http_receiver_v1 (durable 202 webhook)</option>
              </select>
            </label>

            {selectedDest.adapterType === 'http_receiver_v1' && (
              <>
                <label className="block space-y-1">
                  <span className="text-[11px] text-[var(--text-secondary)]">Base URL (strict TLS, no redirects)</span>
                  <input
                    value={selectedDest.baseUrl ?? ''}
                    onChange={(e) => setSelectedDest({ ...selectedDest, baseUrl: e.target.value })}
                    placeholder="https://receiver.example.test"
                    className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 font-mono-tab text-xs text-[var(--text-primary)]"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-[11px] text-[var(--text-secondary)]">Credential Ref (env var name only)</span>
                  <input
                    value={selectedDest.credentialRef ?? ''}
                    onChange={(e) =>
                      setSelectedDest({ ...selectedDest, credentialRef: e.target.value.trim() || null })
                    }
                    placeholder="TRACKEM_WEBHOOK_TOKEN"
                    className="w-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 font-mono-tab text-xs text-[var(--text-primary)]"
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
                  className="inline-flex items-center gap-1 border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1 text-[11px] text-[var(--text-body)]"
                >
                  <PlugZap className="h-3 w-3" /> Probe Capabilities
                </button>
                <button
                  onClick={handleSaveDest}
                  className="inline-flex items-center gap-1 border border-[var(--sem-cyan-border)] bg-[var(--sem-cyan-bg)] px-3 py-1 text-[11px] font-semibold text-[var(--sem-cyan-text)]"
                >
                  <Save className="h-3 w-3" /> Save
                </button>
              </div>
            </div>
            {probeMsg && (
              <div className="border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2 font-mono-tab text-[11px] text-[var(--text-body)]">
                {probeMsg}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Secret-free JSON Config Import / Export */}
      <section className="flex flex-col gap-3 border border-[var(--border-subtle)] bg-[var(--bg-panel)] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
            JSON Config Import / Export (Secret-Free)
          </h2>
          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={handleExportDownload}
              className="inline-flex items-center gap-1 whitespace-nowrap border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2 py-1 text-[11px] text-[var(--text-body)]"
            >
              <Download className="h-3 w-3" /> Download
            </button>
            <button
              onClick={handleDiff}
              className="whitespace-nowrap border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2 py-1 text-[11px] text-[var(--text-body)]"
            >
              Preview Diff
            </button>
            <button
              onClick={handleImport}
              className="inline-flex items-center gap-1 whitespace-nowrap border border-[var(--sem-green-border)] bg-[var(--sem-green-bg)] px-2.5 py-1 text-[11px] font-semibold text-[var(--sem-green-text)]"
            >
              <Upload className="h-3 w-3" /> Import
            </button>
          </div>
        </div>
        {diffSummary && (
          <pre className="whitespace-pre-wrap border border-[var(--sem-amber-border)] bg-[var(--sem-amber-bg)] p-2 font-mono-tab text-[11px] text-[var(--sem-amber-text)]">
            {diffSummary}
          </pre>
        )}
        <textarea
          value={configText}
          onChange={(e) => setConfigText(e.target.value)}
          spellCheck={false}
          className="min-h-80 flex-1 border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2.5 font-mono-tab text-[11px] leading-relaxed text-[var(--text-body)] outline-none focus:border-[var(--sem-cyan)]"
        />
        <p className="text-[11px] text-[var(--text-muted)]">
          Inline secrets (passwords, API keys, URL userinfo credentials) are automatically rejected on import and never exported.
        </p>
      </section>
      </div>
    </div>
  )
}
