<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-horizontal-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/logo-horizontal-light.png" />
  <img alt="TrackEmCam" src="docs/assets/logo-horizontal-light.png" width="360" />
</picture>

**TrackEmCam** (*"Track 'em Cam"*) is a standalone, open-source multi-camera monitoring tool with QR/ArUco zone tracking, local evidence capture, and reliable webhook/API delivery.

> **Status:** Milestone 1 merged into `main`. Brand identity assets and Dark/Light/System console theming are included under `docs/assets/` and **Settings → Appearance & Theme**. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Quickstart (Simulation Mode)

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Run the console (serves pre-built static UI at http://127.0.0.1:8080)
.venv/bin/trackemcam

# Run tests (disposable temp directories + fake HTTP receiver)
.venv/bin/pytest -v
```

### Frontend Development

```bash
npm --prefix frontend install
npm --prefix frontend run build   # outputs static bundle to trackemcam/web/static/
npm --prefix frontend run dev     # optional live dev server proxying /api and /ws
```

## Goals

- **Works out of the box locally** — no external backend required; defaults to local SQLite + disk storage.
- **Hardware-optional** — supports RTSP streams, webcams, video files, and a built-in **simulation mode** so anyone cloning the repo can try it without cameras.
- **Clean, documented webhook contract** — neutral JSON event schema (`trackemcam-observation` v1) with idempotent `202 Accepted` delivery and receipt lookup.
- **Industrial console UX** — dark, high-contrast operator interface designed for 24/7 clarity, fast scanning, and low error rate.
- **Generic & open-source** — clean naming with no company- or warehouse-specific logic.

## Architecture (3 Decoupled Layers)

1. **Vision & Zone Engine** (`trackemcam/engine/`) — camera source abstraction (RTSP, webcam, video file, simulation) with credential redaction, pluggable QR/ArUco detectors with optional prefix filters, normalized polygon/rectangle zone tracking (`zone.entered`, `zone.exited`, `tracking.lost`), and SHA-256-verified evidence snapshots.
2. **Delivery & Output Adapters** (`trackemcam/adapters/`) — `local_only` by default, plus `http_receiver_v1` backed by a persistent SQLite outbox (`(event_id, destination_id)`) with exponential backoff, destination URL binding, strict TLS, and redirects disabled.
3. **Monitor Console UI** (`trackemcam/web/`) — proposed **FastAPI + Web UI** industrial gate / SCADA console covering `Monitor`, `Cameras & Zones`, `Events & Evidence`, `Delivery Queue`, `Settings`, and `Diagnostics`.

## Data Layer

- Single **WAL-mode SQLite** database (`data/trackemcam.sqlite3`) with normalized tables:
  `cameras`, `zones`, `events` (immutable), `evidence` (`sha256` + expiry), `destinations`, `delivery_outbox` (keyed by `(event_id, destination_id)`), and `delivery_attempts`.
- Portable **JSON config import/export** without secrets (credentials referenced via `credential_ref` only).

## Neutral Observation Event (`v1`)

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

## Webhook Contract (`http_receiver_v1`)

- `GET  {baseUrl}/api/v1/camera-observations/capabilities`
- `POST {baseUrl}/api/v1/camera-observations` (`Idempotency-Key: <eventId>`, expects durable `202 Accepted`)
- `GET  {baseUrl}/api/v1/camera-observations/{eventId}` (receipt/status lookup)

## Configuration

Only the simulation example config is tracked in git:

- [`config/config.example.json`](config/config.example.json) — default simulation profile with zero secrets.
- Runtime state (`data/`, `*.sqlite3*`, `logs/`), `.env`, and local overrides (`config/*.local.json`) are ignored via `.gitignore`.

## Brand Assets

Theme-matched transparent PNG variants are stored under [`docs/assets/`](docs/assets/) (dark = `#f1f5f9` ink + `#e5283a` red accent; light = `#0f172a` ink + `#e5283a` red accent):

| Variant | Files | Recommended Use |
|---|---|---|
| **Horizontal lockup** | `logo-horizontal-dark.png`, `logo-horizontal-light.png` | README banner, documentation headers, wide screens |
| **Stacked lockup** | `logo-stacked-dark.png`, `logo-stacked-light.png` | Splash cards, social previews, vertical badges |
| **Icon mark** | `logo-mark-dark.png`, `logo-mark-light.png` | Console top status bar & browser favicon |

## License

MIT License — see [LICENSE](LICENSE).
