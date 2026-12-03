"""Tests for multiple-wordlist support: parse_wordlist_args, load_wordlist
with a list, and the CLI end-to-end paths.

Follows the patterns in tests/test_stdin_input.py: tmp_path fixtures,
main([...]) calls with the aiohttp stub, _reset_stub_sessions(), and
monkeypatch for stdin.
"""
from __future__ import annotations

import io
import sys

import aiohttp
import pytest

from durbx.cli import build_parser, main
from durbx.enumerator import load_wordlist, parse_wordlist_args


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reset_stub_sessions() -> None:
    aiohttp.ClientSession.instances.clear()


def _write(path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# parse_wordlist_args
# ---------------------------------------------------------------------------

class TestParseWordlistArgs:
    def test_flattens_comma_separated(self) -> None:
        assert parse_wordlist_args(["a.txt,b.txt", "c.txt"]) == [
            "a.txt",
            "b.txt",
            "c.txt",
        ]

    def test_strips_spaces_around_commas(self) -> None:
        assert parse_wordlist_args([" a.txt , b.txt "]) == ["a.txt", "b.txt"]

    def test_drops_empty_pieces_from_trailing_comma(self) -> None:
        assert parse_wordlist_args(["a.txt,"]) == ["a.txt"]

    def test_none_returns_empty(self) -> None:
        assert parse_wordlist_args(None) == []

    def test_empty_list_returns_empty(self) -> None:
        assert parse_wordlist_args([]) == []

    def test_stdin_alone_is_allowed(self) -> None:
        assert parse_wordlist_args(["-"]) == ["-"]

    def test_stdin_mixed_with_file_raises(self) -> None:
        with pytest.raises(ValueError, match="stdin"):
            parse_wordlist_args(["-", "a.txt"])

    def test_stdin_in_comma_value_mixed_raises(self) -> None:
        with pytest.raises(ValueError, match="stdin"):
            parse_wordlist_args(["-,a.txt"])


# ---------------------------------------------------------------------------
# load_wordlist — single-string paths still work (regression)
# ---------------------------------------------------------------------------

class TestLoadWordlistSingleString:
    def test_loads_single_file(self, tmp_path) -> None:
        f = tmp_path / "words.txt"
        _write(f, ["admin", "login"])
        assert load_wordlist(str(f)) == ["admin", "login"]

    def test_stdin_via_dash(self, monkeypatch) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO("admin\nlogin\n"))
        assert load_wordlist("-") == ["admin", "login"]

    def test_missing_file_raises(self, tmp_path) -> None:
        with pytest.raises(FileNotFoundError):
            load_wordlist(str(tmp_path / "nonexistent.txt"))


# ---------------------------------------------------------------------------
# load_wordlist — list-of-paths
# ---------------------------------------------------------------------------

class TestLoadWordlistList:
    def test_merges_two_files_in_order(self, tmp_path) -> None:
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        _write(a, ["admin", "login"])
        _write(b, ["backup", "config"])
        result = load_wordlist([str(a), str(b)])
        assert result == ["admin", "login", "backup", "config"]

    def test_cross_file_dedup_first_occurrence_wins(self, tmp_path) -> None:
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        _write(a, ["admin", "login"])
        _write(b, ["login", "backup"])  # "login" is a duplicate
        result = load_wordlist([str(a), str(b)])
        assert result == ["admin", "login", "backup"]
        assert result.count("login") == 1

    def test_per_file_normalization_applied(self, tmp_path) -> None:
        # Blanks, comments, and leading slashes are stripped by parse_wordlist_lines
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        _write(a, ["# comment", "", "/admin", "login"])
        _write(b, ["  backup  ", "#skip", "/login"])
        result = load_wordlist([str(a), str(b)])
        assert result == ["admin", "login", "backup"]

    def test_missing_file_in_list_raises(self, tmp_path) -> None:
        a = tmp_path / "a.txt"
        _write(a, ["admin"])
        missing = tmp_path / "missing.txt"
        with pytest.raises(FileNotFoundError, match="missing"):
            load_wordlist([str(a), str(missing)])

    def test_single_element_list_works(self, tmp_path) -> None:
        a = tmp_path / "a.txt"
        _write(a, ["admin"])
        assert load_wordlist([str(a)]) == ["admin"]


# ---------------------------------------------------------------------------
# Parser: -w becomes action="append"
# ---------------------------------------------------------------------------

class TestParserMultipleW:
    def test_single_w_gives_list_of_one(self) -> None:
        args = build_parser().parse_args(["-u", "example.com", "-w", "a.txt"])
        assert args.wordlist == ["a.txt"]

    def test_repeated_w_gives_list(self) -> None:
        args = build_parser().parse_args(
            ["-u", "example.com", "-w", "a.txt", "-w", "b.txt"]
        )
        assert args.wordlist == ["a.txt", "b.txt"]

    def test_no_w_gives_none(self) -> None:
        args = build_parser().parse_args(["-u", "example.com", "--stdin"])
        assert args.wordlist is None


# ---------------------------------------------------------------------------
# CLI end-to-end
# ---------------------------------------------------------------------------

class TestCLIMultipleWordlists:
    def test_two_w_flags_requests_both(self, tmp_path) -> None:
        _reset_stub_sessions()
        w1 = tmp_path / "w1.txt"
        w2 = tmp_path / "w2.txt"
        _write(w1, ["admin"])
        _write(w2, ["login"])
        rc = main(["-u", "http://example.com", "-w", str(w1), "-w", str(w2), "--no-wildcard", "-q"])
        assert rc == 0
        session = aiohttp.ClientSession.instances[-1]
        urls = [url for _m, url, _kw in session.requests]
        assert any(url.endswith("/admin") for url in urls)
        assert any(url.endswith("/login") for url in urls)

    def test_comma_form_requests_both(self, tmp_path) -> None:
        _reset_stub_sessions()
        w1 = tmp_path / "w1.txt"
        w2 = tmp_path / "w2.txt"
        _write(w1, ["admin"])
        _write(w2, ["login"])
        rc = main(["-u", "http://example.com", "-w", f"{w1},{w2}", "--no-wildcard", "-q"])
        assert rc == 0
        session = aiohttp.ClientSession.instances[-1]
        urls = [url for _m, url, _kw in session.requests]
        assert any(url.endswith("/admin") for url in urls)
        assert any(url.endswith("/login") for url in urls)

    def test_cross_file_dedup_in_scan(self, tmp_path) -> None:
        # Shared entry "admin" should be requested only once.
        _reset_stub_sessions()
        w1 = tmp_path / "w1.txt"
        w2 = tmp_path / "w2.txt"
        _write(w1, ["admin", "login"])
        _write(w2, ["admin", "backup"])
        rc = main(["-u", "http://example.com", "-w", str(w1), "-w", str(w2), "--no-wildcard", "-q"])
        assert rc == 0
        session = aiohttp.ClientSession.instances[-1]
        admin_urls = [url for _m, url, _kw in session.requests if url.endswith("/admin")]
        assert len(admin_urls) == 1

    def test_stdin_plus_w_flag_returns_2(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO("admin\n"))
        w1 = tmp_path / "w1.txt"
        _write(w1, ["login"])
        rc = main(["-u", "http://example.com", "--stdin", "-w", str(w1), "-q"])
        assert rc == 2

    def test_w_dash_plus_w_file_returns_2(self, tmp_path) -> None:
        w1 = tmp_path / "w1.txt"
        _write(w1, ["login"])
        rc = main(["-u", "http://example.com", "-w", "-", "-w", str(w1), "-q"])
        assert rc == 2

    def test_w_dash_reads_stdin(self, monkeypatch) -> None:
        _reset_stub_sessions()
        monkeypatch.setattr(sys, "stdin", io.StringIO("admin\n"))
        rc = main(["-u", "http://example.com", "-w", "-", "--no-wildcard", "-q"])
        assert rc == 0
        session = aiohttp.ClientSession.instances[-1]
        assert any(url.endswith("/admin") for _m, url, _kw in session.requests)
