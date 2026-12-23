"""INKSEAL central configuration.

All tunables live here. Values that are safe to change at deployment time can be
overridden with environment variables (see ``_env_*`` helpers).  Cryptographic
parameters are deliberately *not* overridable from the environment: the payload
format does not store the KDF iteration count, so changing it would silently make
previously watermarked images unverifiable.
"""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "INKSEAL"
APP_TAGLINE = "Cryptographically Securing Digital Ownership Through Frequency-Domain Watermarking"
VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
SAMPLES_DIR = BASE_DIR / "samples"
OUTPUTS_DIR = BASE_DIR / "outputs"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _parse_coords(text: str) -> list[tuple[int, int]]:
    """Parse 'r,c;r,c;...' into a coordinate list."""
    coords = []
    for item in text.split(";"):
        item = item.strip()
        if not item:
            continue
        r, c = item.split(",")
        coords.append((int(r), int(c)))
    return coords


# --------------------------------------------------------------------------- #
# Transform / block configuration
# --------------------------------------------------------------------------- #
BLOCK_SIZE = 8

#: (row, column) coefficient positions that each carry one QIM bit.  Configurable.
#: Position (0, 0) (the DC coefficient in DCT blocks) is never allowed.
MID_FREQUENCY_COORDINATES: list[tuple[int, int]] = [(2, 3), (3, 2), (4, 1), (1, 4)]
if os.environ.get("INKSEAL_MID_COORDS"):
    MID_FREQUENCY_COORDINATES = _parse_coords(os.environ["INKSEAL_MID_COORDS"])

MODE_CHECKERBOARD = "checkerboard"
MODE_HYBRID = "hybrid"
MODE_DCT = "dct"
TRANSFORM_MODES = (MODE_CHECKERBOARD, MODE_HYBRID, MODE_DCT)
DEFAULT_MODE = MODE_CHECKERBOARD

# --------------------------------------------------------------------------- #
# QIM
# --------------------------------------------------------------------------- #
DEFAULT_ALPHA = 15.0   # embedding strength (QIM step, Δ)
ALPHA_MIN = 2.0
ALPHA_MAX = 64.0

# --------------------------------------------------------------------------- #
# Cryptography (fixed by the payload format; do not make env-configurable)
# --------------------------------------------------------------------------- #
PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
KEY_BYTES = 32
AAD = b"INKSEAL-v1"           # authenticated-but-not-transmitted format tag
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 256

# --------------------------------------------------------------------------- #
# Payload framing
# --------------------------------------------------------------------------- #
HEADER_BITS = 32               # big-endian unsigned payload length in *bytes*
MAX_PAYLOAD_BYTES = 16 * 1024  # safety limit checked before any allocation
MAX_METADATA_BYTES = 4096      # serialized JSON limit
METADATA_FIELD_MAX_LENGTH = 256
OWNER_NAME_MAX_LENGTH = 128
METADATA_OPTIONAL_FIELDS = ("email", "organization", "title", "description", "copyright")

# --------------------------------------------------------------------------- #
# Upload / API limits
# --------------------------------------------------------------------------- #
MAX_UPLOAD_BYTES = _env_int("INKSEAL_MAX_UPLOAD_MB", 10) * 1024 * 1024
MAX_IMAGE_PIXELS = _env_int("INKSEAL_MAX_MEGAPIXELS", 16) * 1_000_000
ALLOWED_IMAGE_FORMATS = ("PNG", "JPEG")
PREVIEW_MAX_SIDE = 1024
HOST = os.environ.get("INKSEAL_HOST", "127.0.0.1")
PORT = _env_int("INKSEAL_PORT", 8000)
