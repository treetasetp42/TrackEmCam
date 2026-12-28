"""Tests for secret hygiene, redaction, canonical revision hash, and config import/export."""

from __future__ import annotations

from pathlib import Path

import pytest

from trackemcam.config import (
    DestinationConfig,
    compute_config_revision,
    diff_configs,
    export_config_dict,
    export_config_file,
    load_config_dict,
    load_config_file,
    redact_text,
    redact_url,
    validate_no_secrets,
)


def test_redact_url_and_text() -> None:
    assert redact_url("rtsp://admin:SuperSecret@192.168.1.20:554/stream1") == "rtsp://***@192.168.1.20:554/stream1"
    assert redact_url("https://api.example.test/hook?token=abc123&mode=1") == "https://api.example.test/hook?token=%2A%2A%2A&mode=1"
    raw = "Failed Authorization: Bearer topsecretvalue on rtsp://user:pass@cam.local/live"
    cleaned = redact_text(raw, extra_secrets=("topsecretvalue",))
    assert "topsecretvalue" not in cleaned
    assert "pass" not in cleaned
    assert "***" in cleaned


def test_rejects_inline_secrets_in_config() -> None:
    bad_key = {
        "schema": "trackemcam-config",
        "schemaVersion": 1,
        "destinations": [{"destinationId": "d1", "name": "D1", "apiKey": "raw-secret"}],
    }
    with pytest.raises(ValueError, match="Forbidden secret key"):
        validate_no_secrets(bad_key)

    bad_url = {
        "schema": "trackemcam-config",
        "schemaVersion": 1,
        "cameras": [
            {
                "cameraId": "c1",
                "name": "C1",
                "source": {"type": "rtsp", "url": "rtsp://admin:pw@10.0.0.5/h264"},
            }
        ],
    }
    with pytest.raises(ValueError, match="Inline credentials"):
        load_config_dict(bad_url)


def test_export_import_roundtrip_and_diff_warning(tmp_path: Path) -> None:
    cfg = load_config_file(Path("config/config.example.json"))
    rev1 = compute_config_revision(cfg)
    exported = tmp_path / "exported.json"
    export_config_file(cfg, exported)

    reloaded = load_config_file(exported)
    assert compute_config_revision(reloaded) == rev1
    assert export_config_dict(reloaded) == export_config_dict(cfg)

    cfg.destinations.append(
        DestinationConfig(
            destinationId="hook-1",
            name="Hook 1",
            adapterType="http_receiver_v1",
            baseUrl="https://old.example.test",
        )
    )
    incoming = cfg.model_copy(deep=True)
    incoming.destinations[-1].baseUrl = "https://new.example.test"

    diff = diff_configs(cfg, incoming, pending_outbox_by_dest={"hook-1": 3})
    assert diff["destinations"]["updated"] == ["hook-1"]
    assert any("remain bound to the original URL" in w for w in diff["warnings"])
