import hashlib
import hmac
from functools import lru_cache

from werkzeug.security import check_password_hash, generate_password_hash


LEGACY_SHA256_LENGTH = 64
HEX_DIGITS = set("0123456789abcdef")


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(stored_hash: str | None, password: str | None) -> bool:
    if not stored_hash or not password:
        return False

    if is_legacy_sha256_hash(stored_hash):
        return hmac.compare_digest(stored_hash, legacy_sha256(password))

    return check_password_hash(stored_hash, password)


def spend_password_check_time(password: str) -> None:
    check_password_hash(get_decoy_hash(), password)


@lru_cache(maxsize=1)
def get_decoy_hash() -> str:
    return generate_password_hash("conta inexistente")


def needs_password_rehash(stored_hash: str) -> bool:
    return is_legacy_sha256_hash(stored_hash)


def is_legacy_sha256_hash(value: str) -> bool:
    return len(value) == LEGACY_SHA256_LENGTH and set(value) <= HEX_DIGITS


def legacy_sha256(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()
