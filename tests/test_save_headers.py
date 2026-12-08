import asyncio
import sys

import pytest

from durbx import cli as cli_mod
from durbx import enumerator as enumerator_mod
from durbx.cli import build_parser
from durbx.enumerator import (
    FetchOutcome,
    ScanResult,
    enumerate_directories,
    fetch_with_retry,
)
from durbx.formatter import save_bodies, save_headers


class _FakeContent:
    def __init__(self, body: bytes) -> None:
        self._body = body

    async def read(self, limit: int) -> bytes:
        return self._body[:limit]


class _FakeResponse:
    def __init__(
        self,
        status: int,
        headers: dict[str, str],
        body: bytes = b"",
    ) -> None:
        self.status = status
        self.reason = {
            200: "OK",
            301: "Moved Permanently",
            404: "Not Found",
        }.get(status, "Response")
        self.headers = headers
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


def _result(
    path: str,
    headers: dict[str, str] | None = None,
    *,
    status: int | None = 200,
    body: str | None = None,
    target: str = "https://example.com",
) -> ScanResult:
    return ScanResult(
        path=path,
        status_code=status,
        url=f"{target}{path}",
        reason="Request failed" if status is None else "Response",
        size=len(body) if body is not None else 0,
        body_snippet=body,
        headers=headers,
    )


def test_save_headers_writes_mirrored_files(tmp_path) -> None:
    hits = [
        _result(
            "/admin/login.php",
            {
                "Server": "nginx",
                "Content-Type": "text/html",
                "Cache-Control": "no-store",
            },
            body="<html>login</html>",
        ),
        _result(
            "/admin/",
            {
                "Content-Type": "text/html",
                "X-Frame-Options": "DENY",
            },
            body="<html>admin</html>",
        ),
        _result(
            "/redirect",
            {
                "Location": "/admin/",
                "Server": "nginx",
            },
            status=301,
        ),
        _result(
            "/forbidden",
            {
                "Server": "nginx",
                "WWW-Authenticate": 'Basic realm="Restricted"',
            },
            status=403,
        ),
    ]
    save_dir = tmp_path / "loot"

    assert save_bodies(hits, str(save_dir)) == 2
    assert save_headers(hits, str(save_dir)) == 4

    assert (save_dir / "admin/login.php").read_text(
        encoding="utf-8"
    ) == "<html>login</html>"

    assert (save_dir / "admin/login.php.headers").read_text(
        encoding="utf-8"
    ) == (
        "Server: nginx\n"
        "Content-Type: text/html\n"
        "Cache-Control: no-store\n"
    )

    assert (save_dir / "admin/index.html.headers").read_text(
        encoding="utf-8"
    ) == (
        "Content-Type: text/html\n"
        "X-Frame-Options: DENY\n"
    )

    assert (save_dir / "redirect.headers").read_text(
        encoding="utf-8"
    ) == (
        "Location: /admin/\n"
        "Server: nginx\n"
    )

    assert (save_dir / "forbidden.headers").read_text(
        encoding="utf-8"
    ) == (
        "Server: nginx\n"
        'WWW-Authenticate: Basic realm="Restricted"\n'
    )

    assert not (save_dir / "redirect").exists()
    assert not (save_dir / "forbidden").exists()


def test_save_headers_skips_missing_headers(tmp_path) -> None:
    hits = [
        _result("/failed", status=None),
        _result("/old-result", status=200),
        _result(
            "/working",
            {"Server": "nginx"},
        ),
    ]
    save_dir = tmp_path / "loot"

    assert save_headers(hits, str(save_dir)) == 1

    assert not (save_dir / "failed.headers").exists()
    assert not (save_dir / "old-result.headers").exists()
    assert (save_dir / "working.headers").read_text(
        encoding="utf-8"
    ) == "Server: nginx\n"


def test_save_headers_collision_suffixes(tmp_path) -> None:
    hits = [
        _result(
            "/index.php",
            {"Server": "nginx"},
            body="body1",
        ),
        _result(
            "/index.php",
            {"Server": "Apache"},
            body="body2",
            target="https://other.example",
        ),
        _result(
            "/index.php",
            {"Server": "Caddy"},
            body="body3",
            target="https://third.example",
        ),
    ]
    save_dir = tmp_path / "loot"

    assert save_bodies(hits, str(save_dir)) == 3
    assert save_headers(hits, str(save_dir)) == 3

    assert (save_dir / "index.php").read_text(
        encoding="utf-8"
    ) == "body1"
    assert (save_dir / "index__2.php").read_text(
        encoding="utf-8"
    ) == "body2"
    assert (save_dir / "index__3.php").read_text(
        encoding="utf-8"
    ) == "body3"

    assert (save_dir / "index.php.headers").read_text(
        encoding="utf-8"
    ) == "Server: nginx\n"
    assert (save_dir / "index.php__2.headers").read_text(
        encoding="utf-8"
    ) == "Server: Apache\n"
    assert (save_dir / "index.php__3.headers").read_text(
        encoding="utf-8"
    ) == "Server: Caddy\n"


def test_save_headers_empty_dict_is_not_skipped(tmp_path) -> None:
    hits = [
        _result("/empty", {}),
    ]
    save_dir = tmp_path / "loot"

    assert save_headers(hits, str(save_dir)) == 1
    assert (save_dir / "empty.headers").read_bytes() == b"\n"


def test_save_headers_does_not_overwrite_saved_body(tmp_path) -> None:
    hits = [
        _result(
            "/index.php",
            {"Server": "nginx"},
            body="first body",
        ),
        _result(
            "/index.php.headers",
            {"Content-Type": "text/plain"},
            body="second body",
        ),
    ]
    save_dir = tmp_path / "loot"

    assert save_bodies(hits, str(save_dir)) == 2
    assert save_headers(hits, str(save_dir)) == 2

    assert (save_dir / "index.php").read_text(
        encoding="utf-8"
    ) == "first body"
    assert (save_dir / "index.php.headers").read_text(
        encoding="utf-8"
    ) == "second body"

    assert (save_dir / "index.php__2.headers").read_text(
        encoding="utf-8"
    ) == "Server: nginx\n"
    assert (save_dir / "index.php.headers.headers").read_text(
        encoding="utf-8"
    ) == "Content-Type: text/plain\n"


def test_save_headers_unwritable_directory_raises(tmp_path) -> None:
    # An existing file cannot be created as a directory.
    blocker = tmp_path / "blocked"
    blocker.write_text("i am a file", encoding="utf-8")
    hits = [
        _result("/", {"Server": "nginx"}),
    ]

    with pytest.raises(OSError):
        save_headers(hits, str(blocker))


@pytest.mark.parametrize("status", [200, 404])
def test_fetch_with_retry_captures_headers(status) -> None:
    headers = {
        "Content-Length": "5",
        "Server": "nginx",
        "X-Powered-By": "PHP",
        "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "https://example.com",
        "X-Custom-Header": "custom-value",
    }
    response = _FakeResponse(
        status=status,
        headers=headers,
        body=b"hello",
    )
    session = _FakeSession(response)

    outcome = asyncio.run(fetch_with_retry(
        session,
        "https://example.com/admin",
        max_retries=0,
        inspect_body=True,
    ))

    assert outcome.status == status
    assert outcome.headers == headers
    assert outcome.headers is not headers
    assert list(outcome.headers.items()) == list(headers.items())
    assert outcome.content_length == 5
    assert outcome.server == "nginx"
    assert outcome.powered_by == "PHP"
    if status == 200:
        assert outcome.body_snippet == "hello"
    else:
        assert outcome.body_snippet is None
    # Captured headers must not depend on the response's dict remaining
    # unchanged after fetch_with_retry() returns.
    headers["Server"] = "changed"
    assert outcome.headers["Server"] == "nginx"


@pytest.mark.parametrize("status", [200, 301])
def test_scan_carries_headers_onto_hits(monkeypatch, status) -> None:
    headers = {
        "Server": "nginx",
        "Cache-Control": "no-store",
    }
    if status == 301:
        headers["Location"] = "/admin/"

    async def fake_fetch(session, url, **kwargs):
        return FetchOutcome(
            status=status,
            reason="OK" if status == 200 else "Moved Permanently",
            content_length=32 if status == 200 else 0,
            attempts=1,
            redirect_target=headers.get("Location"),
            body_snippet="<html>hi</html>" if status == 200 else None,
            server=headers["Server"],
            headers=headers,
        )

    monkeypatch.setattr(
        enumerator_mod, "fetch_with_retry", fake_fetch
    )
    seen: list[ScanResult] = []
    summary = asyncio.run(enumerate_directories(
        "https://example.com",
        ["admin"],
        threads=1,
        detect_wildcards=False,
        show_progress=False,
        status_filter=[status],
        on_result=seen.append,
    ))

    assert summary.hits == 1
    assert summary.status_counts == {status: 1}
    assert len(seen) == 1
    assert seen[0].status_code == status
    assert seen[0].headers == headers
    if status == 301:
        assert seen[0].body_snippet is None
        assert seen[0].redirect_target == "/admin/"


def test_save_headers_cli_flag_parses() -> None:
    parser = build_parser()
    args = parser.parse_args([
        "-u", "https://example.com",
        "--save-bodies", "./loot",
        "--save-headers",
    ])

    assert args.save_headers is True
    assert args.save_bodies == "./loot"

    default_args = parser.parse_args([
        "-u", "https://example.com",
    ])

    assert default_args.save_headers is False
    assert default_args.save_bodies is None


def test_save_headers_requires_save_bodies(monkeypatch, tmp_path) -> None:
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")

    def unexpected_scan(*args, **kwargs):
        pytest.fail(
            "Scanning must not start when --save-bodies is missing"
        )

    monkeypatch.setattr(
        cli_mod, "enumerate_directories", unexpected_scan
    )
    monkeypatch.setattr(sys, "argv", [
        "durbx",
        "-u", "https://example.com",
        "-w", str(wordlist),
        "--save-headers",
    ])

    assert cli_mod.main() == 2
