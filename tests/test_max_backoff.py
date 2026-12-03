"""Tests for --max-backoff: the retry backoff sleep cap.

Follows the patterns in tests/test_retry_after_date.py (_FakeSession /
_FakeResponse fakes, monkeypatched asyncio.sleep to capture sleeps) and
tests/test_stdin_input.py (main([...]) calls with tmp_path wordlists).
"""
import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from durbx import enumerator as enumerator_mod
from durbx.cli import build_parser, main
from durbx.enumerator import (
    fetch_with_retry,
    parse_max_backoff,
    parse_retry_after,
    retry_delay,
)


def _http_date(seconds_from_now: float) -> str:
    moment = datetime.now(timezone.utc) + timedelta(seconds=seconds_from_now)
    return format_datetime(moment, usegmt=True)


class _FakeResponse:
    def __init__(self, status: int, reason: str = "OK", headers: dict | None = None) -> None:
        self.status = status
        self.reason = reason
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info) -> bool:
        return False


class _FakeSession:
    def __init__(self, script: list) -> None:
        self._script = list(script)
        self.calls = 0

    def request(self, method: str, url: str, **kwargs):
        index = min(self.calls, len(self._script) - 1)
        self.calls += 1
        return self._script[index]


def test_parse_max_backoff_defaults_to_sixty() -> None:
    assert parse_max_backoff(None) == 60.0
    assert parse_max_backoff(None) == enumerator_mod.MAX_RETRY_AFTER_SECONDS


def test_parse_max_backoff_accepts_values() -> None:
    assert parse_max_backoff("10") == 10.0
    assert parse_max_backoff("5.5") == 5.5
    assert parse_max_backoff(2) == 2.0


def test_parse_max_backoff_rejects_bad_values() -> None:
    with pytest.raises(ValueError, match="--max-backoff must be > 0"):
        parse_max_backoff("0")
    with pytest.raises(ValueError, match="--max-backoff must be > 0"):
        parse_max_backoff("-1")
    with pytest.raises(ValueError, match="--max-backoff must be a number"):
        parse_max_backoff("abc")
    # NaN / inf parse as floats but can never cap a sleep.
    with pytest.raises(ValueError, match="--max-backoff must be > 0"):
        parse_max_backoff("nan")
    with pytest.raises(ValueError, match="--max-backoff must be > 0"):
        parse_max_backoff("inf")


def test_parse_retry_after_honors_custom_cap() -> None:
    assert parse_retry_after("300", max_backoff=10) == 10.0
    assert parse_retry_after("300") == 60.0
    assert parse_retry_after(_http_date(3600), max_backoff=10) == pytest.approx(10, abs=1.0)
    # A date inside the cap passes through unclamped.
    assert parse_retry_after(_http_date(30), max_backoff=60) == pytest.approx(30, abs=1.0)
    assert parse_retry_after(_http_date(30), max_backoff=10) == pytest.approx(10, abs=1.0)


def test_retry_delay_caps_both_branches() -> None:
    # Exponential backoff capped: 2**10 would be 1024s.
    assert retry_delay(10, max_backoff=5) == 5.0
    # Uncapped default behaviour unchanged.
    assert retry_delay(1) == 2.0
    assert retry_delay(0) == 1.0
    # A server-suggested Retry-After is capped too.
    assert retry_delay(0, retry_after=300, max_backoff=10) == 10.0
    assert retry_delay(0, retry_after=3, max_backoff=10) == 3.0


def test_fetch_with_retry_caps_retry_after_sleep(monkeypatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    session = _FakeSession(
        [
            _FakeResponse(429, headers={"Retry-After": "300"}),
            _FakeResponse(200, headers={"Content-Length": "2"}),
        ]
    )
    outcome = asyncio.run(
        fetch_with_retry(session, "http://example.com", max_retries=1, max_backoff=5)
    )
    assert outcome.status == 200
    assert sleeps == [5.0]


def test_fetch_with_retry_caps_exponential_sleep(monkeypatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    session = _FakeSession(
        [
            _FakeResponse(429, headers={}),
            _FakeResponse(429, headers={}),
            _FakeResponse(429, headers={}),
            _FakeResponse(200, headers={"Content-Length": "2"}),
        ]
    )
    asyncio.run(
        fetch_with_retry(session, "http://example.com", max_retries=3, max_backoff=3)
    )
    # 1s, 2s, then 4s capped to 3s.
    assert sleeps == [1.0, 2.0, 3.0]


def test_cli_parses_max_backoff() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["-u", "example.com", "-w", "w.txt", "--max-backoff", "5"]
    )
    assert args.max_backoff == "5"
    args = parser.parse_args(["-u", "example.com", "-w", "w.txt"])
    assert args.max_backoff is None


def test_cli_rejects_bad_max_backoff(tmp_path) -> None:
    wordlist = tmp_path / "w.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    # Invalid values fail fast with exit 2, before any session is built.
    assert (
        main(["-u", "http://example.com", "-w", str(wordlist), "--max-backoff", "0", "-q"])
        == 2
    )
    assert (
        main(["-u", "http://example.com", "-w", str(wordlist), "--max-backoff", "-1", "-q"])
        == 2
    )
    assert (
        main(["-u", "http://example.com", "-w", str(wordlist), "--max-backoff", "nan", "-q"])
        == 2
    )
    assert (
        main(["-u", "http://example.com", "-w", str(wordlist), "--max-backoff", "abc", "-q"])
        == 2
    )
