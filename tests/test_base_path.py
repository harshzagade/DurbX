import asyncio

import aiohttp
import pytest

from durbx.cli import main
from durbx.enumerator import (
    apply_base_path,
    detect_wildcard,
    parse_base_path,
)


def _reset_stub_sessions() -> None:
    aiohttp.ClientSession.instances.clear()


def test_parse_base_path_none_is_empty() -> None:
    assert parse_base_path(None) == ""


def test_parse_base_path_keeps_bare_prefix() -> None:
    assert parse_base_path("api/v1") == "api/v1"


def test_parse_base_path_strips_slashes() -> None:
    assert parse_base_path("/api/v1/") == "api/v1"
    assert parse_base_path("/api") == "api"
    assert parse_base_path("api/") == "api"


def test_parse_base_path_strips_surrounding_whitespace() -> None:
    assert parse_base_path("  api/v1  ") == "api/v1"


def test_parse_base_path_empty_fails_fast() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        parse_base_path("")
    with pytest.raises(ValueError, match="must not be empty"):
        parse_base_path("   ")
    with pytest.raises(ValueError, match="must not be empty"):
        parse_base_path("/")


def test_parse_base_path_whitespace_inside_fails_fast() -> None:
    with pytest.raises(ValueError, match="whitespace"):
        parse_base_path("api v1")


def test_parse_base_path_query_or_fragment_fails_fast() -> None:
    with pytest.raises(ValueError, match="must not contain"):
        parse_base_path("api/v1?x=1")
    with pytest.raises(ValueError, match="must not contain"):
        parse_base_path("api/v1#frag")


def test_apply_base_path_prefixes_entries() -> None:
    assert apply_base_path(["admin", "api/users", "login.php"], "api/v1") == [
        "api/v1/admin",
        "api/v1/api/users",
        "api/v1/login.php",
    ]


def test_apply_base_path_empty_is_identity() -> None:
    entries = ["admin", "login"]
    assert apply_base_path(entries, "") == entries


def test_cli_base_path_prefixes_every_entry(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\nlogin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--base-path",
            "api/v1",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    requested = {url for _, url, _ in session.requests}
    assert requested == {
        "https://example.com/api/v1/admin",
        "https://example.com/api/v1/login",
    }


def test_cli_base_path_slashes_normalized(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--base-path",
            "/api/v1/",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    requested = {url for _, url, _ in session.requests}
    assert requested == {"https://example.com/api/v1/admin"}


def test_cli_base_path_prefixes_extension_variants(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "-x",
            "php,html",
            "--base-path",
            "api/v1",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    requested = {url for _, url, _ in session.requests}
    assert requested == {
        "https://example.com/api/v1/admin",
        "https://example.com/api/v1/admin.php",
        "https://example.com/api/v1/admin.html",
    }


def test_cli_base_path_after_include_path_match(tmp_path) -> None:
    # Include/exclude match the entry as written — ^api/ keeps api/users
    # even though the request goes to /v1/api/users.
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\napi/users\nlogin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--include-path",
            r"^api/",
            "--base-path",
            "v1",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    requested = {url for _, url, _ in session.requests}
    assert requested == {"https://example.com/v1/api/users"}


def test_cli_base_path_empty_exit_2(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--base-path",
            "",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 2


class _FakeResponse:
    """Minimal async-context-manager stand-in for an aiohttp response."""

    def __init__(self, status: int, reason: str = "OK", headers: dict | None = None) -> None:
        self.status = status
        self.reason = reason
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeSession:
    """Replays a script of responses; mimics aiohttp's `session.request(...)` API."""

    def __init__(self, script: list) -> None:
        self._script = list(script)
        self.calls = 0
        self.urls: list[str] = []

    def get(self, url: str, **kwargs):
        return self.request("GET", url, **kwargs)

    def request(self, method: str, url: str, **kwargs):
        index = min(self.calls, len(self._script) - 1)
        self.calls += 1
        self.urls.append(url)
        return self._script[index]


def test_detect_wildcard_probes_under_base_path() -> None:
    session = _FakeSession([_FakeResponse(404)])
    asyncio.run(
        detect_wildcard(session, "https://example.com", max_retries=0, base_path="api/v1")
    )
    assert len(session.urls) == 1
    assert session.urls[0].startswith("https://example.com/api/v1/durbx-wildcard-")


def test_detect_wildcard_no_base_path_probes_at_root() -> None:
    session = _FakeSession([_FakeResponse(404)])
    asyncio.run(detect_wildcard(session, "https://example.com", max_retries=0))
    assert len(session.urls) == 1
    assert session.urls[0].startswith("https://example.com/durbx-wildcard-")
