import aiohttp
import pytest

from durbx.cli import main
from durbx.enumerator import parse_host_header


def _reset_stub_sessions() -> None:
    aiohttp.ClientSession.instances.clear()


def test_parse_host_header_none_is_none() -> None:
    assert parse_host_header(None) is None


def test_parse_host_header_keeps_host_and_port() -> None:
    assert parse_host_header("vhost.example.com") == "vhost.example.com"
    assert parse_host_header("vhost.example.com:8080") == "vhost.example.com:8080"


def test_parse_host_header_strips_surrounding_whitespace() -> None:
    assert parse_host_header("  vhost.example.com  ") == "vhost.example.com"


def test_parse_host_header_empty_fails_fast() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        parse_host_header("")
    with pytest.raises(ValueError, match="must not be empty"):
        parse_host_header("   ")


def test_parse_host_header_whitespace_inside_fails_fast() -> None:
    with pytest.raises(ValueError, match="Invalid Host header value"):
        parse_host_header("vhost .example.com")


def test_parse_host_header_path_chars_fail_fast() -> None:
    with pytest.raises(ValueError, match="must be a host, not a path"):
        parse_host_header("vhost.example.com/admin")
    with pytest.raises(ValueError, match="must be a host, not a path"):
        parse_host_header("vhost.example.com?x=1")
    with pytest.raises(ValueError, match="must be a host, not a path"):
        parse_host_header("vhost.example.com#frag")


def test_cli_host_header_sent_with_every_request(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\nlogin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--host-header",
            "vhost.example.com",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    # The header is overridden, not the URL: requests still go to the
    # target's host, carrying the vhost as the Host header.
    assert session.headers["Host"] == "vhost.example.com"
    assert session.skip_auto_headers == {"HOST"}
    requested = {url for _, url, _ in session.requests}
    assert requested == {
        "https://example.com/admin",
        "https://example.com/login",
    }


def test_cli_host_header_with_port(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--host-header",
            "vhost.example.com:8080",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    assert session.headers["Host"] == "vhost.example.com:8080"
    assert session.skip_auto_headers == {"HOST"}


def test_cli_host_header_explicit_header_wins(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "-H",
            "Host: other.example.com",
            "--host-header",
            "vhost.example.com",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    assert session.headers["Host"] == "other.example.com"
    assert session.skip_auto_headers == {"HOST"}


def test_cli_no_host_header_by_default(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 0
    session = aiohttp.ClientSession.instances[-1]
    assert not any(name.lower() == "host" for name in session.headers)
    assert session.skip_auto_headers is None


def test_cli_host_header_empty_exit_2(tmp_path) -> None:
    _reset_stub_sessions()
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("admin\n", encoding="utf-8")
    rc = main(
        [
            "-u",
            "example.com",
            "-w",
            str(wordlist),
            "--host-header",
            "",
            "--no-wildcard",
            "-q",
        ]
    )
    assert rc == 2
