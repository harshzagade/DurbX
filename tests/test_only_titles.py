"""Tests for --only-titles: compact path/status/title hit lines."""

from durbx.cli import build_parser
from durbx.enumerator import ScanResult
from durbx.formatter import (
    format_result,
    format_title_line,
    plain_result_line,
    render_plain_results,
)


def _hit(**kwargs):
    defaults = {
        "path": "/admin",
        "status_code": 200,
        "url": "https://example.com/admin",
        "reason": "OK",
        "size": 512,
    }
    defaults.update(kwargs)
    return ScanResult(**defaults)


def test_format_title_line_with_title() -> None:
    line = format_title_line(_hit(page_title="Admin Panel"))
    assert "/admin" in line
    assert "200" in line
    assert "Admin Panel" in line
    # No size, no URL suffix, no notes.
    assert "512B" not in line
    assert "https://example.com" not in line
    assert "(title:" not in line


def test_format_title_line_without_title_has_no_trailing_space() -> None:
    line = format_title_line(_hit())
    assert line == "/admin               200"
    assert line == line.rstrip()


def test_format_title_line_failed_request_shows_reason() -> None:
    line = format_title_line(
        _hit(path="/fail", status_code=None, reason="Request timed out", size=0)
    )
    assert "/fail" in line
    assert "-" in line
    assert "(Request timed out)" in line


def test_format_result_only_titles_matches_title_line() -> None:
    hit = _hit(page_title="Admin Panel")
    assert format_result(hit, color=False, only_titles=True) == format_title_line(hit)


def test_format_result_default_keeps_full_line() -> None:
    hit = _hit(page_title="Admin Panel")
    line = format_result(hit, color=False)
    assert "512B" in line
    assert "(title: Admin Panel)" in line


def test_render_plain_results_only_titles() -> None:
    results = [
        _hit(path="/one", page_title="One"),
        _hit(path="/two", page_title="Two"),
    ]
    output = render_plain_results(results, only_titles=True)
    assert output == "\n".join(format_title_line(hit) for hit in results)
    assert "512B" not in output


def test_only_titles_cli_flag() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["-u", "example.com", "-w", "words.txt", "--only-titles"]
    )
    assert args.only_titles is True
    args = parser.parse_args(["-u", "example.com", "-w", "words.txt"])
    assert args.only_titles is False
