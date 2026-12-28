"""Secret-free JSON config import/export, canonical revision hashing, and diff preview."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .schema import TrackEmCamConfig
from .secrets import has_inline_secret_in_url

_FORBIDDEN_SECRET_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "apikey",
        "api_key",
        "token",
        "access_token",
        "auth_token",
        "authorization",
        "bearer",
        "privatekey",
        "private_key",
    }
)


def _scan_for_secrets(obj: Any, path: str = "$") -> list[str]:
    violations: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            key_lower = str(key).lower()
            child_path = f"{path}.{key}"
            if key_lower in _FORBIDDEN_SECRET_KEYS and value not in (None, ""):
                violations.append(f"Forbidden secret key '{child_path}'; use credentialRef instead")
            if isinstance(value, str) and key_lower in {"url", "baseurl", "base_url", "endpoint"}:
                if has_inline_secret_in_url(value):
                    violations.append(f"Inline credentials detected in URL at '{child_path}'; use credentialRef instead")
            violations.extend(_scan_for_secrets(value, child_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            violations.extend(_scan_for_secrets(item, f"{path}[{idx}]"))
    return violations


def validate_no_secrets(raw: dict[str, Any]) -> None:
    """Raise ValueError if raw configuration contains inline secrets or URL credentials."""
    violations = _scan_for_secrets(raw)
    if violations:
        raise ValueError("; ".join(violations))


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_config_revision(config: TrackEmCamConfig) -> str:
    """Compute a deterministic 16-char SHA-256 hash over non-secret config."""
    payload = config.model_dump(by_alias=True, mode="json")
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return digest[:16]


def export_config_dict(config: TrackEmCamConfig) -> dict[str, Any]:
    """Serialize config to a portable JSON dict guaranteed free of secrets."""
    payload = config.model_dump(by_alias=True, mode="json")
    validate_no_secrets(payload)
    return payload


def export_config_file(config: TrackEmCamConfig, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = export_config_dict(config)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def load_config_dict(raw: dict[str, Any]) -> TrackEmCamConfig:
    """Validate secret hygiene and parse JSON dict into TrackEmCamConfig."""
    validate_no_secrets(raw)
    return TrackEmCamConfig.model_validate(raw)


def load_config_file(path: Path) -> TrackEmCamConfig:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Configuration file root must be a JSON object")
    return load_config_dict(raw)


def diff_configs(
    current: TrackEmCamConfig,
    incoming: TrackEmCamConfig,
    pending_outbox_by_dest: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Preview changes between current and incoming config, warning on risky URL changes."""
    pending = pending_outbox_by_dest or {}
    cur_cams = {c.cameraId: c for c in current.cameras}
    inc_cams = {c.cameraId: c for c in incoming.cameras}
    cur_dests = {d.destinationId: d for d in current.destinations}
    inc_dests = {d.destinationId: d for d in incoming.destinations}

    cam_added = sorted(set(inc_cams) - set(cur_cams))
    cam_removed = sorted(set(cur_cams) - set(inc_cams))
    cam_updated = sorted(
        cid for cid in set(cur_cams) & set(inc_cams)
        if canonical_json(cur_cams[cid].model_dump(mode="json")) != canonical_json(inc_cams[cid].model_dump(mode="json"))
    )

    dest_added = sorted(set(inc_dests) - set(cur_dests))
    dest_removed = sorted(set(cur_dests) - set(inc_dests))
    dest_updated: list[str] = []
    warnings: list[str] = []

    for did in sorted(set(cur_dests) & set(inc_dests)):
        old_d = cur_dests[did]
        new_d = inc_dests[did]
        if canonical_json(old_d.model_dump(mode="json")) != canonical_json(new_d.model_dump(mode="json")):
            dest_updated.append(did)
        if old_d.baseUrl != new_d.baseUrl and pending.get(did, 0) > 0:
            warnings.append(
                f"Destination '{did}' URL is changing while {pending[did]} queued/retrying outbox item(s) exist. "
                "Existing pending items remain bound to the original URL."
            )

    for did in dest_removed:
        if pending.get(did, 0) > 0:
            warnings.append(
                f"Destination '{did}' is omitted from incoming config but has {pending[did]} pending outbox item(s); "
                "it will be preserved in SQLite."
            )

    return {
        "cameras": {"added": cam_added, "updated": cam_updated, "removed": cam_removed},
        "destinations": {"added": dest_added, "updated": dest_updated, "removed": dest_removed},
        "warnings": warnings,
        "incomingRevision": compute_config_revision(incoming),
        "currentRevision": compute_config_revision(current),
    }
