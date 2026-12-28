# TrackEmCam Architecture

> **TrackEmCam** (*"Track 'em Cam"*) is a standalone, open-source multi-camera monitoring tool with QR/ArUco zone tracking, local evidence capture, and reliable webhook/API delivery.

## 1. Goals & Design Principles

- **Local-first, works out of the box** — zero external backend required; default mode stores events and evidence locally in SQLite and on disk.
- **Hardware-optional** — supports RTSP streams, webcams, video files, and a built-in **simulation mode** so anyone cloning the repo can evaluate the full pipeline immediately.
- **Clean, neutral contract** — generic domain naming with no company- or warehouse-specific logic; external consumers integrate via a small, documented webhook API.
- **Failure-transparent & durable** — clearly separates **physical detection**, **local storage**, and **external API receipt**. No silent drops, no silent credential leaks, no silent URL redirects of queued events.
- **Strict secret hygiene** — credentials never appear in JSON configs, exports, or logs; only named references (`credential_ref`) are stored in the database and config files.

---

## 2. High-Level Architecture (3 Decoupled Layers)

```text
┌──────────────────────────────────────────────────────────────────────┐
│ 3. Monitor UI  (trackemcam/web/ or trackemcam/ui/)                   │
│    Industrial gate / SCADA console — Monitor, Cameras & Zones,       │
│    Events & Evidence, Delivery Queue, Settings, Diagnostics          │
└───────────────────────────────▲──────────────────────────────────────┘
                                │ Local HTTP + WebSocket / SSE (JSON)
┌───────────────────────────────▼──────────────────────────────────────┐
│ Core Service & Data Layer  (trackemcam/storage/, trackemcam/config/) │
│    Single WAL-mode SQLite DB + evidence store + config import/export │
└───────────▲──────────────────────────────────────────────▲───────────┘
            │                                              │
┌───────────┴────────────────────────┐   ┌─────────────────┴───────────┐
│ 1. Vision & Zone Engine            │   │ 2. Delivery & Output        │
│    (trackemcam/engine/)            │   │    Adapters                 │
│  - Source abstraction (RTSP,       │   │    (trackemcam/adapters/)   │
│    webcam, video, simulation)      │   │  - Local only (default)     │
│  - Pluggable detectors (QR, ArUco) │   │  - HTTP Receiver v1         │
│  - Prefix filters (global/cam)     │   │  - Generic Webhook / MQTT   │
│  - Polygon/rect zone state machine │   │    (future)                 │
│  - Evidence crop/frame saver       │   │  - Outbox worker + backoff  │
└────────────────────────────────────┘   └─────────────────────────────┘
```

### Layer 1: Vision & Zone Engine (`trackemcam/engine/`)

- **Camera source abstraction** (`sources/`):
  - `simulation` — synthetic moving QR/ArUco frames generated in-process (default out-of-the-box source).
  - `rtsp` — OpenCV/FFmpeg stream reader with bounded exponential backoff reconnection, frame-drop protection, and credential redaction in all logs/errors.
  - `webcam` — local device index capture.
  - `video_file` — deterministic playback (with optional loop) for regression testing and replay.
- **Pluggable detectors** (`detectors/`):
  - Common detector interface returning normalized tag observations (`detector_type`, `payload`, `bbox`, `corners`, `confidence`).
  - Built-in Milestone 1 detectors: **QR Code** (OpenCV) and **ArUco Markers** (OpenCV `cv2.aruco`).
  - Optional literal **prefix filtering**: global default with per-camera override (empty = accept all).
- **Zone tracker** (`zones/`):
  - Polygon and rectangle geometry using normalized `[0.0 .. 1.0]` image coordinates so zones remain stable across camera resolution changes.
  - Stable UUID `zone_id` completely decoupled from display `zoneName`.
  - Hysteresis/confirmation debounce (`observedAt` vs `confirmedAt`) emitting three physical event types:
    - `zone.entered`
    - `zone.exited`
    - `tracking.lost`
  - Overlap validation warnings in configuration and editor.
- **Evidence saver** (`evidence.py`):
  - Saves bounded JPEG/PNG evidence (`crop` and/or full `frame`) under `data/evidence/`.
  - Computes `sha256`, byte size, dimensions, and `expires_at` per retention policy; writes metadata row to SQLite `evidence` table.
  - Background retention sweeper removes expired files and marks `purged_at` without ever deleting immutable event rows.

### Layer 2: Delivery & Output Adapters (`trackemcam/adapters/`)

- **`local_only`** *(default)* — records observations and evidence locally in SQLite and on disk. No outbound network calls.
- **`http_receiver_v1`** — durable webhook delivery contract:
  - `GET  {baseUrl}/api/v1/camera-observations/capabilities` — probe server compatibility and supported features.
  - `POST {baseUrl}/api/v1/camera-observations` with header `Idempotency-Key: <eventId>` — expects durable `202 Accepted`.
  - `GET  {baseUrl}/api/v1/camera-observations/{eventId}` — receipt/status reconciliation lookup.
  - Backed by persistent SQLite `delivery_outbox` keyed by `(event_id, destination_id)` with exponential backoff + jitter and lease locking.
  - **Destination binding**: each outbox row snapshots `bound_base_url` at enqueue time so editing a destination URL never silently redirects pending events to a different endpoint.
  - **Security invariants**:
    - Strict TLS certificate verification (`tls_verify = true`, never silently disabled).
    - HTTP redirects disallowed (`allow_redirects = false`; `3xx` logged as `redirect_blocked`).
    - Secrets resolved strictly from environment variables or OS keyring via `credential_ref`; never persisted in JSON configs or emitted in logs.
    - Error bodies and URLs redacted before writing to `delivery_attempts` or logs.
- **Future adapters**: `generic_webhook` (configurable payload/headers), `mqtt` (broker publish).

### Layer 3: Monitor UI (`trackemcam/web/` or `trackemcam/ui/`)

See [Section 6: UI Framework Recommendation & Wireframe](#6-ui-framework-recommendation--wireframe) for full industrial console design and framework comparison.

---

## 3. Neutral Observation Event Schema (`v1`)

All physical observations are serialized in the following neutral JSON schema (`trackemcam-observation`, version `1`):

```json
{
  "schema": "trackemcam-observation",
  "schemaVersion": 1,
  "eventId": "uuid",
  "eventType": "zone.entered",
  "cameraId": "cam-01",
  "cameraName": "Front Camera",
  "stationId": "Area 1",
  "zoneId": "stable-zone-id",
  "zoneName": "Drop Zone A",
  "qrPayload": "TAG_00042",
  "observedAt": "2026-12-28T05:00:00.000Z",
  "confirmedAt": "2026-12-28T05:00:00.700Z",
  "configRevision": "hash",
  "evidenceReference": null
}
```

| Field | Type | Notes |
|---|---|---|
| `schema` | string | Fixed `"trackemcam-observation"` |
| `schemaVersion` | integer | Fixed `1` for this contract |
| `eventId` | string (UUID) | Unique event identifier; reused as `Idempotency-Key` |
| `eventType` | enum | `zone.entered`, `zone.exited`, `tracking.lost` |
| `cameraId` | string | Stable camera identifier |
| `cameraName` | string | Human-readable snapshot at observation time |
| `stationId` | string | Logical station/area label |
| `zoneId` | string (UUID) | Stable zone identifier, independent of `zoneName` |
| `zoneName` | string | Human-readable snapshot at observation time |
| `qrPayload` | string | Decoded QR or ArUco marker payload |
| `observedAt` | ISO-8601 UTC | First frame timestamp where candidate state began |
| `confirmedAt` | ISO-8601 UTC | Timestamp when debounce/hysteresis confirmed the event |
| `configRevision` | string | SHA-256 hash prefix of canonical non-secret config |
| `evidenceReference` | string \| null | Local evidence ID / relative reference when captured |

---

## 4. Data Layer (Single WAL-Mode SQLite Database)

All persistent state lives in a single SQLite database (`data/trackemcam.sqlite3`). Every connection initializes:

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
```

### Normalized Schema

| Table | Primary Key | Responsibility |
|---|---|---|
| `schema_migrations` | `version` | Versioned forward-only schema migrations |
| `app_settings` | `key` | Non-secret global preferences (prefix defaults, retention, active mode) |
| `cameras` | `camera_id` | Typed source config (`rtsp`, `webcam`, `video_file`, `simulation`), pluggable detector list, per-camera prefix override, `credential_ref` |
| `zones` | `zone_id` (UUID) | Camera FK, geometry type (`polygon` \| `rectangle`), normalized points JSON, display name/color, optional `metadata_json` |
| `events` | `event_id` (UUID) | **Immutable** append-only observation events (guarded by `BEFORE UPDATE`/`BEFORE DELETE` abort triggers) |
| `evidence` | `evidence_id` (UUID) | Snapshot metadata (`crop` \| `frame`), `event_id` FK, `relative_path`, `sha256`, `byte_size`, dimensions, `expires_at`, `purged_at` |
| `destinations` | `destination_id` | Output adapter definitions, `base_url`, strict TLS / no-redirect flags, retry policy JSON, `credential_ref` |
| `delivery_outbox` | `(event_id, destination_id)` | Durable per-destination queue, `bound_base_url` snapshot, `idempotency_key`, status, backoff schedule, remote receipt |
| `delivery_attempts` | `attempt_id` | Append-only audit log of every HTTP `POST`/`GET` attempt with timing, status, outcome, and redacted error/snippet |

### Key Relational Details

```sql
CREATE TABLE cameras (
    camera_id            TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    station_id           TEXT NOT NULL DEFAULT '',
    enabled              INTEGER NOT NULL DEFAULT 1,
    source_type          TEXT NOT NULL CHECK (source_type IN ('rtsp', 'webcam', 'video_file', 'simulation')),
    source_config_json   TEXT NOT NULL,           -- typed non-secret config (no passwords)
    detectors_json       TEXT NOT NULL,           -- e.g. [{"type":"qr"},{"type":"aruco","dict":"DICT_4X4_50"}]
    prefix_filter        TEXT,                    -- NULL = inherit global; "" = allow all
    credential_ref       TEXT,                    -- env var / keyring key name only
    config_revision      TEXT NOT NULL,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE zones (
    zone_id              TEXT PRIMARY KEY,        -- stable UUID, independent of name
    camera_id            TEXT NOT NULL REFERENCES cameras(camera_id) ON DELETE CASCADE,
    name                 TEXT NOT NULL,
    geometry_type        TEXT NOT NULL CHECK (geometry_type IN ('polygon', 'rectangle')),
    points_json          TEXT NOT NULL,           -- normalized [[x, y], ...] in [0.0..1.0]
    color_hex            TEXT NOT NULL DEFAULT '#38bdf8',
    metadata_json        TEXT NOT NULL DEFAULT '{}',
    enabled              INTEGER NOT NULL DEFAULT 1,
    sort_order           INTEGER NOT NULL DEFAULT 0,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE events (
    event_id             TEXT PRIMARY KEY,        -- UUID, also used as Idempotency-Key
    schema_name          TEXT NOT NULL DEFAULT 'trackemcam-observation',
    schema_version       INTEGER NOT NULL DEFAULT 1,
    event_type           TEXT NOT NULL CHECK (event_type IN ('zone.entered', 'zone.exited', 'tracking.lost')),
    camera_id            TEXT NOT NULL,           -- snapshot (survives camera rename/delete)
    camera_name          TEXT NOT NULL,
    station_id           TEXT NOT NULL,
    zone_id              TEXT NOT NULL,           -- stable UUID snapshot
    zone_name            TEXT NOT NULL,
    qr_payload           TEXT NOT NULL,
    detector_type        TEXT NOT NULL,
    observed_at          TEXT NOT NULL,
    confirmed_at         TEXT NOT NULL,
    config_revision      TEXT NOT NULL,
    evidence_reference   TEXT,
    payload_json         TEXT NOT NULL,           -- exact serialized v1 JSON payload
    created_at           TEXT NOT NULL
);

CREATE TRIGGER trg_events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'events table is immutable');
END;

CREATE TRIGGER trg_events_no_delete
BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'events table is immutable');
END;

CREATE TABLE evidence (
    evidence_id          TEXT PRIMARY KEY,        -- UUID
    event_id             TEXT NOT NULL REFERENCES events(event_id) ON DELETE RESTRICT,
    kind                 TEXT NOT NULL CHECK (kind IN ('crop', 'frame')),
    relative_path        TEXT NOT NULL,
    mime_type            TEXT NOT NULL,
    byte_size            INTEGER NOT NULL,
    sha256               TEXT NOT NULL CHECK (length(sha256) = 64),
    width                INTEGER NOT NULL,
    height               INTEGER NOT NULL,
    created_at           TEXT NOT NULL,
    expires_at           TEXT,
    purged_at            TEXT
);

CREATE TABLE destinations (
    destination_id       TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    adapter_type         TEXT NOT NULL CHECK (adapter_type IN ('local_only', 'http_receiver_v1', 'generic_webhook', 'mqtt')),
    base_url             TEXT,
    enabled              INTEGER NOT NULL DEFAULT 1,
    tls_verify           INTEGER NOT NULL DEFAULT 1 CHECK (tls_verify = 1),
    allow_redirects      INTEGER NOT NULL DEFAULT 0 CHECK (allow_redirects = 0),
    timeout_seconds      REAL NOT NULL DEFAULT 10.0,
    retry_policy_json    TEXT NOT NULL,
    credential_ref       TEXT,                    -- env var / keyring key name only
    config_json          TEXT NOT NULL DEFAULT '{}',
    config_revision      TEXT NOT NULL,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE delivery_outbox (
    event_id             TEXT NOT NULL REFERENCES events(event_id) ON DELETE RESTRICT,
    destination_id       TEXT NOT NULL REFERENCES destinations(destination_id) ON DELETE RESTRICT,
    bound_base_url       TEXT NOT NULL,           -- destination snapshot at enqueue time
    idempotency_key      TEXT NOT NULL,           -- equals event_id
    status               TEXT NOT NULL CHECK (status IN ('queued', 'retrying', 'accepted', 'needs_review', 'skipped')),
    attempt_count        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at      TEXT,
    last_http_status     INTEGER,
    last_error           TEXT,                    -- redacted
    remote_receipt_json  TEXT,
    accepted_at          TEXT,
    locked_by            TEXT,
    locked_until         TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    PRIMARY KEY (event_id, destination_id)
);

CREATE TABLE delivery_attempts (
    attempt_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id             TEXT NOT NULL,
    destination_id       TEXT NOT NULL,
    attempt_number       INTEGER NOT NULL,
    request_method       TEXT NOT NULL CHECK (request_method IN ('POST', 'GET')),
    request_url          TEXT NOT NULL,           -- redacted
    started_at           TEXT NOT NULL,
    completed_at         TEXT NOT NULL,
    duration_ms          INTEGER NOT NULL,
    http_status          INTEGER,
    outcome              TEXT NOT NULL CHECK (outcome IN (
                             'accepted', 'receipt_confirmed', 'retryable_error',
                             'permanent_error', 'timeout', 'tls_error', 'redirect_blocked'
                         )),
    error_detail         TEXT,                    -- redacted
    response_snippet     TEXT,                    -- truncated & redacted
    FOREIGN KEY (event_id, destination_id)
        REFERENCES delivery_outbox(event_id, destination_id) ON DELETE RESTRICT
);
```

### Indexes

- `idx_zones_camera_id` on `zones(camera_id)`
- `idx_events_confirmed_at` on `events(confirmed_at DESC)`
- `idx_events_camera_zone` on `events(camera_id, zone_id, confirmed_at DESC)`
- `idx_events_payload` on `events(qr_payload)`
- `idx_evidence_event_id` on `evidence(event_id)`
- `idx_evidence_expires_at` on `evidence(expires_at)` where `purged_at IS NULL`
- `idx_outbox_pending` on `delivery_outbox(status, next_attempt_at)` where `status IN ('queued', 'retrying')`
- `idx_attempts_event_dest` on `delivery_attempts(event_id, destination_id, attempt_number)`

### JSON Config Import / Export (Without Secrets)

- Export writes a portable `trackemcam-config` (`schemaVersion: 1`) document containing `settings`, `cameras`, `zones`, and `destinations` — preserving `camera_id` and `zone_id` UUIDs.
- **Secret stripping**: any secret material (URL userinfo passwords, bearer tokens, raw API keys) is rejected or stripped; only `credential_ref` names are exported.
- **Safe import**: validates schema before writing, previews diff (added/updated/unchanged), computes new `config_revision` SHA-256 hash, never modifies `events`/`evidence`/`delivery_outbox`, and warns loudly if a destination URL changes while pending outbox items exist for that destination.

---

## 5. UI & UX Direction: Industrial Gate / Control-Room Console

- **Theme**: Dark industrial slate/charcoal surfaces, crisp 1px borders, high-contrast text, tabular monospace numerals for IDs, timestamps, FPS, and queue counts.
- **Semantic Status Colors** (restrained, consistent across all views):
  - **Green** — Live / Connected / Delivered (`Accepted`)
  - **Amber** — Degraded / Retrying / Needs attention (`Needs Review`)
  - **Red** — Offline / Error / Gate alert
  - **Blue / Cyan** — Active zone / Selected camera
  - **Neutral Gray** — Idle / Disabled / Simulation
- **Core UX Principles**:
  - Immediate status feedback on every action (never silent failures).
  - Explicit visual distinction between **physical detection**, **local storage**, and **external API receipt**.
  - Destructive or mode-switching actions (e.g., changing webhook destination with pending queue items) require guarded confirmation.
  - Keyboard shortcuts for fast operator navigation and grid switching (`1`/`2`/`3` layouts, `Esc` un-maximize, `Space` pause frame in editor).
  - Unmistakable **SIMULATION** badge whenever a camera is not backed by live hardware.

---

## 6. UI Framework Recommendation & Wireframe

### Framework Choice: **FastAPI + Web UI** *(Recommended)*

| Criterion | FastAPI + Web UI *(Recommended)* | PySide6 / Qt | CustomTkinter |
|---|---|---|---|
| Industrial SCADA visual polish | Excellent (CSS tokens, 1px borders, tabular nums, subtle pulse animations) | Very good, higher styling effort | Limited |
| Multi-camera grid & SVG/Canvas zone editor | Excellent (resolution-independent vector overlays, smooth drag-to-draw) | Good (`QGraphicsView`) | Weak / flicker-prone |
| Headless & remote/wallboard monitoring | Built-in (localhost or LAN browser) | Desktop-only | Desktop-only |
| Decoupled API architecture | Native (UI uses same REST + WS/SSE contract as integrations) | Requires separate layer | Requires separate layer |
| Install footprint (Python runtime) | Light (pre-built static assets served by FastAPI; end users need no Node.js) | Heavy (`~150–250 MB` Qt bindings) | Light |
| Packaging as desktop window later | Easy optional wrapper (`pywebview` / Electron / Tauri) | Native | Native |

> **Confirmed Stack**: Headless Python core with **FastAPI** serving a local REST + WebSocket/SSE API and a dark industrial **Web UI** built with **Vite + React + TypeScript + Tailwind CSS**. Production static assets compile into `trackemcam/web/static/` and are served directly by FastAPI so end users only need Python to run TrackEmCam.

> **Branching Strategy**: Design documentation lives on `main`; feature implementation uses one branch and one pull request per milestone starting with Milestone 1.

### Fixed Shell Wireframe (Operator Console)

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ [■ TrackEmCam]  MODE:[SIM]  CAMS:[3/4 LIVE]  HOOK:[OK · Q:0]  05:00:00Z  [!0]│  <- Top Status Bar
├──────────┬───────────────────────────────────────────────────────────────────┤
│          │                                              │                    │
│ Monitor  │  ┌────────────────────┐ ┌──────────────────┐ │  LIVE EVENT TICKER │
│ Cameras  │  │ cam-01 · Area 1 ●  │ │ cam-02 · Bay 2 ● │ │  05:00:00  TAG_42  │
│ & Zones  │  │   [ZONE A]  SIM    │ │  [ZONE B]   SIM  │ │  Zone A · ACCEPTED │
│          │  │  15.0 FPS · 1 tag  │ │  14.8 FPS · 0    │ │  ────────────────  │
│ Events & │  └────────────────────┘ └──────────────────┘ │  04:59:41  TAG_19  │
│ Evidence │  ┌────────────────────┐ ┌──────────────────┐ │  Zone B · RETRYING │
│          │  │ cam-03 · Gate 1 ●  │ │ cam-04 · Idle  ○ │ │  ────────────────  │
│ Delivery │  │  [ZONE C]   LIVE   │ │   NO SIGNAL      │ │  04:59:12  TAG_07  │
│ Queue    │  │  24.1 FPS · 2 tags │ │   DISABLED       │ │  Zone C · LOCAL    │
│          │  └────────────────────┘ └──────────────────┘ │                    │
│ Settings │  Layout: [1x1] [2x2] [3x3] [AUTO]   [Start All] [Stop All]        │
│ Diag.    │                                                                   │
├──────────┴───────────────────────────────────────────────────────────────────┤
│ Last: cam-01 / Drop Zone A / TAG_00042 (ACCEPTED)   CPU: 14%   Disk: 41.2 GB │  <- Bottom Micro-Strip
└──────────────────────────────────────────────────────────────────────────────┘
```

### Planned Views & Component Breakdown

1. **`Monitor`** (Operator Home)
   - Multi-camera grid (`1×1`, `2×2`, `3×3`, `auto`), double-click tile to maximize.
   - Camera tile overlay: station/name, semantic state dot, FPS/latency, active tag count, `SIMULATION` badge, vector zone overlays with pulse highlight on `zone.entered`.
   - Right-hand live event ticker showing timestamp, payload, zone, and receipt badge (click opens evidence drawer).
   - Guarded Start/Stop controls.
2. **`Cameras & Zones`**
   - Live/paused frame canvas with drag-to-draw polygon/rectangle zone editor and vertex drag handles.
   - Right-hand properties inspector: source type (RTSP / webcam / video / simulation), masked `credential_ref`, detector toggles & prefix filter, zone name/color/stable UUID (read-only), overlap validation warnings.
   - Add / edit / clone camera profile actions.
3. **`Events & Evidence`**
   - Filterable table (date range, camera, zone, tag payload, delivery state).
   - Split inspection pane: evidence crop/frame preview (with `sha256` + expiry indicator) and raw v1 JSON payload inspector.
4. **`Delivery Queue`**
   - Queue tabs/filters: `Queued`, `Retrying`, `Accepted`, `Needs Review`.
   - Shows `bound_base_url`, attempt count, next backoff timer, last HTTP status, and attempt history drawer.
   - Explicit operator actions: **Retry Now**, **Check Receipt (`GET`)**, **Mark Reviewed**, **Export Diagnostics**.
5. **`Settings`**
   - Output adapter selection (`local_only` / `http_receiver_v1`) with guarded switch warnings when queue is non-empty.
   - Global QR prefix filter, evidence storage/retention limits, `credential_ref` checker (never displays raw secrets).
   - JSON config **Import** (with diff preview) and **Export** (secret-free).
6. **`Diagnostics`**
   - Camera reconnect stats, SQLite WAL file sizes & integrity check, disk headroom, redacted log tail, destination capabilities probe (`GET /capabilities`).

---

## 7. Minimal Milestone-1 Folder Layout

```text
TrackEmCam/
├── config/
│   └── config.example.json          # Default simulation profile (no secrets)
├── docs/
│   └── ARCHITECTURE.md              # This design document
├── trackemcam/
│   ├── __init__.py
│   ├── config/
│   │   ├── schema.py                # Pydantic/dataclass models & validation
│   │   ├── io.py                    # Secret-free JSON import/export & revision hash
│   │   └── secrets.py               # credential_ref resolver + log/URL redaction
│   ├── storage/
│   │   ├── db.py                    # SQLite WAL connection & migration runner
│   │   └── repositories.py          # cameras, zones, events, evidence, outbox, attempts
│   ├── engine/
│   │   ├── sources/                 # BaseSource, simulation, video_file, webcam, rtsp
│   │   ├── detectors/               # BaseDetector, qr, aruco, prefix filter
│   │   ├── zones.py                 # Normalized polygon/rect hit test & state machine
│   │   └── evidence.py              # Crop/frame writer, sha256, expiry sweeper
│   ├── adapters/
│   │   ├── base.py                  # OutputAdapter interface
│   │   ├── local_only.py            # Default no-network adapter
│   │   ├── http_receiver_v1.py      # Capabilities, POST w/ Idempotency-Key, GET receipt
│   │   └── worker.py                # Outbox pump, backoff, lease locking, URL binding
│   ├── api/
│   │   └── app.py                   # FastAPI REST + WebSocket/SSE endpoints
│   └── web/                         # Console UI (static assets / build output)
├── tests/
│   ├── test_storage_schema.py       # WAL mode, immutability triggers, composite PK
│   ├── test_config_io.py            # Secret stripping, import/export, revision hash
│   ├── test_zone_tracker.py         # entered/exited/lost + prefix filtering
│   ├── test_simulation_pipeline.py  # End-to-end sim -> SQLite -> evidence
│   └── test_http_receiver_v1.py     # Fake HTTP server: 202, retries, receipt, TLS/no-redirect
├── .gitignore
├── LICENSE
├── pyproject.toml                   # Dependencies, entry point, pytest config
└── README.md
```

### Milestone-1 Verification Strategy

- All tests run in disposable `tmp_path` directories with no hardware or external network dependencies.
- Fake local HTTP receiver validates `Idempotency-Key`, durable `202 Accepted`, `GET` receipt lookup, redirect blocking, exponential backoff, and destination-URL binding across config edits.
- Simulation mode produces reproducible `zone.entered` / `zone.exited` / `tracking.lost` observations with SHA-256-verified evidence crops out of the box.

---

## 8. Repo Hygiene

- `.gitignore` excludes `*.sqlite3*`, `logs/`, `data/`, `.env`, `.env.*` (except `.env.example`), `config/*.local.json`, `build/`, and `dist/`.
- Repository ships only `config/config.example.json` (simulation profile by default, zero credentials).
- All tests and documentation use generic, neutral examples.
