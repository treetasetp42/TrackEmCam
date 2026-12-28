export type ViewKey =
  | 'monitor'
  | 'cameras'
  | 'events'
  | 'queue'
  | 'settings'
  | 'diagnostics'

export interface HealthSnapshot {
  app: string
  version: string
  mode: 'SIM' | 'LOCAL' | 'WEBHOOK'
  configuredMode: string
  configRevision: string
  utcNow: string
  startedAt: string
  cameras: {
    total: number
    enabled: number
    live: number
    degraded: number
    error: number
    simulated: number
  }
  outbox: {
    queued: number
    retrying: number
    accepted: number
    needs_review: number
    skipped: number
  }
  webhookConfigured: boolean
  diskFreeGb: number
  loadAvg1m: number
}

export interface ZoneConfig {
  zoneId: string
  name: string
  geometryType: 'polygon' | 'rectangle'
  points: [number, number][]
  colorHex: string
  enabled: boolean
  metadata: Record<string, unknown>
}

export interface DetectorConfig {
  type: 'qr' | 'aruco'
  enabled: boolean
  dictionary?: string
  payloadPrefix?: string
  detectInverted?: boolean
}

export interface CameraDetection {
  detectorType: string
  payload: string
  bbox: [number, number, number, number]
  center: [number, number]
}

export interface FilteredDetection {
  detectorType: string
  payload: string
}

export interface CameraRuntime {
  cameraId: string
  name: string
  stationId: string
  enabled: boolean
  running: boolean
  state: 'idle' | 'live' | 'degraded' | 'error' | 'disabled'
  sourceType: 'simulation' | 'rtsp' | 'webcam' | 'video_file'
  isSimulated: boolean
  fps: number
  latencyMs: number
  activeTags: number
  lastFrameAt: string | null
  lastError: string | null
  detections: CameraDetection[]
  filteredDetections?: FilteredDetection[]
  activeZoneCounts: Record<string, number>
  pulsingZones: string[]
}

export interface CameraRecord {
  cameraId: string
  name: string
  stationId: string
  enabled: boolean
  source: {
    type: 'simulation' | 'rtsp' | 'webcam' | 'video_file'
    url?: string
    path?: string
    deviceIndex?: number
    width?: number
    height?: number
    fps?: number
    fpsCap?: number
    scenario?: string
    payloads?: string[]
    loop?: boolean
  }
  detectors: DetectorConfig[]
  prefixFilter: string | null
  credentialRef: string | null
  credentialPresent?: boolean
  credentialBackend?: 'dpapi' | 'env' | 'none'
  dpapiSupported?: boolean
  zones: ZoneConfig[]
  runtime: CameraRuntime | null
  zoneOverlaps: { zoneAId: string; zoneAName: string; zoneBId: string; zoneBName: string; message: string }[]
}

export interface ObservationEventV1 {
  schema: string
  schemaVersion: number
  eventId: string
  eventType: 'zone.entered' | 'zone.exited' | 'tracking.lost'
  cameraId: string
  cameraName: string
  stationId: string
  zoneId: string
  zoneName: string
  qrPayload: string
  observedAt: string
  confirmedAt: string
  configRevision: string
  evidenceReference: string | null
}

export interface EvidenceRecord {
  evidence_id: string
  event_id: string
  kind: 'crop' | 'frame'
  relative_path: string
  mime_type: string
  byte_size: number
  sha256: string
  width: number
  height: number
  created_at: string
  expires_at: string | null
  purged_at: string | null
}

export interface EventDeliverySummary {
  destinationId: string
  destinationName: string
  adapterType: string
  boundBaseUrl: string
  status: string
  attemptCount: number
  lastHttpStatus: number | null
  lastError: string | null
  acceptedAt: string | null
  nextAttemptAt: string | null
}

export interface EventRow {
  event: ObservationEventV1
  detectorType: string
  evidence: EvidenceRecord[]
  deliveries: EventDeliverySummary[]
}

export interface OutboxItem {
  eventId: string
  destinationId: string
  destinationName: string
  adapterType: string
  boundBaseUrl: string
  currentBaseUrl: string
  urlDrifted: boolean
  idempotencyKey: string
  status: 'queued' | 'retrying' | 'accepted' | 'needs_review' | 'skipped'
  attemptCount: number
  nextAttemptAt: string | null
  lastHttpStatus: number | null
  lastError: string | null
  remoteReceipt: Record<string, unknown> | null
  acceptedAt: string | null
  cameraId: string
  zoneName: string
  qrPayload: string
  confirmedAt: string
  updatedAt: string
}

export interface DeliveryAttempt {
  attempt_id: number
  attempt_number: number
  request_method: string
  request_url: string
  started_at: string
  completed_at: string
  duration_ms: number
  http_status: number | null
  outcome: string
  error_detail: string | null
  response_snippet: string | null
}

export interface DestinationRecord {
  destinationId: string
  name: string
  adapterType: 'local_only' | 'http_receiver_v1' | 'generic_webhook' | 'mqtt'
  baseUrl: string | null
  enabled: boolean
  tlsVerify: boolean
  allowRedirects: boolean
  timeoutSeconds: number
  retryPolicy: {
    maxAttempts: number
    initialBackoffSeconds: number
    maxBackoffSeconds: number
    jitterRatio: number
  }
  credentialRef: string | null
  config: Record<string, unknown>
  pendingCount: number
  credentialPresent: boolean
}

export interface DiagnosticsPayload {
  health: HealthSnapshot
  database: {
    dbPath: string
    journalMode: string
    foreignKeys: boolean
    integrity: string
    dbBytes: number
    walBytes: number
    shmBytes: number
    tableCounts: Record<string, number>
  }
  cameras: CameraRuntime[]
  credentials: { scope: string; credentialRef: string; present: boolean; backend?: string }[]
  logs: { timestamp: string; level: string; logger: string; message: string }[]
}
