"""Configuration schema, secret hygiene, and JSON import/export."""

from .io import (
    compute_config_revision,
    diff_configs,
    export_config_dict,
    export_config_file,
    load_config_dict,
    load_config_file,
    validate_no_secrets,
)
from .schema import (
    CameraConfig,
    DestinationConfig,
    DetectorConfig,
    ObservationEventV1,
    RetryPolicyConfig,
    TrackEmCamConfig,
    ZoneConfig,
    utc_now_iso,
)
from .secret_store import SecretStore, dpapi_supported, is_dpapi_ref, make_camera_dpapi_ref
from .secrets import redact_text, redact_url, resolve_credential

__all__ = [
    "CameraConfig",
    "DestinationConfig",
    "DetectorConfig",
    "ObservationEventV1",
    "RetryPolicyConfig",
    "SecretStore",
    "TrackEmCamConfig",
    "ZoneConfig",
    "compute_config_revision",
    "diff_configs",
    "dpapi_supported",
    "export_config_dict",
    "export_config_file",
    "is_dpapi_ref",
    "load_config_dict",
    "load_config_file",
    "make_camera_dpapi_ref",
    "redact_text",
    "redact_url",
    "resolve_credential",
    "utc_now_iso",
    "validate_no_secrets",
]
