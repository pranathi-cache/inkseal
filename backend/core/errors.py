"""Exception hierarchy.  Each class maps to a distinct failure category."""


class InkSealError(Exception):
    code = "error"


class ValidationError(InkSealError):
    code = "validation_error"


class InvalidImageError(InkSealError):
    code = "invalid_image"


class UnsupportedImageError(InkSealError):
    code = "unsupported_image"


class InsufficientCapacityError(InkSealError):
    code = "insufficient_capacity"


class EmbeddingFidelityError(InkSealError):
    """Embedding finished but the 8-bit result could not be read back bit-exactly."""
    code = "embedding_fidelity_error"


class MalformedPayloadError(InkSealError):
    code = "malformed_payload"


class AuthenticationError(InkSealError):
    """AES-GCM tag verification failed (wrong password OR modified payload)."""
    code = "authentication_failed"
