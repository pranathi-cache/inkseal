import hashlib
import json

import pytest

import config as cfg
from core import crypto_utils as cu
from core.validation import AuthenticationError, InvalidParameterError, MalformedPayloadError
from helpers import META, PASSWORD


def test_roundtrip_correct_password():
    payload = cu.encrypt_metadata(META, PASSWORD)
    data = cu.decrypt_payload(payload, PASSWORD)
    assert data["owner_name"] == META["owner_name"] and data["email"] == META["email"]
    assert "created_at" in data


def test_payload_layout_lengths():
    payload = cu.encrypt_metadata(META, PASSWORD)
    plaintext = cu.decrypt_bytes(payload, PASSWORD)
    assert len(payload) == 16 + 12 + len(plaintext) + 16
    salt, nonce, ct_tag = cu.parse_payload(payload)
    assert (len(salt), len(nonce), len(ct_tag)) == (16, 12, len(plaintext) + 16)
    assert json.loads(plaintext)["owner_name"] == "Alice Example"


def test_wrong_password_fails():
    payload = cu.encrypt_metadata(META, PASSWORD)
    with pytest.raises(AuthenticationError):
        cu.decrypt_payload(payload, "not the password")


def test_tampered_ciphertext_fails():
    p = bytearray(cu.encrypt_metadata(META, PASSWORD))
    p[30] ^= 0x01                      # inside ciphertext
    with pytest.raises(AuthenticationError):
        cu.decrypt_payload(bytes(p), PASSWORD)


def test_modified_tag_fails():
    p = bytearray(cu.encrypt_metadata(META, PASSWORD))
    p[-1] ^= 0x80
    with pytest.raises(AuthenticationError):
        cu.decrypt_payload(bytes(p), PASSWORD)


def test_modified_nonce_and_salt_fail():
    for pos in (3, 20):
        p = bytearray(cu.encrypt_metadata(META, PASSWORD))
        p[pos] ^= 0xFF
        with pytest.raises(AuthenticationError):
            cu.decrypt_payload(bytes(p), PASSWORD)


def test_fresh_nonce_and_salt_each_encryption():
    a, b = cu.encrypt_metadata(META, PASSWORD), cu.encrypt_metadata(META, PASSWORD)
    assert a[16:28] != b[16:28]       # nonces
    assert a[:16] != b[:16]           # salts
    assert a != b


def test_different_salts_give_different_keys_and_matches_reference_pbkdf2():
    s1, s2 = b"\x01" * 16, b"\x02" * 16
    k1, k2 = cu.derive_key(PASSWORD, s1), cu.derive_key(PASSWORD, s2)
    assert k1 != k2 and len(k1) == 32
    assert k1 == hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), s1, 600_000, 32)   # independent implementation
    assert cu.derive_key(PASSWORD, s1) == k1                                          # deterministic


@pytest.mark.parametrize("bad", [b"", b"\x00" * 10, b"\x00" * 45])
def test_malformed_payloads_fail_safely(bad):
    with pytest.raises((MalformedPayloadError, AuthenticationError)):
        cu.decrypt_payload(bad, PASSWORD)


def test_random_bytes_of_valid_length_fail_authentication():
    import os
    with pytest.raises(AuthenticationError):
        cu.decrypt_payload(os.urandom(120), PASSWORD)


def test_oversized_and_non_bytes_payload_rejected():
    with pytest.raises(MalformedPayloadError):
        cu.parse_payload(b"\x00" * (cfg.MAX_PAYLOAD_BYTES + 1))
    with pytest.raises(MalformedPayloadError):
        cu.parse_payload("text")


def test_password_policy_and_metadata_validation():
    with pytest.raises(InvalidParameterError):
        cu.encrypt_metadata(META, "short")
    with pytest.raises(InvalidParameterError):
        cu.encrypt_metadata({"email": "x@y.z"}, PASSWORD)             # owner_name missing
    with pytest.raises(InvalidParameterError):
        cu.encrypt_metadata({"owner_name": "A", "evil": "x"}, PASSWORD)
    with pytest.raises(InvalidParameterError):
        cu.encrypt_metadata({"owner_name": "x" * 500}, PASSWORD)


def test_unicode_password_normalisation_and_no_secret_in_errors():
    p = cu.encrypt_metadata({"owner_name": "Zoë"}, "pässwörd-ünï")
    assert cu.decrypt_payload(p, "pässwörd-ünï")["owner_name"] == "Zoë"
    try:
        cu.decrypt_payload(p, "wrong-password-xyz")
    except AuthenticationError as e:
        assert "wrong-password-xyz" not in str(e)
