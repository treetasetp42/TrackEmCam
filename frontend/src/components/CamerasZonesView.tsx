import React, { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Copy, Pause, Play, Plus, Save, Trash2 } from 'lucide-react'
import type { CameraRecord, ZoneConfig } from '../types'
import { api } from '../api'
import { StatusBadge, cameraStateTone } from './StatusBadge'

const ZONE_COLORS = ['#38bdf8', '#22c55e', '#f59e0b', '#a855f7', '#06b6d4']

export function CamerasZonesView({
  cameras,
  onRefresh,
  notify,
}: {
  cameras: CameraRecord[]
  onRefresh: () => Promise<void>
  notify: (msg: string, tone?: 'ok' | 'err') => void
}) {
  const [selectedId, setSelectedId] = useState<string | null>(cameras[0]?.cameraId ?? null)
  const [draft, setDraft] = useState<CameraRecord | null>(null)
  const [selectedZoneId, setSelectedZoneId] = useState<string | null>(null)
  const [drawMode, setDrawMode] = useState<'none' | 'rectangle' | 'polygon'>('none')
  const [dragStart, setDragStart] = useState<[number, number] | null>(null)
  const [dragCurr, setDragCurr] = useState<[number, number] | null>(null)
  const [polyPts, setPolyPts] = useState<[number, number][]>([])
  const [paused, setPaused] = useState(false)
  const [frameTick, setFrameTick] = useState(0)
  const svgRef = useRef<SVGSVGElement | null>(null)

  useEffect(() => {
    if (!selectedId && cameras.length > 0) setSelectedId(cameras[0].cameraId)
  }, [cameras, selectedId])

  useEffect(() => {
    const cam = cameras.find((c) => c.cameraId === selectedId)
    if (cam) {
      setDraft(structuredClone(cam))
      setSelectedZoneId((prev) => (cam.zones.some((z) => z.zoneId === prev) ? prev : cam.zones[0]?.zoneId ?? null))
    }
  }, [selectedId])

  useEffect(() => {
    if (paused) return
    const timer = window.setInterval(() => setFrameTick((t) => t + 1), 1200)
    return () => window.clearInterval(timer)
  }, [paused])

  const getNormPoint = (e: React.MouseEvent<SVGSVGElement>): [number, number] => {
    const rect = svgRef.current!.getBoundingClientRect()
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
    return [Number(x.toFixed(4)), Number(y.toFixed(4))]
  }

  const handleSvgMouseDown = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!draft) return
    const pt = getNormPoint(e)
    if (drawMode === 'rectangle') {
      setDragStart(pt)
      setDragCurr(pt)
    } else if (drawMode === 'polygon') {
      setPolyPts((prev) => [...prev, pt])
    }
  }

  const handleSvgMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (drawMode === 'rectangle' && dragStart) {
      setDragCurr(getNormPoint(e))
    }
  }

  const handleSvgMouseUp = () => {
    if (!draft || drawMode !== 'rectangle' || !dragStart || !dragCurr) return
    const x1 = Math.min(dragStart[0], dragCurr[0])
    const y1 = Math.min(dragStart[1], dragCurr[1])
    const x2 = Math.max(dragStart[0], dragCurr[0])
    const y2 = Math.max(dragStart[1], dragCurr[1])
    setDragStart(null)
    setDragCurr(null)
    if (x2 - x1 < 0.03 || y2 - y1 < 0.03) return
    const newZone: ZoneConfig = {
      zoneId: crypto.randomUUID(),
      name: `Zone ${draft.zones.length + 1}`,
      geometryType: 'rectangle',
      points: [
        [x1, y1],
        [x2, y1],
        [x2, y2],
        [x1, y2],
      ],
      colorHex: ZONE_COLORS[draft.zones.length % ZONE_COLORS.length],
      enabled: true,
      metadata: {},
    }
    setDraft({ ...draft, zones: [...draft.zones, newZone] })
    setSelectedZoneId(newZone.zoneId)
    setDrawMode('none')
  }

  const finishPolygon = () => {
    if (!draft || polyPts.length < 3) return
    const newZone: ZoneConfig = {
      zoneId: crypto.randomUUID(),
      name: `Polygon ${draft.zones.length + 1}`,
      geometryType: 'polygon',
      points: polyPts,
      colorHex: ZONE_COLORS[draft.zones.length % ZONE_COLORS.length],
      enabled: true,
      metadata: {},
    }
    setDraft({ ...draft, zones: [...draft.zones, newZone] })
    setSelectedZoneId(newZone.zoneId)
    setPolyPts([])
    setDrawMode('none')
  }

  const handleSave = async () => {
    if (!draft) return
    try {
      const res = await api.saveCamera(draft)
      await onRefresh()
      const warnCount = res.zoneOverlaps?.length ?? 0
      notify(
        warnCount > 0
          ? `Saved ${draft.cameraId} with ${warnCount} zone overlap warning(s)`
          : `Saved ${draft.cameraId} (rev ${res.configRevision.slice(0, 8)})`,
        warnCount > 0 ? 'err' : 'ok',
      )
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Save failed', 'err')
    }
  }

  const handleClone = async () => {
    if (!draft) return
    try {
      const res = await api.cloneCamera(draft.cameraId)
      await onRefresh()
      setSelectedId(res.cameraId)
      notify(`Cloned camera to ${res.cameraId}`, 'ok')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Clone failed', 'err')
    }
  }

  const selectedZone = draft?.zones.find((z) => z.zoneId === selectedZoneId) ?? null
  const updateZone = (patch: Partial<ZoneConfig>) => {
    if (!draft || !selectedZone) return
    setDraft({
      ...draft,
      zones: draft.zones.map((z) => (z.zoneId === selectedZone.zoneId ? { ...z, ...patch } : z)),
    })
  }
  const deleteZone = (zoneId: string) => {
    if (!draft) return
    setDraft({ ...draft, zones: draft.zones.filter((z) => z.zoneId !== zoneId) })
    if (selectedZoneId === zoneId) setSelectedZoneId(null)
  }

  return (
    <div className="flex h-full min-h-0">
      {/* Camera list */}
      <aside className="flex w-64 shrink-0 flex-col border-r border-[#232d3b] bg-[#11161d]">
        <div className="flex items-center justify-between border-b border-[#232d3b] px-3 py-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">Cameras</span>
          <button
            onClick={handleClone}
            disabled={!draft}
            className="inline-flex items-center gap-1 border border-[#232d3b] bg-[#161d26] px-2 py-0.5 text-[10px] text-[#cbd5e1] hover:border-[#324052] disabled:opacity-40"
          >
            <Copy className="h-3 w-3" /> Clone
          </button>
        </div>
        <div className="flex-1 overflow-auto divide-y divide-[#1f2835]">
          {cameras.map((c) => (
            <button
              key={c.cameraId}
              onClick={() => setSelectedId(c.cameraId)}
              className={`flex w-full flex-col gap-1 px-3 py-2.5 text-left transition-colors ${
                selectedId === c.cameraId ? 'bg-[#1c2430] border-l-2 border-l-[#38bdf8]' : 'hover:bg-[#161d26]'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-medium text-[#e6edf5]">{c.name}</span>
                <StatusBadge label={c.runtime?.state ?? 'idle'} tone={cameraStateTone(c.runtime?.state)} dot />
              </div>
              <div className="flex items-center justify-between text-[10px] font-mono-tab text-[#69788b]">
                <span>{c.cameraId}</span>
                <span>{c.zones.length} zones</span>
              </div>
            </button>
          ))}
        </div>
      </aside>

      {/* Center canvas editor */}
      <div className="flex min-w-0 flex-1 flex-col border-r border-[#232d3b]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232d3b] bg-[#11161d] px-3 py-2">
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                setDrawMode(drawMode === 'rectangle' ? 'none' : 'rectangle')
                setPolyPts([])
              }}
              className={`inline-flex items-center gap-1 border px-2 py-1 text-[11px] ${
                drawMode === 'rectangle'
                  ? 'border-[#38bdf8] bg-[#38bdf8]/15 text-[#7dd3fc]'
                  : 'border-[#232d3b] bg-[#161d26] text-[#cbd5e1]'
              }`}
            >
              <Plus className="h-3 w-3" /> Draw Rectangle
            </button>
            <button
              onClick={() => {
                setDrawMode(drawMode === 'polygon' ? 'none' : 'polygon')
                setPolyPts([])
              }}
              className={`inline-flex items-center gap-1 border px-2 py-1 text-[11px] ${
                drawMode === 'polygon'
                  ? 'border-[#38bdf8] bg-[#38bdf8]/15 text-[#7dd3fc]'
                  : 'border-[#232d3b] bg-[#161d26] text-[#cbd5e1]'
              }`}
            >
              <Plus className="h-3 w-3" /> Draw Polygon
            </button>
            {drawMode === 'polygon' && polyPts.length >= 3 && (
              <button
                onClick={finishPolygon}
                className="border border-[#22c55e]/60 bg-[#22c55e]/15 px-2 py-1 text-[11px] text-[#4ade80]"
              >
                Finish ({polyPts.length} pts)
              </button>
            )}
            <button
              onClick={() => setPaused((p) => !p)}
              className="inline-flex items-center gap-1 border border-[#232d3b] bg-[#161d26] px-2 py-1 text-[11px] text-[#cbd5e1]"
            >
              {paused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
              {paused ? 'Resume Preview' : 'Pause Frame'}
            </button>
          </div>
          <button
            id="btn-save-camera"
            onClick={handleSave}
            className="inline-flex items-center gap-1.5 border border-[#38bdf8]/60 bg-[#38bdf8]/15 px-3 py-1 text-[11px] font-semibold text-[#7dd3fc] hover:bg-[#38bdf8]/25"
          >
            <Save className="h-3 w-3" /> Save Camera &amp; Zones
          </button>
        </div>

        <div className="flex-1 overflow-auto p-4">
          {draft && (
            <>
              {(draft.zoneOverlaps?.length ?? 0) > 0 && (
                <div className="mb-3 flex items-center gap-2 border border-[#f59e0b]/45 bg-[#f59e0b]/10 px-3 py-2 text-xs text-[#fbbf24]">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  <span>{draft.zoneOverlaps.map((o) => o.message).join(' ')}</span>
                </div>
              )}

              <div className="relative mx-auto aspect-video w-full max-w-4xl border border-[#324052] bg-[#080b0f]">
                <img
                  src={`/api/cameras/${encodeURIComponent(draft.cameraId)}/frame.jpg?t=${frameTick}`}
                  alt={draft.name}
                  className="h-full w-full object-fill select-none"
                  draggable={false}
                />
                <svg
                  ref={svgRef}
                  viewBox="0 0 100 100"
                  preserveAspectRatio="none"
                  onMouseDown={handleSvgMouseDown}
                  onMouseMove={handleSvgMouseMove}
                  onMouseUp={handleSvgMouseUp}
                  className={`absolute inset-0 h-full w-full ${drawMode !== 'none' ? 'cursor-crosshair' : 'cursor-default'}`}
                >
                  {draft.zones.map((z) => {
                    const isSel = z.zoneId === selectedZoneId
                    const pts = z.points.map(([x, y]) => `${x * 100},${y * 100}`).join(' ')
                    return (
                      <g
                        key={z.zoneId}
                        onClick={(e) => {
                          if (drawMode !== 'none') return
                          e.stopPropagation()
                          setSelectedZoneId(z.zoneId)
                        }}
                      >
                        <polygon
                          points={pts}
                          fill={z.colorHex}
                          fillOpacity={isSel ? 0.25 : 0.1}
                          stroke={isSel ? '#7dd3fc' : z.colorHex}
                          strokeWidth={isSel ? 0.8 : 0.4}
                          strokeDasharray={z.enabled ? undefined : '1.5 1'}
                        />
                      </g>
                    )
                  })}

                  {dragStart && dragCurr && (
                    <rect
                      x={Math.min(dragStart[0], dragCurr[0]) * 100}
                      y={Math.min(dragStart[1], dragCurr[1]) * 100}
                      width={Math.abs(dragCurr[0] - dragStart[0]) * 100}
                      height={Math.abs(dragCurr[1] - dragStart[1]) * 100}
                      fill="#38bdf8"
                      fillOpacity="0.2"
                      stroke="#38bdf8"
                      strokeWidth="0.6"
                      strokeDasharray="1.2 1"
                    />
                  )}

                  {polyPts.length > 0 && (
                    <polyline
                      points={polyPts.map(([x, y]) => `${x * 100},${y * 100}`).join(' ')}
                      fill="none"
                      stroke="#38bdf8"
                      strokeWidth="0.6"
                    />
                  )}
                </svg>
              </div>
              <p className="mx-auto mt-2 max-w-4xl text-[11px] text-[#69788b]">
                {drawMode === 'rectangle'
                  ? 'Drag on the preview frame to draw a normalized rectangle zone.'
                  : drawMode === 'polygon'
                    ? 'Click 3 or more points on the frame, then press Finish.'
                    : 'Click a zone overlay to inspect or edit its properties on the right.'}
              </p>
            </>
          )}
        </div>
      </div>

      {/* Right properties inspector */}
      <aside className="flex w-80 shrink-0 flex-col overflow-auto bg-[#11161d] p-3 gap-4">
        {draft && (
          <>
            <section className="space-y-2 border-b border-[#232d3b] pb-3">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                Camera Properties
              </h3>
              <label className="block space-y-1">
                <span className="text-[11px] text-[#98a6b8]">Display Name</span>
                <input
                  value={draft.name}
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                  className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#e6edf5] outline-none focus:border-[#38bdf8]"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] text-[#98a6b8]">Station / Area</span>
                <input
                  value={draft.stationId}
                  onChange={(e) => setDraft({ ...draft, stationId: e.target.value })}
                  className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#e6edf5] outline-none focus:border-[#38bdf8]"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] text-[#98a6b8]">Prefix Filter Override</span>
                <input
                  placeholder="Blank = inherit global"
                  value={draft.prefixFilter ?? ''}
                  onChange={(e) =>
                    setDraft({ ...draft, prefixFilter: e.target.value === '' ? null : e.target.value })
                  }
                  className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 font-mono-tab text-xs text-[#e6edf5] outline-none focus:border-[#38bdf8]"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] text-[#98a6b8]">Credential Ref (env var name)</span>
                <input
                  placeholder="e.g. CAM_01_RTSP_CRED"
                  value={draft.credentialRef ?? ''}
                  onChange={(e) =>
                    setDraft({ ...draft, credentialRef: e.target.value.trim() || null })
                  }
                  className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 font-mono-tab text-xs text-[#e6edf5] outline-none focus:border-[#38bdf8]"
                />
              </label>
              <div className="flex items-center justify-between pt-1 text-[11px]">
                <span className="text-[#98a6b8]">Source</span>
                <StatusBadge label={draft.source.type.toUpperCase()} tone={draft.source.type === 'simulation' ? 'gray' : 'cyan'} />
              </div>
              <div className="flex items-center gap-4 pt-1">
                {(['qr', 'aruco'] as const).map((dtype) => {
                  const det = draft.detectors.find((d) => d.type === dtype)
                  const checked = det?.enabled ?? false
                  return (
                    <label key={dtype} className="inline-flex items-center gap-1.5 text-xs text-[#cbd5e1]">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) => {
                          const exists = draft.detectors.some((d) => d.type === dtype)
                          const next = exists
                            ? draft.detectors.map((d) => (d.type === dtype ? { ...d, enabled: e.target.checked } : d))
                            : [...draft.detectors, { type: dtype, enabled: e.target.checked }]
                          setDraft({ ...draft, detectors: next })
                        }}
                      />
                      {dtype.toUpperCase()}
                    </label>
                  )
                })}
              </div>
            </section>

            <section className="space-y-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
                Zones ({draft.zones.length})
              </h3>
              <div className="space-y-1">
                {draft.zones.map((z) => (
                  <div
                    key={z.zoneId}
                    onClick={() => setSelectedZoneId(z.zoneId)}
                    className={`flex cursor-pointer items-center justify-between border px-2 py-1.5 text-xs ${
                      selectedZoneId === z.zoneId
                        ? 'border-[#38bdf8] bg-[#1c2430]'
                        : 'border-[#232d3b] bg-[#161d26] hover:border-[#324052]'
                    }`}
                  >
                    <span className="flex items-center gap-2 truncate">
                      <span className="h-2.5 w-2.5 shrink-0" style={{ backgroundColor: z.colorHex }} />
                      <span className="truncate">{z.name}</span>
                    </span>
                    <button
                      onClick={(e) => {
                        e.stopPropagation()
                        deleteZone(z.zoneId)
                      }}
                      className="text-[#69788b] hover:text-[#f87171]"
                      title="Delete zone"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>

              {selectedZone && (
                <div className="mt-3 space-y-2 border border-[#232d3b] bg-[#161d26] p-2.5">
                  <div className="text-[10px] font-mono-tab text-[#69788b]">
                    zoneId: <span className="text-[#cbd5e1]">{selectedZone.zoneId}</span>
                  </div>
                  <label className="block space-y-1">
                    <span className="text-[11px] text-[#98a6b8]">Zone Name</span>
                    <input
                      value={selectedZone.name}
                      onChange={(e) => updateZone({ name: e.target.value })}
                      className="w-full border border-[#232d3b] bg-[#0b0f14] px-2 py-1 text-xs text-[#e6edf5] outline-none focus:border-[#38bdf8]"
                    />
                  </label>
                  <div className="flex items-center justify-between gap-2">
                    <label className="flex items-center gap-2 text-xs text-[#cbd5e1]">
                      <input
                        type="checkbox"
                        checked={selectedZone.enabled}
                        onChange={(e) => updateZone({ enabled: e.target.checked })}
                      />
                      Enabled
                    </label>
                    <input
                      type="color"
                      value={selectedZone.colorHex}
                      onChange={(e) => updateZone({ colorHex: e.target.value })}
                      className="h-6 w-10 border border-[#232d3b] bg-transparent"
                    />
                  </div>
                </div>
              )}
            </section>
          </>
        )}
      </aside>
    </div>
  )
}
