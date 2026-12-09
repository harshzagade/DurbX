"""Tests for --content-type: filter hits by Content-Type regex."""

import asyncio

import pytest

from durbx import enumerator as enumerator_mod
from durbx.cli import build_parser, main
from durbx.enumerator import (
    FetchOutcome,
    ScanResult,
    enumerate_directories,
    fetch_with_retry,
    parse_content_type_pattern,
    should_show_result,
)


class _FakeContent:
    def __init__(self, body: bytes) -> None:
        self._body = body

    async def read(self, limit: int) -> bytes:
        return self._body[:limit]


class _FakeResponse:
    def __init__(self, status: int, body: bytes = b"", headers: dict | None = None) -> None:
        self.status = status
        self.reason = "OK"
        self.headers = headers or {"Content-Length": str(len(body))}
        self.content = _FakeContent(body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info) -> bool:
        return False


class _FakeSession:
    def __init__(self, response) -> None:
        self._response = response

    def request(self, method: str, url: str, **kwargs):
        return self._response


def _fetch(body: bytes, headers: dict | None = None, status: int = 200):
    return asyncio.run(
        fetch_with_retry(
            _FakeSession(_FakeResponse(status, body, headers)),
            "https://example.com/admin",
            max_retries=0,
            inspect_body=True,
        )
    )


def test_parse_content_type_pattern() -> None:
    assert parse_content_type_pattern(None) is None
    assert parse_content_type_pattern("") is None
    pattern = parse_content_type_pattern("application/json")
    assert pattern is not None
    # Media types are case-insensitive, and the full header value
    # (with parameters) is searched, not just the bare type.
    assert pattern.search("application/json; charset=utf-8") is not None
    assert pattern.search("Application/JSON") is not None
    assert pattern.search("text/html") is None


def test_parse_content_type_pattern_rejects_junk() -> None:
    with pytest.raises(ValueError):
        parse_content_type_pattern("[a-")


def test_should_show_result_content_type() -> None:
    pattern = parse_content_type_pattern("application/json")
    assert pattern is not None
    json_hit = ScanResult(
        path="/api", status_code=200, url="https://example.com/api",
        reason="OK", size=100, content_type="application/json; charset=utf-8",
    )
    html_hit = ScanResult(
        path="/page", status_code=200, url="https://example.com/page",
        reason="OK", size=100, content_type="text/html",
    )
    no_header_hit = ScanResult(
        path="/raw", status_code=200, url="https://example.com/raw",
        reason="OK", size=100, content_type=None,
    )
    assert should_show_result(json_hit, content_type_pattern=pattern) is True
    assert should_show_result(html_hit, content_type_pattern=pattern) is False
    # A hit with no Content-Type header never matches the filter.
    assert should_show_result(no_header_hit, content_type_pattern=pattern) is False
    # No pattern given: default behaviour is unchanged.
    assert should_show_result(html_hit) is True
    # The filter AND-combines with the status rules: a matching 403
    # shows under --all but stays hidden under --status 200.
    json_403 = ScanResult(
        path="/api", status_code=403, url="https://example.com/api",
        reason="Forbidden", size=100, content_type="application/json",
    )
    assert (
        should_show_result(json_403, all_codes=True, content_type_pattern=pattern)
        is True
    )
    assert (
        should_show_result(
            json_403, status_filter=[200], content_type_pattern=pattern
        )
        is False
    )


def test_fetch_with_retry_captures_content_type() -> None:
    outcome = _fetch(
        b'{"ok": true}',
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": "12",
        },
    )
    assert outcome.content_type == "application/json; charset=utf-8"
    # No Content-Type header: None, never an empty string.
    outcome_plain = _fetch(b"<html></html>")
    assert outcome_plain.content_type is None


def test_enumerate_directories_content_type_filter(monkeypatch) -> None:
    async def fake_fetch(session, url, **kwargs):
        if "/api" in url:
            return FetchOutcome(
                status=200, reason="OK", content_length=10, attempts=1,
                content_type="application/json",
            )
        return FetchOutcome(
            status=200, reason="OK", content_length=10, attempts=1,
            content_type="text/html",
        )

    monkeypatch.setattr(enumerator_mod, "fetch_with_retry", fake_fetch)
    seen: list[ScanResult] = []
    summary = asyncio.run(
        enumerate_directories(
            "https://example.com",
            ["api", "index"],
            threads=1,
            detect_wildcards=False,
            on_result=seen.append,
            content_type_pattern=parse_content_type_pattern("application/json"),
        )
    )
    assert summary.hits == 1
    assert len(seen) == 1
    assert seen[0].path == "/api"
    assert seen[0].content_type == "application/json"


def test_content_type_cli_flag() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["-u", "example.com", "-w", "words.txt", "--content-type", "application/json"]
    )
    assert args.content_type == "application/json"
    args = parser.parse_args(["-u", "example.com", "-w", "words.txt"])
    assert args.content_type is None


def test_content_type_bad_pattern_exits_2(tmp_path) -> None:
    # The parse-time ValueError must surface as the CLI's fail-fast
    # exit 2, not a traceback mid-scan.
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("api\n", encoding="utf-8")
    rc = main(
        ["-u", "example.com", "-w", str(wordlist),
         "--content-type", "[a-", "-q"]
    )
    assert rc == 2
