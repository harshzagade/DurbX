import asyncio
import csv
import io
import json

import aiohttp
import pytest

from colorama import Fore, Style

from durbx import enumerator as enumerator_mod
from durbx.cli import build_parser
from durbx.enumerator import (
    FetchOutcome,
    ScanResult,
    ScanSummary,
    WildcardFingerprint,
    enumerate_directories,
    is_directory_hit,
    is_wildcard_match,
    should_show_result,
)
from durbx.formatter import (
    format_result,
    plain_result_line,
    render_csv_report,
    render_json_report,
    render_jsonl_report,
    render_plain_results,
)


# Some dependency stubs provide only the ClientError base class.
_CONNECTION_ERROR = getattr(
    aiohttp, "ClientConnectionError", aiohttp.ClientError
)


def _error_result() -> ScanResult:
    return ScanResult(
        path="/broken",
        status_code=None,
        url="https://example.com/broken",
        reason="Connection refused",
        size=0,
    )


def _scan(monkeypatch, failure, **kwargs):
    async def fake_fetch(session, url, **request_kwargs):
        if url.endswith("/broken"):
            raise failure
        return FetchOutcome(
            status=200,
            reason="OK",
            content_length=32,
            attempts=1,
            server="nginx",
            powered_by="PHP",
        )

    monkeypatch.setattr(
        enumerator_mod, "fetch_with_retry", fake_fetch
    )
    seen: list[ScanResult] = []
    summary = asyncio.run(enumerate_directories(
        "https://example.com",
        ["broken", "working"],
        threads=1,
        detect_wildcards=False,
        show_progress=False,
        on_result=seen.append,
        **kwargs,
    ))
    return summary, seen


def test_failed_request_hidden_by_default(monkeypatch) -> None:
    summary, seen = _scan(
        monkeypatch, _CONNECTION_ERROR("Connection refused")
    )

    assert summary.total == 2
    assert summary.completed == 2
    assert summary.hits == 1
    assert summary.errors == 0
    assert summary.status_counts == {200: 1}
    assert len(seen) == 1
    assert seen[0].path == "/working"
    assert seen[0].status_code == 200


def test_failed_request_shown_with_show_errors(monkeypatch) -> None:
    summary, seen = _scan(
        monkeypatch,
        _CONNECTION_ERROR("Connection refused"),
        show_errors=True,
    )

    assert summary.total == 2
    assert summary.completed == 2
    assert summary.hits == 1
    assert summary.errors == 1
    assert summary.status_counts == {200: 1}
    assert summary.wildcard_filtered == 0
    assert summary.directory_listings == 0
    assert summary.duplicate_bodies_collapsed == 0
    assert summary.recursed_directories == 0
    assert summary.tech_headers == {
        "Server": {"nginx": 1},
        "X-Powered-By": {"PHP": 1},
    }
    assert len(seen) == 2
    errors = [result for result in seen if result.status_code is None]
    assert len(errors) == 1
    assert errors[0].path == "/broken"
    assert errors[0].reason == "Connection refused"
    assert errors[0].size == 0
    hits = [result for result in seen if result.status_code == 200]
    assert len(hits) == 1
    assert hits[0].path == "/working"


@pytest.mark.parametrize(
    ("failure", "expected_reason"),
    [
        (asyncio.TimeoutError(), "Request timed out"),
        (asyncio.TimeoutError("Read timed out"), "Read timed out"),
        (_CONNECTION_ERROR(), "Request failed"),
    ],
)
def test_failed_request_reason(
    monkeypatch, failure, expected_reason
) -> None:
    summary, seen = _scan(
        monkeypatch, failure, show_errors=True
    )

    assert summary.hits == 1
    assert summary.errors == 1
    errors = [result for result in seen if result.status_code is None]
    assert len(errors) == 1
    assert errors[0].reason == expected_reason


def test_show_errors_bypasses_http_display_filters(monkeypatch) -> None:
    summary, seen = _scan(
        monkeypatch,
        _CONNECTION_ERROR("Connection refused"),
        show_errors=True,
        status_filter=[403],
        exclude_filter=[200],
        filter_lengths=[0],
        match_lengths=[100],
        min_size=100,
        max_size=200,
    )

    assert summary.completed == 2
    assert summary.hits == 0
    assert summary.errors == 1
    assert summary.status_counts == {}
    assert summary.tech_headers == {}
    assert len(seen) == 1
    assert seen[0].path == "/broken"
    assert seen[0].status_code is None
    assert seen[0].reason == "Connection refused"


def test_failed_request_is_not_http_hit_or_directory() -> None:
    result = ScanResult(
        path="/broken/",
        status_code=None,
        url="https://example.com/broken/",
        reason="Connection refused",
        size=0,
    )
    fingerprint = WildcardFingerprint(status=200, size=0)

    assert not should_show_result(result)
    assert not should_show_result(result, all_codes=True)
    assert not is_wildcard_match(result, fingerprint)
    assert not is_directory_hit(result)


def test_error_result_formatter() -> None:
    result = _error_result()
    expected = (
        f"{'/broken':<20} {'-':<5} {'0B':<10}"
        " (Connection refused)"
    )

    assert plain_result_line(result) == expected
    assert format_result(result, color=False) == expected
    assert format_result(result) == (
        Fore.RED + expected + Style.RESET_ALL
    )


def test_normal_result_formatter_unchanged() -> None:
    result = ScanResult(
        path="/working",
        status_code=200,
        url="https://example.com/working",
        reason="OK",
        size=32,
    )
    expected = (
        f"{'/working':<20} {'200':<5} {'32B':<10}"
        " -> https://example.com/working"
    )

    assert plain_result_line(result) == expected
    assert format_result(result, color=False) == expected


def test_failed_request_in_durable_reports() -> None:
    result = _error_result()
    grouped = [("https://example.com", [result])]
    summaries = [
        ScanSummary(
            total=1,
            completed=1,
            hits=0,
            errors=1,
        )
    ]

    plain = render_plain_results([result])
    assert plain_result_line(result) == plain
    assert "Connection refused" in plain

    report = json.loads(
        render_json_report(grouped, summaries, 0.1)
    )
    assert report["stats"]["hits"] == 0
    assert report["stats"]["status_counts"] == {}
    assert len(report["results"]) == 1
    assert report["results"][0]["status_code"] is None
    assert report["results"][0]["reason"] == "Connection refused"

    jsonl = render_jsonl_report(grouped)
    records = [json.loads(line) for line in jsonl.splitlines()]
    assert len(records) == 1
    assert records[0]["status_code"] is None
    assert records[0]["reason"] == "Connection refused"

    csv_report = render_csv_report(grouped)
    rows = list(csv.DictReader(io.StringIO(csv_report)))
    assert len(rows) == 1
    assert rows[0]["status_code"] == ""
    assert rows[0]["reason"] == "Connection refused"


def test_show_errors_cli_flag_parses() -> None:
    args = build_parser().parse_args([
        "-u", "https://example.com",
        "--show-errors",
    ])

    assert args.show_errors is True


def test_show_errors_cli_default_is_false() -> None:
    args = build_parser().parse_args([
        "-u", "https://example.com",
    ])

    assert args.show_errors is False
