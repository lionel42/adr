"""Hashing and checking passwords (PBKDF2-SHA256).

Stored as `pbkdf2_sha256$<iterations>$<salt>$<hash>` (salt and hash in base64).
Hashes from before the iteration count was stored (`pbkdf2_sha256$<salt>$<hash>`)
used 210,000 iterations and are still accepted. Hashes with fewer iterations than
ITERATIONS are replaced at the next successful sign-in (see `needs_rehash`), so
raising ITERATIONS upgrades every user over time.
"""

import base64
import binascii
import secrets
from dataclasses import dataclass
from hashlib import pbkdf2_hmac
from hmac import compare_digest

PREFIX = "pbkdf2_sha256"
# OWASP recommendation for PBKDF2-HMAC-SHA256 (2023)
ITERATIONS = 600_000
# Iterations of the hashes stored without their count
_LEGACY_ITERATIONS = 210_000
# A stored count above this is refused, so a corrupted hash can't stall a sign-in
_MAX_ITERATIONS = 10_000_000


@dataclass(frozen=True)
class PasswordHash:
    """A stored password hash, parsed."""

    iterations: int
    salt: bytes
    digest: bytes
    # Stored without the iteration count (older versions)
    legacy: bool = False

    @classmethod
    def create(cls, password: str) -> "PasswordHash":
        salt = secrets.token_bytes(16)
        return cls(ITERATIONS, salt, _digest(password, salt, ITERATIONS))

    @classmethod
    def parse(cls, stored: str) -> "PasswordHash | None":
        """The parsed hash, or None if `stored` isn't a hash in a known format.

        Only hashed passwords are accepted; a value in any other format (e.g. a
        plain-text password written directly into the database) never matches.
        """
        parts = stored.split("$")
        if parts[0] != PREFIX:
            return None
        legacy = len(parts) == 3
        if legacy:
            iterations_text, salt_text, digest_text = (
                str(_LEGACY_ITERATIONS),
                *parts[1:],
            )
        elif len(parts) == 4:
            iterations_text, salt_text, digest_text = parts[1:]
        else:
            return None
        if not iterations_text.isdigit():
            return None
        iterations = int(iterations_text)
        if not 0 < iterations <= _MAX_ITERATIONS:
            return None
        try:
            salt = base64.b64decode(salt_text, validate=True)
            digest = base64.b64decode(digest_text, validate=True)
        except binascii.Error:
            return None
        return cls(iterations, salt, digest, legacy)

    def __str__(self) -> str:
        """The value to store (always in the current format)."""
        return "$".join(
            [
                PREFIX,
                str(self.iterations),
                base64.b64encode(self.salt).decode("ascii"),
                base64.b64encode(self.digest).decode("ascii"),
            ]
        )

    def verify(self, password: str) -> bool:
        actual = _digest(password, self.salt, self.iterations)
        return compare_digest(actual, self.digest)

    @property
    def needs_rehash(self) -> bool:
        """Fewer iterations than ITERATIONS, or stored without the count."""
        return self.legacy or self.iterations < ITERATIONS


def _digest(password: str, salt: bytes, iterations: int) -> bytes:
    return pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def hash_password(password: str) -> str:
    """The value to store for a new password."""
    return str(PasswordHash.create(password))


def verify_password(password: str, stored: str) -> bool:
    parsed = PasswordHash.parse(stored)
    return parsed is not None and parsed.verify(password)


# Checked against when the user doesn't exist (or their stored hash can't be read),
# so that the answer takes as long as for a wrong password: the response time
# doesn't tell which user names exist.
UNKNOWN_USER_HASH = PasswordHash.create(secrets.token_urlsafe(16))
