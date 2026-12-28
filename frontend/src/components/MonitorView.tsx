import React, { useEffect, useState } from 'react'
import { Maximize2, Minimize2, Play, Square, AlertTriangle, ExternalLink } from 'lucide-react'
import type { CameraRecord, EventRow } from '../types'
import { fmtTime } from '../api'
import { StatusBadge, cameraStateTone, deliveryTone } from './StatusBadge'

type GridMode = 'auto' | '1x1' | '2x2' | '3x3'

export function MonitorView({
  cameras,
  events,
  onStartAll,
  onStopAll,
  onStartCam,
  onStopCam,
  onOpenEvent,
}: {
  cameras: CameraRecord[]
  events: EventRow[]
  onStartAll: () => void
  onStopAll: () => void
  onStartCam: (id: string) => void
  onStopCam: (id: string) => void
  onOpenEvent: (row: EventRow) => void
}) {
  const [grid, setGrid] = useState<GridMode>('auto')
  const [maximizedId, setMaximizedId] = useState<string | null>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return
      if (e.key === '1') setGrid('1x1')
      if (e.key === '2') setGrid('2x2')
      if (e.key === '3') setGrid('3x3')
      if (e.key === 'Escape') setMaximizedId(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const visibleCameras = maximizedId ? cameras.filter((c) => c.cameraId === maximizedId) : cameras

  const gridClass =
    maximizedId || grid === '1x1'
      ? 'grid-cols-1'
      : grid === '2x2'
        ? 'grid-cols-1 md:grid-cols-2'
        : grid === '3x3'
          ? 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3'
          : cameras.length <= 1
            ? 'grid-cols-1'
            : cameras.length <= 4
              ? 'grid-cols-1 md:grid-cols-2'
              : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3'

  return (
    <div className="flex h-full min-h-0">
      {/* Camera grid column */}
      <div className="flex min-w-0 flex-1 flex-col border-r border-[#232d3b]">
        {/* Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232d3b] bg-[#11161d] px-3 py-2">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">Layout</span>
            {(['auto', '1x1', '2x2', '3x3'] as GridMode[]).map((m) => (
              <button
                key={m}
                id={`grid-mode-${m}`}
                onClick={() => {
                  setMaximizedId(null)
                  setGrid(m)
                }}
                className={`border px-2 py-1 text-[11px] font-mono-tab uppercase transition-colors ${
                  !maximizedId && grid === m
                    ? 'border-[#38bdf8] bg-[#38bdf8]/15 text-[#7dd3fc]'
                    : 'border-[#232d3b] bg-[#161d26] text-[#98a6b8] hover:border-[#324052] hover:text-[#e6edf5]'
                }`}
              >
                {m}
              </button>
            ))}
            <span className="ml-2 text-[10px] text-[#69788b] hidden sm:inline">Keys: 1/2/3 · Double-click to maximize</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              id="btn-start-all"
              onClick={onStartAll}
              className="inline-flex items-center gap-1.5 border border-[#22c55e]/50 bg-[#22c55e]/12 px-2.5 py-1 text-[11px] font-medium text-[#4ade80] hover:bg-[#22c55e]/20"
            >
              <Play className="h-3 w-3" /> Start All
            </button>
            <button
              id="btn-stop-all"
              onClick={onStopAll}
              className="inline-flex items-center gap-1.5 border border-[#324052] bg-[#161d26] px-2.5 py-1 text-[11px] font-medium text-[#cbd5e1] hover:border-[#ef4444]/60 hover:text-[#f87171]"
            >
              <Square className="h-3 w-3" /> Stop All
            </button>
          </div>
        </div>

        {/* Feed grid */}
        <div className="flex-1 overflow-auto p-3">
          {visibleCameras.length === 0 ? (
            <div className="flex h-64 items-center justify-center border border-dashed border-[#324052] text-[#98a6b8]">
              No cameras configured. Add one in Cameras &amp; Zones.
            </div>
          ) : (
            <div className={`grid gap-3 ${gridClass}`}>
              {visibleCameras.map((cam) => {
                const rt = cam.runtime
                const state = rt?.state ?? (cam.enabled ? 'idle' : 'disabled')
                const isMax = maximizedId === cam.cameraId
                const pulsingSet = new Set(rt?.pulsingZones ?? [])
                return (
                  <div
                    key={cam.cameraId}
                    id={`cam-tile-${cam.cameraId}`}
                    onDoubleClick={() => setMaximizedId(isMax ? null : cam.cameraId)}
                    className="flex flex-col border border-[#232d3b] bg-[#11161d]"
                  >
                    {/* Tile header */}
                    <div className="flex items-center justify-between gap-2 border-b border-[#232d3b] bg-[#141a22] px-2.5 py-1.5">
                      <div className="flex min-w-0 items-center gap-2">
                        <StatusBadge label={state} tone={cameraStateTone(state)} dot />
                        <span className="truncate font-semibold text-[#e6edf5]">{cam.name}</span>
                        <span className="truncate text-[11px] text-[#69788b] font-mono-tab">
                          {cam.stationId || cam.cameraId}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        {cam.source.type === 'simulation' && <StatusBadge label="SIMULATION" tone="gray" />}
                        <button
                          onClick={() => (rt?.running ? onStopCam(cam.cameraId) : onStartCam(cam.cameraId))}
                          title={rt?.running ? 'Stop feed' : 'Start feed'}
                          className="border border-[#232d3b] bg-[#161d26] p-1 text-[#98a6b8] hover:border-[#324052] hover:text-[#e6edf5]"
                        >
                          {rt?.running ? <Square className="h-3 w-3" /> : <Play className="h-3 w-3" />}
                        </button>
                        <button
                          onClick={() => setMaximizedId(isMax ? null : cam.cameraId)}
                          title={isMax ? 'Restore grid' : 'Maximize feed'}
                          className="border border-[#232d3b] bg-[#161d26] p-1 text-[#98a6b8] hover:border-[#324052] hover:text-[#e6edf5]"
                        >
                          {isMax ? <Minimize2 className="h-3 w-3" /> : <Maximize2 className="h-3 w-3" />}
                        </button>
                      </div>
                    </div>

                    {/* Video + SVG vector zone overlay */}
                    <div className="relative aspect-video w-full overflow-hidden bg-[#080b0f]">
                      {rt?.running ? (
                        <img
                          src={`/api/cameras/${encodeURIComponent(cam.cameraId)}/stream`}
                          alt={`${cam.name} live feed`}
                          className="h-full w-full object-fill select-none"
                          draggable={false}
                        />
                      ) : (
                        <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-[#69788b]">
                          <span className="font-mono-tab text-xs uppercase tracking-widest">
                            {cam.enabled ? 'Feed Stopped' : 'Camera Disabled'}
                          </span>
                          {rt?.lastError && (
                            <span className="inline-flex items-center gap-1 text-[11px] text-[#f59e0b]">
                              <AlertTriangle className="h-3 w-3" /> {rt.lastError}
                            </span>
                          )}
                        </div>
                      )}

                      {/* Vector zone overlay */}
                      <svg
                        viewBox="0 0 100 100"
                        preserveAspectRatio="none"
                        className="pointer-events-none absolute inset-0 h-full w-full"
                      >
                        {cam.zones
                          .filter((z) => z.enabled)
                          .map((z) => {
                            const pts = z.points.map(([x, y]) => `${x * 100},${y * 100}`).join(' ')
                            const pulsing = pulsingSet.has(z.zoneId)
                            const count = rt?.activeZoneCounts?.[z.zoneId] ?? 0
                            const minX = Math.min(...z.points.map((p) => p[0])) * 100
                            const minY = Math.min(...z.points.map((p) => p[1])) * 100
                            return (
                              <g key={z.zoneId}>
                                <polygon
                                  points={pts}
                                  fill={z.colorHex}
                                  fillOpacity={pulsing ? 0.32 : count > 0 ? 0.16 : 0.08}
                                  stroke={pulsing ? '#7dd3fc' : z.colorHex}
                                  strokeWidth={pulsing ? 0.9 : 0.45}
                                  className={pulsing ? 'zone-pulse' : ''}
                                />
                                <text
                                  x={minX + 1.2}
                                  y={Math.max(4, minY + 3.8)}
                                  fill="#e6edf5"
                                  fontSize="2.7"
                                  fontFamily="monospace"
                                  fontWeight="600"
                                >
                                  {z.name.toUpperCase()} {count > 0 ? `[${count}]` : ''}
                                </text>
                              </g>
                            )
                          })}

                        {/* Live detection bounding boxes */}
                        {(rt?.detections ?? []).map((det, idx) => {
                          const [x1, y1, x2, y2] = det.bbox
                          return (
                            <g key={`${det.payload}-${idx}`}>
                              <rect
                                x={x1 * 100}
                                y={y1 * 100}
                                width={(x2 - x1) * 100}
                                height={(y2 - y1) * 100}
                                fill="none"
                                stroke="#22c55e"
                                strokeWidth="0.5"
                              />
                              <text
                                x={x1 * 100}
                                y={Math.max(3, y1 * 100 - 1)}
                                fill="#4ade80"
                                fontSize="2.6"
                                fontFamily="monospace"
                                fontWeight="700"
                              >
                                {det.payload}
                              </text>
                            </g>
                          )
                        })}
                      </svg>
                    </div>

                    {/* Tile telemetry footer */}
                    <div className="flex items-center justify-between border-t border-[#232d3b] bg-[#141a22] px-2.5 py-1 text-[11px] font-mono-tab text-[#98a6b8]">
                      <span>
                        <strong className="text-[#e6edf5]">{(rt?.fps ?? 0).toFixed(1)}</strong> FPS ·{' '}
                        <strong className="text-[#e6edf5]">{(rt?.latencyMs ?? 0).toFixed(0)}</strong> ms
                      </span>
                      <span>
                        Tags: <strong className="text-[#38bdf8]">{rt?.activeTags ?? 0}</strong> · Zones:{' '}
                        <strong className="text-[#e6edf5]">{cam.zones.filter((z) => z.enabled).length}</strong>
                      </span>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Live Event Ticker side panel */}
      <aside className="flex w-72 shrink-0 flex-col bg-[#11161d] lg:w-80">
        <div className="flex items-center justify-between border-b border-[#232d3b] px-3 py-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#98a6b8]">
            Live Event Ticker
          </span>
          <span className="font-mono-tab text-[10px] text-[#69788b]">{events.length} shown</span>
        </div>
        <div className="flex-1 overflow-auto divide-y divide-[#1f2835]">
          {events.length === 0 ? (
            <div className="p-4 text-xs text-[#69788b]">
              Waiting for confirmed zone observations… Start simulation to generate real QR detections.
            </div>
          ) : (
            events.slice(0, 40).map((row) => {
              const primaryDelivery = row.deliveries[0]
              const badgeLabel =
                primaryDelivery?.adapterType === 'local_only'
                  ? 'LOCAL'
                  : (primaryDelivery?.status ?? 'LOCAL').replace('_', ' ')
              const badgeTone =
                primaryDelivery?.adapterType === 'local_only'
                  ? 'gray'
                  : deliveryTone(primaryDelivery?.status ?? 'local')
              const eventTone =
                row.event.eventType === 'zone.entered'
                  ? 'text-[#38bdf8]'
                  : row.event.eventType === 'zone.exited'
                    ? 'text-[#98a6b8]'
                    : 'text-[#fbbf24]'

              return (
                <button
                  key={row.event.eventId}
                  onClick={() => onOpenEvent(row)}
                  className="flex w-full flex-col gap-1 px-3 py-2 text-left transition-colors hover:bg-[#161d26]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono-tab text-[10px] text-[#69788b]">
                      {fmtTime(row.event.confirmedAt)}
                    </span>
                    <StatusBadge label={badgeLabel} tone={badgeTone} />
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-mono-tab text-xs font-semibold text-[#e6edf5]">
                      {row.event.qrPayload}
                    </span>
                    <ExternalLink className="h-3 w-3 shrink-0 text-[#69788b]" />
                  </div>
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="truncate text-[#98a6b8]">
                      {row.event.zoneName} · {row.event.cameraId}
                    </span>
                    <span className={`font-mono-tab text-[10px] ${eventTone}`}>{row.event.eventType}</span>
                  </div>
                </button>
              )
            })
          )}
        </div>
      </aside>
    </div>
  )
}
