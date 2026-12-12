"""User accounts: password hashing, session tokens, email checks. Pure logic, no I/O.

Passwords: scrypt (stdlib) with OWASP's N=2^14, r=8, p=5 (16 MiB per hash, under hashlib's
default 32 MiB maxmem). Parameters live in the stored string, so they can be raised later
without breaking old hashes. Session tokens are random; only their sha256 is stored, so a
leaked sessions table cannot be replayed.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

_N, _R, _P, _SALT, _LEN = 2**14, 8, 5, 16, 64
# deliberately loose: one @, no spaces, a dot in the domain; real proof needs an email link
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class User(BaseModel, frozen=True):
    id: int
    email: str


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(_SALT)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_LEN)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        name, n, r, p, salt, key = stored.split("$")
        want = bytes.fromhex(key)
        got = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
            dklen=len(want),
        )  # fmt: skip
    except ValueError:  # wrong field count, bad hex, bad scrypt params
        return False
    return name == "scrypt" and hmac.compare_digest(got, want)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if len(email) > 254 or not _EMAIL.fullmatch(email):
        raise ValueError("invalid email address")
    return email


class HistoryItem(BaseModel, frozen=True):
    """One past check or question, as listed on the History page."""

    id: int
    kind: Literal["check", "ask"]
    title: str  # start of the draft, or the question
    summary: str  # e.g. "3 claims: 2 supported, 1 refuted"
    cost_usd: float
    created_at: datetime


class HistoryEntry(HistoryItem, frozen=True):
    request: dict[str, Any]
    result: dict[str, Any]


class Usage(BaseModel, frozen=True):
    since: date
    checks: int
    questions: int
    cost_usd: float
