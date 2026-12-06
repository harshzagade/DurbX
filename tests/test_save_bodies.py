import asyncio

import pytest

from durbx import enumerator as enumerator_mod
from durbx.cli import build_parser
from durbx.enumerator import (
    FetchOutcome,
    ScanResult,
    enumerate_directories,
    fetch_with_retry,
)
from durbx.formatter import body_filename, save_bodies


BODY = b"<html><head><title>Admin Panel</title></head><body>secret</body></html>"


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


def _fetch(body: bytes, status: int = 200, inspect_body: bool = True):
    return asyncio.run(fetch_with_retry(
        _FakeSession(_FakeResponse(status, body)), "https://example.com/admin",
        max_retries=0, inspect_body=inspect_body))


def test_body_filename_mapping() -> None:
    assert body_filename("/") == "index.html"
    assert body_filename("/admin") == "admin"
    assert body_filename("/admin/") == "admin/index.html"
    assert body_filename("/path/to/file.php") == "path/to/file.php"
    # Query/fragment characters are not path characters: scrubbed.
    assert body_filename("/complex/path/with?query=1#hash") == "complex/path/with_query_1_hash"
    # ".." pops the previous segment, so a crafted path cannot escape DIR.
    assert body_filename("../../etc/passwd") == "etc/passwd"
    assert body_filename("/a/b/c/../../d") == "a/d"
    assert body_filename("/a/./b") == "a/b"
    long_segment = "a" * 150
    assert body_filename(f"/{long_segment}") == "a" * 100


def test_fetch_with_retry_captures_snippet_only_when_inspecting() -> None:
    outcome = _fetch(BODY, inspect_body=True)
    assert outcome.body_snippet == BODY.decode("utf-8")
    assert outcome.page_title == "Admin Panel"
    outcome_no_inspect = _fetch(BODY, inspect_body=False)
    assert outcome_no_inspect.body_snippet is None
    # Non-200 bodies are never read, so they never carry a snippet.
    outcome_404 = _fetch(BODY, status=404, inspect_body=True)
    assert outcome_404.body_snippet is None
    # An empty 200 body carries no snippet (same rule as the hash).
    assert _fetch(b"", inspect_body=True).body_snippet is None


def test_scan_carries_body_snippet_onto_hits(monkeypatch) -> None:
    async def fake_fetch(session, url, **kwargs):
        return FetchOutcome(status=200, reason="OK", content_length=512,
                            attempts=1, body_snippet="<html>hi</html>")

    monkeypatch.setattr(enumerator_mod, "fetch_with_retry", fake_fetch)
    seen: list[ScanResult] = []
    summary = asyncio.run(enumerate_directories(
        "https://example.com", ["admin"], threads=1, detect_wildcards=False,
        on_result=seen.append))
    assert summary.hits == 1
    assert seen[0].body_snippet == "<html>hi</html>"


def test_save_bodies_writes_mirrored_files(tmp_path) -> None:
    hits = [
        ScanResult(path="/index.php", status_code=200, url="https://example.com/index.php",
                   reason="OK", size=10, body_snippet="snippet1"),
        ScanResult(path="/api/data", status_code=200, url="https://example.com/api/data",
                   reason="OK", size=10, body_snippet="snippet2"),
        ScanResult(path="/admin/", status_code=200, url="https://example.com/admin/",
                   reason="OK", size=10, body_snippet="snippet3"),
        # No snippet: skipped silently, never written.
        ScanResult(path="/no-body", status_code=404, url="https://example.com/no-body",
                   reason="Not Found", size=0, body_snippet=None),
        # Same path again (e.g. second target): collision suffix.
        ScanResult(path="/index.php", status_code=200, url="https://other.example/index.php",
                   reason="OK", size=15, body_snippet="snippet4"),
    ]
    save_dir = tmp_path / "loot"
    assert save_bodies(hits, str(save_dir)) == 4
    assert (save_dir / "index.php").read_text() == "snippet1"
    assert (save_dir / "api/data").read_text() == "snippet2"
    assert (save_dir / "admin/index.html").read_text() == "snippet3"
    assert (save_dir / "index__2.php").read_text() == "snippet4"
    assert not (save_dir / "no-body").exists()


def test_save_bodies_unwritable_directory_raises(tmp_path) -> None:
    # DIR path is an existing file, so it cannot be created as a directory.
    blocker = tmp_path / "blocked"
    blocker.write_text("i am a file")
    hits = [ScanResult(path="/", status_code=200, url="https://example.com/",
                       reason="OK", size=5, body_snippet="test")]
    with pytest.raises(OSError):
        save_bodies(hits, str(blocker))


def test_save_bodies_cli_flag_parses() -> None:
    args = build_parser().parse_args(["-u", "https://example.com", "--save-bodies", "./loot"])
    assert args.save_bodies == "./loot"
