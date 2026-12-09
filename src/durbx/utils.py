import logging
import argparse
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

console = Console()


def set_no_color() -> Console:
    """Replace the shared console with one that emits no ANSI colors.

    Used by ``--no-color``: the banner, hit lines, and summary keep
    printing (unlike ``-q``, which suppresses them) — just without color,
    for clean piped logs. Returns the new console so callers that
    imported the old one by value (``cli.py``) can rebind theirs too.
    """
    global console
    console = Console(no_color=True)
    return console

LOGO = r"""
[bold blue]    ____             __   _  __[/bold blue]   [bold white]DurbX[/bold white] [dim]v0.1.0[/dim]
[bold blue]   / __ \__  _______/ /_ | |/ /[/bold blue]   [dim]Advanced Directory Discovery[/dim]
[bold blue]  / / / / / / / ___/ __ \|   / [/bold blue]   [bold white]by Harsh Zagade[/bold white]
[bold blue] / /_/ / /_/ / /  / /_/ /   |  [/bold blue]
[bold blue]/_____/\__,_/_/  /_.___/_/|_|  [/bold blue]
"""

class RichHelpCommand(argparse.HelpFormatter):
    """Custom formatter for professional help output."""
    pass

def setup_logging(verbose, quiet):
    log = logging.getLogger("durbx")
    if quiet:
        log.setLevel(logging.ERROR)
        log.addHandler(logging.NullHandler())
        log.propagate = False
        return log
    
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="%H:%M:%S",
        handlers=[RichHandler(
            rich_tracebacks=True, 
            console=console, 
            show_path=False,
            markup=True,
            highlighter=None
        )]
    )
    logging.getLogger("aiohttp").setLevel(logging.WARNING)
    
    return log

def print_help():
    console.print(f"\n{LOGO}")
    console.print(f"\n[bold white]USAGE[/bold white]")
    console.print(r"  $ durbx [dim]\[options][/dim] -u <url> -w <wordlist>")
    
    groups = {
        "CORE SETTINGS": [
            ("-u, --url", "Target URL [dim](e.g. https://example.com)[/dim]"),
            ("--targets", "Target list file [dim](one URL per line; use instead of -u)[/dim]"),
            ("-w, --wordlist", "Path to wordlist file [dim](repeatable or comma-separated; merged, deduped; use - for stdin)[/dim]"),
            ("--stdin", "Read candidate paths from stdin [dim](instead of a wordlist file)[/dim]"),
            ("-x, --extensions", "Append extensions to each word [dim](e.g. php,html)[/dim]"),
            ("-t, --threads", "Concurrent threads [dim](default: 50)[/dim]"),
            ("--delay", "Pause between requests per worker [dim](default: 0)[/dim]"),
            ("--rate-limit", "Global requests-per-second cap [dim](shared across workers)[/dim]"),
            ("--user-agent", "Custom User-Agent header [dim](default: DurbX/0.1)[/dim]"),
            ("--random-agent", "Rotate User-Agent per request [dim](built-in browser list)[/dim]"),
            ("-H, --header", "Custom HTTP header [dim](repeatable; overrides --user-agent)[/dim]"),
            ("--cookie", "Send a session cookie [dim](repeatable NAME=VALUE; one Cookie header; an explicit -H Cookie wins)[/dim]"),
            ("--basic-auth", "HTTP Basic auth [dim](USER:PASS; sets Authorization: Basic; an explicit -H Authorization wins)[/dim]"),
            ("--host-header", "Override the Host header [dim](e.g. vhost.example.com; for vhost scanning; an explicit -H Host wins)[/dim]"),
            ("-m, --method", "HTTP request method [dim](GET/HEAD/POST; default: GET)[/dim]"),
        ],
        "FILTERS": [
            ("-a, --all", "Show all status codes [dim](except 404)[/dim]"),
            ("--status", "Show only these codes [dim](default: 200; ranges like 200-299)[/dim]"),
            ("--exclude", "Exclude these codes [dim](e.g. 404,500; ranges like 500-599)[/dim]"),
            ("--filter-length", "Hide responses with these body sizes [dim](e.g. 1234,5678)[/dim]"),
            ("--match-length", "Show only responses with these body sizes [dim](e.g. 1234,5678)[/dim]"),
            ("--min-size", "Hide responses smaller than N bytes [dim](e.g. 100)[/dim]"),
            ("--max-size", "Hide responses larger than N bytes [dim](e.g. 100000)[/dim]"),
            ("--grep", "Tag hits whose first 8 KB of body matches a regex [dim](e.g. password|secret; tags only, never filters)[/dim]"),
            ("--content-type", "Show only hits whose Content-Type matches this regex [dim](e.g. application/json; case-insensitive)[/dim]"),
            ("--exclude-path", "Skip wordlist entries matching a regex [dim](repeatable; before -x expansion)[/dim]"),
            ("--include-path", "Scan only wordlist entries matching a regex [dim](repeatable; allowlist counterpart to --exclude-path; before -x expansion)[/dim]"),
            ("--base-path", "Prepend a path prefix to every entry [dim](e.g. /api/v1; after --include-path/--exclude-path, before -x expansion)[/dim]"),
            ("--timeout", "Request timeout in seconds [dim](default: 3.0)[/dim]"),
            ("--retries", "Retry retryable statuses with backoff [dim](default: 3; 0 disables)[/dim]"),
            ("--retry-on", "Statuses to retry like 429 [dim](e.g. 500,502,503; default: 429 only)[/dim]"),
            ("--max-backoff", "Cap the retry backoff sleep [dim](seconds; default: 60; a long Retry-After cannot stall the scan)[/dim]"),
            ("--no-wildcard", "Disable soft-404 wildcard detection"),
            ("--follow-redirects", "Follow 3xx redirects [dim](default: report them)[/dim]"),
            ("--recurse", "Replay the wordlist under discovered directories [dim](DEPTH levels; a hit counts as a directory when it is a trailing-slash path, a 301, or a directory listing)[/dim]"),
        ],
        "OUTPUT & LOGGING": [
            ("--proxy", "HTTP proxy URL"),
            ("-o, --output", "Save hits to a file"),
            ("--json", "Save a machine-readable JSON report (hits + stats) to a file"),
            ("--jsonl", "Save a JSON Lines report (one JSON object per hit) to a file"),
            ("--csv", "Save a CSV report (one row per hit) to a file"),
            ("--save-bodies", "Save the first 8 KB of each hit's body to a directory [dim](mirrored by path, for offline review)[/dim]"),
            ("--show-errors", "Show failed requests with their error detail [dim](counted separately from hits)[/dim]"),
            ("--save-headers", "Save response headers for every displayed hit [dim](.headers files; requires --save-bodies DIR)[/dim]"),
            ("--only-titles", "Print only path, status, and page title per hit [dim](compact one-line mode for quick triage)[/dim]"),
            ("--sort", "Sort hits by path in -o/--json/--jsonl/--csv output [dim](per target; live terminal lines stay in completion order)[/dim]"),
            ("--fail-on", "Exit non-zero when a hit matches these codes [dim](e.g. 200; ranges like 500-599; for CI gates)[/dim]"),
            ("--checkpoint", "Write resume checkpoints during the scan [dim](single-target)[/dim]"),
            ("--resume", "Resume an interrupted scan from a checkpoint [dim](single-target)[/dim]"),
            ("-v, --verbose", "Enable detailed logging"),
            ("-q, --quiet", "Minimal output mode"),
            ("--no-color", "Disable ANSI colors in terminal output [dim](banner, hits, summary; unlike -q, output still prints)[/dim]"),
            ("--no-progress", "Hide the live progress bar [dim](hit lines and final summary still print; unlike -q)[/dim]"),
            ("-h, --help", "Show this help message"),
        ]
    }

    for group, options in groups.items():
        table = Table(box=None, expand=False, show_header=False, pad_edge=False)
        table.add_column("Option", style="blue", width=24)
        table.add_column("Description", style="white")
        
        for opt, desc in options:
            table.add_row(f"  {opt}", desc)
            
        console.print(f"\n[bold white]{group}[/bold white]")
        console.print(table)
        
    console.print(f"\n[bold white]EXAMPLES[/bold white]")
    console.print("  [dim]$[/dim] durbx -u https://example.com -w common.txt")
    console.print("  [dim]$[/dim] durbx --targets targets.txt -w common.txt -q")
    console.print("  [dim]$[/dim] durbx -u example.com -w words.txt --status 200,301")
    console.print("  [dim]$[/dim] durbx -u example.com -w words.txt -t 100 -q\n")
