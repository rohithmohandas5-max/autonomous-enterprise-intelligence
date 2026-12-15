"""Password hashing (Argon2id) and password policy.

Policy follows NIST SP 800-63B: a minimum length, a generous maximum, no composition rules, and a
check against commonly used passwords and the account's own e-mail address.
"""

from __future__ import annotations

import os
import threading

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# argon2-cffi defaults are RFC 9106's low-memory profile (Argon2id, t=3, m=64 MiB, p=4).
_hasher = PasswordHasher()
MAX_PASSWORD_LENGTH = 128

# Hash of an unguessable throw-away password: verifying against it costs the same time as a real
# verification, so an unknown e-mail address cannot be told apart from a wrong password by timing.
_DUMMY_HASH = _hasher.hash("aeip-dummy-password-never-valid-7c1f")

_COMMON = {
    "password", "password1", "password123", "123456789012", "qwertyuiop", "letmein", "welcome", "admin",
    "administrator", "changeme", "change_me", "iloveyou", "monkey", "dragon", "football", "baseball",
    "sunshine", "princess", "trustno1", "passw0rd", "p@ssw0rd", "qwerty123", "1q2w3e4r5t", "abc123456789",
    "aeip", "aeipadmin", "aeip_admin", "enterprise",
}


class PasswordPolicyError(ValueError):
    """The proposed password does not meet the policy. The message is safe to show to the user."""


def check_policy(password: str, min_length: int, email: str | None = None) -> None:
    if not isinstance(password, str) or len(password) < min_length:
        raise PasswordPolicyError(f"The password must have at least {min_length} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"The password must have at most {MAX_PASSWORD_LENGTH} characters.")
    lowered = password.lower()
    if lowered in _COMMON or len(set(password)) < 4:
        raise PasswordPolicyError("The password is too common or too repetitive. Choose a longer passphrase.")
    if email:
        local = email.lower().split("@")[0]
        if lowered == email.lower() or (len(local) >= 4 and local in lowered):
            raise PasswordPolicyError("The password must not contain your e-mail name.")


# Each Argon2 operation holds ``memory_cost`` (64 MiB) for its duration. Bounding concurrency keeps a burst of
# sign-ins inside small hosts (Render Free: 512 MB). Extra callers wait; they are never refused here.
MAX_CONCURRENT_HASHES = max(1, int(os.environ.get("PASSWORD_HASH_CONCURRENCY", "2")))
_hash_slots = threading.BoundedSemaphore(MAX_CONCURRENT_HASHES)


def hash_password(password: str) -> str:
    with _hash_slots:
        return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Constant-work verification. A missing hash still costs one Argon2 verification."""
    try:
        with _hash_slots:
            return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True
