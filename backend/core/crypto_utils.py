"""AES-256-GCM authenticated encryption with PBKDF2-HMAC-SHA256 key derivation.

Binary payload layout (all fields fixed-width except the ciphertext)::

    offset 0   : SALT        16 bytes   random (os.urandom via the cryptography library / secrets)
    offset 16  : NONCE       12 bytes   random, fresh per encryption
    offset 28  : CIPHERTEXT  L bytes    AES-256-GCM(JSON metadata), same length as plaintext
    offset 28+L: TAG         16 bytes   GCM authentication tag

``AESGCM.encrypt`` already returns ``ciphertext || tag``, so the layout is
``salt || nonce || AESGCM.encrypt(...)``.  A constant associated-data string
(``config.AAD``) is authenticated but not stored; it binds the ciphertext to this
format version.

GCM cannot distinguish a wrong password from a modified payload: both fail tag
verification.  Both are therefore reported as :class:`AuthenticationError`.

Secrets are never logged, included in exception messages or returned.
"""
from __future__ import annotations

import json
import secrets
import unicodedata

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

import config as cfg
from .validation import (AuthenticationError, MalformedPayloadError, serialize_metadata,
                         validate_metadata, validate_password)

MIN_PAYLOAD_BYTES = cfg.SALT_BYTES + cfg.NONCE_BYTES + cfg.TAG_BYTES + 2  # 2 = "{}"


def derive_key(password: str, salt: bytes, iterations: int = cfg.PBKDF2_ITERATIONS) -> bytes:
    """PBKDF2-HMAC-SHA256 -> 32-byte key.  Password is NFKC-normalised then UTF-8 encoded."""
    if len(salt) != cfg.SALT_BYTES:
        raise MalformedPayloadError("Salt must be 16 bytes.")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=cfg.KEY_BYTES, salt=salt, iterations=iterations)
    return kdf.derive(unicodedata.normalize("NFKC", password).encode("utf-8"))


def encrypt_metadata(metadata: dict, password: str) -> bytes:
    """Validate + serialise metadata, then return the framed binary payload."""
    validate_password(password, for_embedding=True)
    plaintext = serialize_metadata(validate_metadata(metadata))
    return encrypt_bytes(plaintext, password)


def encrypt_bytes(plaintext: bytes, password: str) -> bytes:
    salt = secrets.token_bytes(cfg.SALT_BYTES)
    nonce = secrets.token_bytes(cfg.NONCE_BYTES)
    key = derive_key(password, salt)
    ct_and_tag = AESGCM(key).encrypt(nonce, plaintext, cfg.AAD)
    return salt + nonce + ct_and_tag


def parse_payload(payload: bytes) -> tuple[bytes, bytes, bytes]:
    """Split into (salt, nonce, ciphertext||tag) after strict length checks."""
    if not isinstance(payload, (bytes, bytearray)):
        raise MalformedPayloadError("Payload must be bytes.")
    if len(payload) < MIN_PAYLOAD_BYTES:
        raise MalformedPayloadError("Payload is too short to be a valid encrypted watermark.")
    if len(payload) > cfg.MAX_PAYLOAD_BYTES:
        raise MalformedPayloadError("Payload exceeds the configured size limit.")
    s, n = cfg.SALT_BYTES, cfg.SALT_BYTES + cfg.NONCE_BYTES
    return bytes(payload[:s]), bytes(payload[s:n]), bytes(payload[n:])


def decrypt_bytes(payload: bytes, password: str) -> bytes:
    salt, nonce, ct_and_tag = parse_payload(payload)
    key = derive_key(password, salt)
    try:
        return AESGCM(key).decrypt(nonce, ct_and_tag, cfg.AAD)
    except InvalidTag:
        raise AuthenticationError(
            "Authentication failed: wrong password or the encrypted payload was altered."
        ) from None


def decrypt_payload(payload: bytes, password: str) -> dict:
    """Authenticate + decrypt, then parse the JSON metadata."""
    validate_password(password, for_embedding=False)
    plaintext = decrypt_bytes(payload, password)
    try:
        data = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise MalformedPayloadError("Decrypted data is not valid metadata JSON.") from None
    if not isinstance(data, dict) or "owner_name" not in data:
        raise MalformedPayloadError("Decrypted data is not valid ownership metadata.")
    return data


def encryption_info(payload_len: int | None = None) -> dict:
    """Public, non-secret description of the cipher configuration."""
    info = {
        "cipher": "AES-256-GCM", "kdf": "PBKDF2-HMAC-SHA256", "kdf_iterations": cfg.PBKDF2_ITERATIONS,
        "key_bits": cfg.KEY_BYTES * 8, "salt_bytes": cfg.SALT_BYTES, "nonce_bytes": cfg.NONCE_BYTES,
        "tag_bytes": cfg.TAG_BYTES, "layout": "salt(16) | nonce(12) | ciphertext | tag(16)",
    }
    if payload_len is not None:
        info["payload_bytes"] = payload_len
    return info
