"""Exception hierarchy and input validators.

Every expected failure raises a subclass of :class:`InkSealError` carrying a stable
machine-readable ``code`` and an HTTP status.  Messages never contain passwords,
keys or plaintext metadata.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone

import numpy as np

import config as cfg


class InkSealError(Exception):
    code = "error"
    http_status = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class InvalidParameterError(InkSealError):
    code = "invalid_parameter"
    http_status = 422


class InvalidImageError(InkSealError):
    code = "invalid_image"
    http_status = 422


class UnsupportedFormatError(InkSealError):
    code = "unsupported_format"
    http_status = 415


class UploadTooLargeError(InkSealError):
    code = "upload_too_large"
    http_status = 413


class InsufficientCapacityError(InkSealError):
    code = "insufficient_capacity"
    http_status = 422


class AuthenticationError(InkSealError):
    code = "authentication_failed"
    http_status = 200


class MalformedPayloadError(InkSealError):
    code = "malformed_payload"
    http_status = 422


class EmbeddingVerificationError(InkSealError):
    code = "embedding_roundtrip_failed"
    http_status = 422


# --------------------------------------------------------------------------- #
def validate_mode(mode: str) -> str:
    if not isinstance(mode, str) or mode.lower() not in cfg.TRANSFORM_MODES:
        raise InvalidParameterError(
            f"Unknown transform mode {mode!r}. Supported: {', '.join(cfg.TRANSFORM_MODES)}."
        )
    return mode.lower()


def validate_alpha(alpha) -> float:
    try:
        a = float(alpha)
    except (TypeError, ValueError):
        raise InvalidParameterError("Embedding strength (alpha) must be a number.")
    if not np.isfinite(a) or not (cfg.ALPHA_MIN <= a <= cfg.ALPHA_MAX):
        raise InvalidParameterError(
            f"Embedding strength (alpha) must be between {cfg.ALPHA_MIN} and {cfg.ALPHA_MAX}."
        )
    return a


def validate_coordinates(coords) -> list[tuple[int, int]]:
    """Coordinates must be unique, inside the 8x8 block and never (0, 0)."""
    out = []
    for c in coords:
        try:
            r, k = int(c[0]), int(c[1])
        except (TypeError, ValueError, IndexError):
            raise InvalidParameterError("Coefficient coordinates must be (row, col) integer pairs.")
        if not (0 <= r < cfg.BLOCK_SIZE and 0 <= k < cfg.BLOCK_SIZE):
            raise InvalidParameterError(f"Coefficient coordinate {(r, k)} is outside the 8x8 block.")
        if (r, k) == (0, 0):
            raise InvalidParameterError("Coefficient (0, 0) (DC) must not be used for embedding.")
        out.append((r, k))
    if not out or len(set(out)) != len(out):
        raise InvalidParameterError("Coefficient coordinates must be non-empty and unique.")
    return out


def validate_password(password, *, for_embedding: bool) -> str:
    if not isinstance(password, str) or password == "":
        raise InvalidParameterError("A password is required.")
    if len(password) > cfg.PASSWORD_MAX_LENGTH:
        raise InvalidParameterError(f"Password must be at most {cfg.PASSWORD_MAX_LENGTH} characters.")
    if for_embedding and len(password) < cfg.PASSWORD_MIN_LENGTH:
        raise InvalidParameterError(
            f"Password must be at least {cfg.PASSWORD_MIN_LENGTH} characters when embedding."
        )
    return password


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_text(value, field: str, max_len: int, required: bool = False) -> str | None:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        if required:
            raise InvalidParameterError(f"Metadata field '{field}' is required.")
        return None
    if not isinstance(value, str):
        raise InvalidParameterError(f"Metadata field '{field}' must be text.")
    value = unicodedata.normalize("NFC", _CONTROL.sub("", value)).strip()
    if len(value) > max_len:
        raise InvalidParameterError(f"Metadata field '{field}' must be at most {max_len} characters.")
    return value or None


def validate_metadata(metadata: dict) -> dict:
    """Validate, sanitise and complete ownership metadata.

    Allowed keys: ``owner_name`` (required), the optional fields in
    ``config.METADATA_OPTIONAL_FIELDS`` and ``created_at`` (auto-filled, UTC ISO-8601).
    """
    if not isinstance(metadata, dict):
        raise InvalidParameterError("Metadata must be a mapping.")
    allowed = {"owner_name", "created_at", *cfg.METADATA_OPTIONAL_FIELDS}
    unknown = set(metadata) - allowed
    if unknown:
        raise InvalidParameterError(f"Unknown metadata field(s): {', '.join(sorted(unknown))}.")
    clean: dict[str, str] = {
        "owner_name": _clean_text(metadata.get("owner_name"), "owner_name", cfg.OWNER_NAME_MAX_LENGTH, True)
    }
    for f in cfg.METADATA_OPTIONAL_FIELDS:
        v = _clean_text(metadata.get(f), f, cfg.METADATA_FIELD_MAX_LENGTH)
        if v:
            clean[f] = v
    created = metadata.get("created_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clean["created_at"] = _clean_text(created, "created_at", 40, True)
    if len(serialize_metadata(clean)) > cfg.MAX_METADATA_BYTES:
        raise InvalidParameterError(f"Serialized metadata exceeds {cfg.MAX_METADATA_BYTES} bytes.")
    return clean


def serialize_metadata(metadata: dict) -> bytes:
    """Canonical UTF-8 JSON (sorted keys, compact separators)."""
    return json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def validate_image_array(image) -> np.ndarray:
    """Validate the internal image representation: uint8, HxW / HxWx3 (BGR) / HxWx4 (BGRA)."""
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8:
        raise InvalidImageError("Image must be an 8-bit array.")
    if image.ndim == 2:
        pass
    elif image.ndim == 3 and image.shape[2] in (3, 4):
        pass
    else:
        raise InvalidImageError("Image must be grayscale, BGR or BGRA.")
    h, w = image.shape[:2]
    if h < cfg.BLOCK_SIZE or w < cfg.BLOCK_SIZE:
        raise InvalidImageError(
            f"Image is {w}x{h}px; at least {cfg.BLOCK_SIZE}x{cfg.BLOCK_SIZE}px is required (one full block)."
        )
    if h * w > cfg.MAX_IMAGE_PIXELS:
        raise InvalidImageError(f"Image exceeds the {cfg.MAX_IMAGE_PIXELS // 1_000_000} megapixel limit.")
    return image
