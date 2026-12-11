import pytest

from filingcheck.domain.accounts import (
    hash_password,
    hash_token,
    new_session_token,
    normalize_email,
    verify_password,
)


def test_password_hash_verifies_and_is_salted() -> None:
    h = hash_password("correct horse")
    assert h.startswith("scrypt$") and "correct horse" not in h
    assert verify_password("correct horse", h)
    assert not verify_password("wrong horse", h)
    assert hash_password("correct horse") != h  # fresh salt each time


def test_verify_rejects_malformed_hashes_instead_of_raising() -> None:
    assert not verify_password("x", "not-a-hash")
    assert not verify_password("x", "scrypt$1$2$3$zz$zz")


def test_session_tokens_are_random_and_stored_only_as_a_hash() -> None:
    a, b = new_session_token(), new_session_token()
    assert a != b and len(a) >= 40
    assert hash_token(a) == hash_token(a) and hash_token(a) != a


@pytest.mark.parametrize(
    ("raw", "want"), [(" Ana@Example.COM ", "ana@example.com"), ("a@b.co", "a@b.co")]
)
def test_email_is_trimmed_and_lowercased(raw: str, want: str) -> None:
    assert normalize_email(raw) == want


@pytest.mark.parametrize("bad", ["", "no-at-sign", "@nolocal.com", "nodomain@", "a b@c.com"])
def test_bad_emails_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_email(bad)
