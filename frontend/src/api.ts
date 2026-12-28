import type {
  CameraRecord,
  DeliveryAttempt,
  DestinationRecord,
  DiagnosticsPayload,
  EventRow,
  HealthSnapshot,
  OutboxItem,
} from './types'

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  })
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const data = await res.json()
      if (data?.detail) msg = String(data.detail)
    } catch {
      // ignore parse error
    }
    throw new Error(msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => req<HealthSnapshot>('/api/health'),
  cameras: () => req<CameraRecord[]>('/api/cameras'),
  saveCamera: (cam: Partial<CameraRecord> & { cameraId: string }) =>
    req<{ ok: boolean; cameraId: string; configRevision: string; zoneOverlaps: unknown[] }>(
      `/api/cameras/${encodeURIComponent(cam.cameraId)}`,
      { method: 'PUT', body: JSON.stringify(stripRuntime(cam)) },
    ),
  setCameraCredentials: (cameraId: string, username: string, password: string) =>
    req<{ ok: boolean; cameraId: string; credentialRef: string; credentialPresent: boolean; credentialBackend: 'dpapi'; configRevision: string }>(
      `/api/cameras/${encodeURIComponent(cameraId)}/credentials`,
      { method: 'PUT', body: JSON.stringify({ username, password }) },
    ),
  clearCameraCredentials: (cameraId: string) =>
    req<{ ok: boolean; cameraId: string; credentialRef: null; credentialPresent: boolean; credentialBackend: 'none'; configRevision: string }>(
      `/api/cameras/${encodeURIComponent(cameraId)}/credentials`,
      { method: 'DELETE' },
    ),
  saveSettings: (settings: {
    mode: 'simulation' | 'local' | 'webhook'
    globalPrefixFilter: string
    evidence: { captureCrop: boolean; captureFrame: boolean; retentionDays: number; storagePath: string }
  }) =>
    req<{ ok: boolean; configRevision: string; settings: Record<string, unknown> }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(settings),
    }),
  cloneCamera: (cameraId: string) =>
    req<{ ok: boolean; cameraId: string }>(`/api/cameras/${encodeURIComponent(cameraId)}/clone`, {
      method: 'POST',
    }),
  startCamera: (cameraId: string) =>
    req<{ ok: boolean }>(`/api/cameras/${encodeURIComponent(cameraId)}/start`, { method: 'POST' }),
  stopCamera: (cameraId: string) =>
    req<{ ok: boolean }>(`/api/cameras/${encodeURIComponent(cameraId)}/stop`, { method: 'POST' }),
  startAll: () => req<{ ok: boolean }>('/api/engine/start', { method: 'POST' }),
  stopAll: () => req<{ ok: boolean }>('/api/engine/stop', { method: 'POST' }),
  events: (params?: { cameraId?: string; q?: string; deliveryStatus?: string; limit?: number }) => {
    const qs = new URLSearchParams()
    if (params?.cameraId) qs.set('cameraId', params.cameraId)
    if (params?.q) qs.set('q', params.q)
    if (params?.deliveryStatus) qs.set('deliveryStatus', params.deliveryStatus)
    qs.set('limit', String(params?.limit ?? 100))
    return req<EventRow[]>(`/api/events?${qs.toString()}`)
  },
  outbox: (status?: string) =>
    req<{ summary: HealthSnapshot['outbox']; items: OutboxItem[] }>(
      status ? `/api/outbox?status=${encodeURIComponent(status)}` : '/api/outbox',
    ),
  attempts: (eventId: string, destinationId: string) =>
    req<DeliveryAttempt[]>(
      `/api/outbox/${encodeURIComponent(eventId)}/${encodeURIComponent(destinationId)}/attempts`,
    ),
  retryOutbox: (eventId: string, destinationId: string) =>
    req<{ ok: boolean; processed: number }>(
      `/api/outbox/${encodeURIComponent(eventId)}/${encodeURIComponent(destinationId)}/retry`,
      { method: 'POST' },
    ),
  reviewOutbox: (eventId: string, destinationId: string) =>
    req<{ ok: boolean }>(
      `/api/outbox/${encodeURIComponent(eventId)}/${encodeURIComponent(destinationId)}/review`,
      { method: 'POST' },
    ),
  checkReceipt: (eventId: string, destinationId: string) =>
    req<{ ok: boolean; outcome: string; httpStatus: number | null; error: string | null }>(
      `/api/outbox/${encodeURIComponent(eventId)}/${encodeURIComponent(destinationId)}/check-receipt`,
      { method: 'POST' },
    ),
  destinations: () => req<DestinationRecord[]>('/api/destinations'),
  saveDestination: (dest: Partial<DestinationRecord> & { destinationId: string }) =>
    req<{ ok: boolean; warnings: string[] }>(
      `/api/destinations/${encodeURIComponent(dest.destinationId)}`,
      { method: 'PUT', body: JSON.stringify(stripDestMeta(dest)) },
    ),
  probeDestination: (destinationId: string) =>
    req<{ ok: boolean; httpStatus?: number | null; durationMs?: number; error?: string; message?: string; capabilities?: unknown }>(
      `/api/destinations/${encodeURIComponent(destinationId)}/probe`,
      { method: 'POST' },
    ),
  getConfig: () => req<{ configRevision: string; config: Record<string, unknown>; pendingOutboxByDestination: Record<string, number> }>('/api/config'),
  diffConfig: (raw: Record<string, unknown>) =>
    req<{ cameras: { added: string[]; updated: string[]; removed: string[] }; destinations: { added: string[]; updated: string[]; removed: string[] }; warnings: string[]; incomingRevision: string }>(
      '/api/config/diff',
      { method: 'POST', body: JSON.stringify(raw) },
    ),
  importConfig: (raw: Record<string, unknown>) =>
    req<{ ok: boolean; configRevision: string; diff: { warnings: string[] } }>(
      '/api/config/import',
      { method: 'POST', body: JSON.stringify(raw) },
    ),
  diagnostics: () => req<DiagnosticsPayload>('/api/diagnostics'),
}

function stripRuntime(cam: Partial<CameraRecord>) {
  const {
    runtime: _r,
    zoneOverlaps: _z,
    credentialPresent: _cp,
    credentialBackend: _cb,
    dpapiSupported: _ds,
    ...rest
  } = cam
  return rest
}

function stripDestMeta(dest: Partial<DestinationRecord>) {
  const { pendingCount: _p, credentialPresent: _c, ...rest } = dest
  return rest
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '--:--:--'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toISOString().slice(11, 23) + 'Z'
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}
