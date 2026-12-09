import argparse
import asyncio
from dataclasses import replace
import sys
import time
from pathlib import Path
from .enumerator import (
    DEFAULT_DELAY,
    DEFAULT_MAX_RETRIES,
    DEFAULT_METHOD,
    DEFAULT_THREADS,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    apply_base_path,
    build_basic_auth_header,
    build_cookie_header,
    enumerate_directories,
    expand_extensions,
    filter_excluded_paths,
    filter_included_paths,
    load_checkpoint,
    load_stdin_entries,
    load_targets,
    load_wordlist,
    normalize_target,
    parse_base_path,
    parse_content_type_pattern,
    parse_exclude_paths,
    parse_extensions,
    parse_filter_lengths,
    parse_grep_pattern,
    parse_headers,
    parse_host_header,
    parse_include_paths,
    parse_cookies,
    parse_match_lengths,
    parse_max_backoff,
    parse_max_size,
    parse_method,
    parse_min_size,
    parse_rate_limit,
    parse_recurse_depth,
    parse_status_codes,
    parse_wordlist_args,
)
from .formatter import (
    _aggregate_tech_headers,
    format_result,
    format_status_breakdown,
    format_tech_headers_summary,
    render_csv_report,
    render_json_report,
    render_jsonl_report,
    render_latency_summary,
    render_plain_results,
    save_bodies,
    save_headers,
    sort_hits_by_path,
)
from .utils import LOGO, set_no_color, setup_logging, console, print_help


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="durbx",
        description="DurbX - Directory Enumeration Tool",
        add_help=False
    )
    parser.add_argument("-u", "--url", help="Target URL (use --targets for many)")
    parser.add_argument("--targets", help="File with target URLs, one per line (use instead of -u)")
    parser.add_argument("-w", "--wordlist", action="append", default=None, help="Wordlist file to use (repeatable or comma-separated for multiple files, merged and deduped; use - for stdin)")
    parser.add_argument("--stdin", action="store_true", help="Read candidate paths from stdin instead of a wordlist file")
    parser.add_argument("-x", "--extensions", help="Append file extensions to each word (e.g. php,html)")
    parser.add_argument("-t", "--threads", type=int, default=DEFAULT_THREADS, help=f"Threads (default: {DEFAULT_THREADS})")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT})")
    parser.add_argument("--retries", type=int, default=DEFAULT_MAX_RETRIES, help=f"Retries on retryable statuses with backoff (default: {DEFAULT_MAX_RETRIES}; 0 disables)")
    parser.add_argument("--retry-on", help="Status codes to retry with the same backoff/Retry-After handling as 429 (e.g. 500,502,503 or ranges like 500-599; default: 429 only)")
    parser.add_argument("--max-backoff", help="Cap the retry backoff sleep in seconds (e.g. 5; default: 60, so a long Retry-After cannot stall the scan)")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help=f"Pause in seconds between requests per worker (default: {DEFAULT_DELAY}; for stealthy/rate-limited targets)")
    parser.add_argument("--rate-limit", type=float, default=None, help="Global requests-per-second cap shared across workers (e.g. 10; complements --delay)")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help=f"Custom User-Agent header (default: {DEFAULT_USER_AGENT})")
    parser.add_argument("--random-agent", action="store_true", help="Rotate the User-Agent per request from a built-in browser list (overrides --user-agent; an explicit -H User-Agent still wins)")
    parser.add_argument("-H", "--header", action="append", default=None, help="Custom HTTP header, e.g. -H 'Authorization: Bearer abc' (repeatable; overrides --user-agent)")
    parser.add_argument("--cookie", action="append", default=None, help="Send a session cookie, e.g. --cookie session=abc123 (repeatable; combined into one Cookie header; an explicit -H Cookie wins)")
    parser.add_argument("--basic-auth", help="HTTP Basic auth, e.g. --basic-auth user:pass (sets Authorization: Basic ...; an explicit -H Authorization wins)")
    parser.add_argument("--host-header", help="Override the Host header sent with every request (e.g. vhost.example.com or vhost.example.com:8080; for vhost scanning behind shared IPs or load balancers; an explicit -H Host wins)")
    parser.add_argument("-m", "--method", default=DEFAULT_METHOD, help=f"HTTP method for requests (default: {DEFAULT_METHOD}; GET/HEAD/POST)")
    parser.add_argument("--follow-redirects", action="store_true", help="Follow 3xx redirects instead of reporting them (default: no)")
    parser.add_argument("--status", help="Show only these codes (e.g. 200,403 or ranges like 200-299)")
    parser.add_argument("--exclude", help="Exclude codes (e.g. 404,500 or ranges like 500-599)")
    parser.add_argument("--filter-length", help="Hide responses with these body sizes in bytes (e.g. 1234,5678)")
    parser.add_argument("--match-length", help="Show only responses with these body sizes in bytes (e.g. 1234,5678)")
    parser.add_argument("--min-size", help="Hide responses smaller than N bytes (e.g. 100)")
    parser.add_argument("--max-size", help="Hide responses larger than N bytes (e.g. 100000)")
    parser.add_argument("--grep", metavar="PATTERN", help="Tag hits whose first 8 KB of body matches this regex (e.g. 'password|secret')")
    parser.add_argument("--content-type", metavar="PATTERN", help="Show only hits whose Content-Type header matches this regex (e.g. application/json; case-insensitive)")
    parser.add_argument("--exclude-path", action="append", default=None, help="Skip wordlist entries matching this regex (repeatable; matched before -x expansion, e.g. ^assets/)")
    parser.add_argument("--include-path", action="append", default=None, help="Scan only wordlist entries matching this regex (repeatable; allowlist counterpart to --exclude-path, matched before -x expansion, e.g. ^api/)")
    parser.add_argument("--base-path", help="Prepend a path prefix to every entry (e.g. --base-path /api/v1 scans admin as /api/v1/admin; applied after --include-path/--exclude-path, before -x expansion)")
    parser.add_argument("--recurse", metavar="DEPTH", help="Recurse into discovered directories: replay the wordlist under each confirmed directory (trailing-slash hit, 301, or directory listing), up to DEPTH levels deep (e.g. 1; 0 disables)")
    parser.add_argument("-a", "--all", action="store_true", help="Show all status codes (except 404)")
    parser.add_argument("--no-wildcard", action="store_true", help="Disable soft-404 wildcard detection")
    parser.add_argument("--proxy", help="Proxy URL (e.g. http://127.0.0.1:8080)")
    parser.add_argument("-o", "--output", help="Save discovered hits to a file")
    parser.add_argument("--append", action="store_true", help="Append hits to the -o/--output file instead of overwriting it (requires -o)")
    parser.add_argument("--json", metavar="FILE", help="Save a machine-readable JSON report (hits + stats) to a file")
    parser.add_argument("--jsonl", metavar="FILE", help="Save a JSON Lines report (one JSON object per hit) to a file")
    parser.add_argument("--csv", metavar="FILE", help="Save a CSV report (one row per hit) to a file")
    parser.add_argument("--save-bodies", metavar="DIR", help="Save the first 8 KB of each hit's body to files under this directory (mirrored by path, for offline review)")
    parser.add_argument("--show-errors", action="store_true", help="Show failed requests (timeouts, connection errors) with their error detail, counted separately from hits")
    parser.add_argument("--save-headers", action="store_true", help="Save response headers for every displayed hit to .headers files (requires --save-bodies DIR)")
    parser.add_argument("--only-titles", action="store_true", help="Print only the path, status, and page title per hit (compact one-line mode for quick triage)")
    parser.add_argument("--sort", action="store_true", help="Sort hits by path in -o/--json/--jsonl/--csv output instead of completion order (per target)")
    parser.add_argument("--fail-on", help="Exit non-zero when a hit matches these status codes (e.g. 200 or 200,403; ranges like 500-599), so CI pipelines can gate on findings")
    parser.add_argument("--checkpoint", metavar="FILE", help="Write resume checkpoints during the scan (single-target runs)")
    parser.add_argument("--resume", metavar="FILE", help="Resume an interrupted scan from a checkpoint file (single-target)")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    parser.add_argument("-q", "--quiet", action="store_true", help="Minimal output mode")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors in terminal output (banner, hit lines, summary) without suppressing output like -q")
    parser.add_argument("--no-progress", action="store_true", help="Hide the live progress bar but keep hit lines and the final summary (for clean piped logs without -q's silence)")
    parser.add_argument("-h", "--help", action="store_true", help="Show help")
    return parser


def main(argv: list[str] | None = None) -> int:
    global console
    parser = build_parser()

    # Check for help early to skip required validation
    if "-h" in sys.argv or "--help" in sys.argv:
        if "--no-color" in sys.argv:
            set_no_color()
        print_help()
        return 0

    try:
        args = parser.parse_args(argv)
    except SystemExit:
        # If parse fails (missing args), but help wasn't requested,
        # let argparse handle the error message.
        return 2

    if args.no_color:
        # Rebind this module's console (imported by value) so banner,
        # hit lines, and summary print without ANSI colors; setup_logging
        # below picks up the same rebound console from utils.
        console = set_no_color()

    log = setup_logging(args.verbose, args.quiet)

    try:
        if args.url and args.targets:
            raise ValueError("Use either -u/--url or --targets, not both")
        if args.targets:
            base_urls = load_targets(args.targets)
        elif args.url:
            base_urls = [normalize_target(args.url)]
        elif args.resume:
            base_urls = []  # resolved from the checkpoint below
        else:
            raise ValueError("A target is required: use -u/--url or --targets FILE")
        if not base_urls and not args.resume:
            raise ValueError("The targets file contained no valid targets")
        if args.stdin and args.wordlist:
            raise ValueError("Use either --stdin or -w/--wordlist, not both")
        if args.stdin:
            entries = load_stdin_entries()
        elif args.wordlist:
            wordlist_paths = parse_wordlist_args(args.wordlist)
            if wordlist_paths == ["-"]:
                entries = load_stdin_entries()
            else:
                entries = load_wordlist(wordlist_paths)
        else:
            raise ValueError("A wordlist is required: use -w/--wordlist FILE, -w -, or --stdin")
        if not entries:
            raise ValueError("No wordlist entries were loaded.")
        # Include/exclude before any request is sent (and before --resume
        # compares the expanded list against its checkpoint, so a resumed
        # run with the same flags sees the same entries the checkpoint was
        # written for). Matching is against the entry as written, before
        # -x expansion, so ^assets/ also drops that subtree's variants.
        # The include filter runs first, then exclude: the scanned set is
        # (included AND NOT excluded), so --exclude-path can still carve
        # holes out of an --include-path subtree.
        include_patterns = parse_include_paths(args.include_path)
        entries, included_skipped = filter_included_paths(entries, include_patterns)
        if included_skipped and not args.quiet:
            console.print(
                f"[dim]--include-path kept {len(entries)} of "
                f"{len(entries) + included_skipped} wordlist entries.[/dim]"
            )
        exclude_patterns = parse_exclude_paths(args.exclude_path)
        entries, excluded_count = filter_excluded_paths(entries, exclude_patterns)
        if excluded_count and not args.quiet:
            noun = "entry" if excluded_count == 1 else "entries"
            console.print(
                f"[dim]Excluded {excluded_count} wordlist {noun} via --exclude-path.[/dim]"
            )
        if not entries:
            used_filters = " + ".join(
                name
                for name, patterns in (
                    ("--include-path", include_patterns),
                    ("--exclude-path", exclude_patterns),
                )
                if patterns
            )
            raise ValueError(
                f"No wordlist entries remain after {used_filters} filtering."
            )
        # --base-path prefixes every entry after the include/exclude
        # filters (which match the entry as written) and before -x
        # expansion, so extension variants are prefixed too. Applied
        # here — before the --resume comparison below — so a resumed run
        # compares prefixed entries against the checkpoint's prefixed
        # entries, and the wildcard probe (via enumerate_directories)
        # runs under the same prefix.
        base_path = parse_base_path(args.base_path)
        entries = apply_base_path(entries, base_path)
        status_filter = parse_status_codes(args.status)
        exclude_filter = parse_status_codes(args.exclude)
        filter_lengths = parse_filter_lengths(args.filter_length)
        match_lengths = parse_match_lengths(args.match_length)
        min_size = parse_min_size(args.min_size)
        max_size = parse_max_size(args.max_size)
        grep_pattern = parse_grep_pattern(args.grep)
        content_type_pattern = parse_content_type_pattern(args.content_type)
        extensions = parse_extensions(args.extensions)
        if args.delay < 0:
            raise ValueError("--delay must be >= 0")
        if args.append and not args.output:
            raise ValueError("--append requires -o/--output")
        if args.save_headers and not args.save_bodies:
            raise ValueError("--save-headers requires --save-bodies DIR")
        rate_limit = parse_rate_limit(args.rate_limit)
        recurse_depth = parse_recurse_depth(args.recurse)
        retry_on = tuple(parse_status_codes(args.retry_on)) or (429,)
        max_backoff = parse_max_backoff(args.max_backoff)
        fail_on = set(parse_status_codes(args.fail_on))
        user_agent = args.user_agent
        if not user_agent or not user_agent.strip():
            raise ValueError("--user-agent must not be empty")
        method = parse_method(args.method)
        custom_headers = parse_headers(args.header)
        # --cookie pairs combine into one Cookie header, sent with every
        # request like -H headers; an explicit -H Cookie wins, matching
        # the -H-over---user-agent precedence rule.
        cookie_header = build_cookie_header(parse_cookies(args.cookie))
        if cookie_header is not None and not any(
            name.lower() == "cookie" for name in custom_headers
        ):
            custom_headers["Cookie"] = cookie_header
        # --basic-auth sets the Authorization header, sent with every
        # request like -H headers; an explicit -H Authorization wins,
        # matching the -H-over---user-agent precedence rule.
        auth_header = build_basic_auth_header(args.basic_auth)
        if auth_header is not None and not any(
            name.lower() == "authorization" for name in custom_headers
        ):
            custom_headers["Authorization"] = auth_header
        # --host-header sets the Host header, sent with every request
        # like -H headers; an explicit -H Host wins, matching the
        # -H-over---user-agent precedence rule.
        host_header = parse_host_header(args.host_header)
        if host_header is not None and not any(
            name.lower() == "host" for name in custom_headers
        ):
            custom_headers["Host"] = host_header
    except (ValueError, FileNotFoundError) as exc:
        log.error(f"[bold red]✗[/bold red] {str(exc)}")
        return 2

    resume_completed: list[str] = []
    if args.checkpoint and len(base_urls) > 1:
        log.error("[bold red]✗[/bold red] --checkpoint only supports single-target scans, not --targets")
        return 2
    if recurse_depth and (args.checkpoint or args.resume):
        log.error("[bold red]✗[/bold red] --recurse cannot be combined with --checkpoint/--resume")
        return 2
    if args.resume:
        if args.targets:
            log.error("[bold red]✗[/bold red] --resume only supports single-target scans, not --targets")
            return 2
        try:
            checkpoint = load_checkpoint(args.resume)
        except (ValueError, FileNotFoundError) as exc:
            log.error(f"[bold red]✗[/bold red] Cannot resume: {exc}")
            return 2
        if checkpoint["finished"]:
            log.error("[bold red]✗[/bold red] Checkpoint scan already finished — nothing to resume")
            return 2
        checkpoint_target = checkpoint["target"]
        if args.url and normalize_target(args.url) != checkpoint_target:
            log.error("[bold red]✗[/bold red] -u/--url does not match the checkpoint's target")
            return 2
        base_urls = [checkpoint_target]
        # The resumed scan must cover exactly the entries the checkpoint was
        # written for (same wordlist + extensions); anything else means the
        # progress record no longer describes this scan.
        expanded = expand_extensions(entries, extensions)
        if expanded != checkpoint["entries"]:
            log.error("[bold red]✗[/bold red] Wordlist/extensions do not match the checkpoint — cannot resume")
            return 2
        done = set(checkpoint["completed"])
        resume_completed = checkpoint["completed"]
        entries = [entry for entry in expanded if entry not in done]
        extensions = []
        if not entries:
            if not args.quiet:
                console.print("[dim]All checkpoint entries already scanned — nothing to resume.[/dim]")
            return 0
        if not args.quiet:
            console.print(f"[dim]Resuming from checkpoint: {len(done)} of {len(expanded)} entries already done.[/dim]")

    if args.stdin:
        wordlist_label = "stdin"
    elif args.wordlist:
        wordlist_paths = parse_wordlist_args(args.wordlist)
        wordlist_label = (
            "stdin" if wordlist_paths == ["-"] else ", ".join(wordlist_paths)
        )
    else:
        wordlist_label = ""
    if not args.quiet:
        console.print(LOGO)
        console.print()
        if len(base_urls) == 1:
            console.print(f"[dim]Target:[/dim] [bold white]{base_urls[0]}[/bold white] [dim]|[/dim] [dim]Threads:[/dim] [white]{args.threads}[/white] [dim]|[/dim] [dim]Wordlist:[/dim] [white]{wordlist_label}[/white]\n")
        else:
            console.print(f"[dim]Targets:[/dim] [bold white]{len(base_urls)}[/bold white] [dim]from[/dim] [white]{args.targets}[/white] [dim]|[/dim] [dim]Threads:[/dim] [white]{args.threads}[/white] [dim]|[/dim] [dim]Wordlist:[/dim] [white]{wordlist_label}[/white]\n")

    start_time = time.time()

    hits: list = []
    summaries: list = []
    hits_by_target: list[tuple[str, list]] = []

    def record_hit(result) -> None:
        hits.append(result)
        console.print(format_result(result, color=not args.no_color, only_titles=args.only_titles), highlight=False)

    try:
        for index, base_url in enumerate(base_urls, start=1):
            if len(base_urls) > 1 and not args.quiet:
                console.print(f"\n[dim]Target {index}/{len(base_urls)}:[/dim] [bold white]{base_url}[/bold white]\n")
            log.info(f"[bold blue]i[/bold blue] Starting discovery for [white]{len(entries)}[/white] paths...")
            before = len(hits)
            summaries.append(
                asyncio.run(
                    enumerate_directories(
                        base_url=base_url,
                        entries=entries,
                        timeout=max(args.timeout, 0.1),
                        threads=max(args.threads, 1),
                        status_filter=status_filter,
                        exclude_filter=exclude_filter,
                        all_codes=args.all,
                        proxy=args.proxy,
                        max_retries=max(0, args.retries),
                        extensions=extensions,
                        on_result=record_hit,
                        delay=args.delay,
                        user_agent=user_agent,
                        method=method,
                        follow_redirects=args.follow_redirects,
                        detect_wildcards=not args.no_wildcard,
                        custom_headers=custom_headers,
                        filter_lengths=filter_lengths,
                        match_lengths=match_lengths,
                        min_size=min_size,
                        max_size=max_size,
                        grep_pattern=grep_pattern,
                        checkpoint_file=args.checkpoint or args.resume,
                        resume_completed=resume_completed,
                        rate_limit=rate_limit,
                        random_agent=args.random_agent,
                        retry_on=retry_on,
                        show_progress=not args.no_progress,
                        recurse_depth=recurse_depth,
                        base_path=base_path,
                        max_backoff=max_backoff,
                        show_errors=args.show_errors,
                        content_type_pattern=content_type_pattern,
                    )
                )
            )
            hits_by_target.append((base_url, hits[before:]))
    except KeyboardInterrupt:
        console.print(f"\n[bold red][!] Scan interrupted by user. Exiting...[/bold red]")
        checkpoint_path = args.checkpoint or args.resume
        if checkpoint_path:
            # The scan wrote its progress to the checkpoint before dying
            # (see enumerate_directories), so point at the resume command
            # instead of leaving the user to rediscover it.
            console.print(
                f"[dim]Progress saved to {checkpoint_path} — "
                f"resume with --resume {checkpoint_path}[/dim]"
            )
        return 130

    # Body-hash dedupe counts are final only once the scan ends (a
    # duplicate can arrive after its representative was already printed),
    # so refresh the recorded hits from each target's summary before
    # writing -o output or --json: the live terminal lines keep the count
    # they had when printed, the durable outputs carry the final count.
    refreshed_hits_by_target: list[tuple[str, list]] = []
    for (target, target_hits), summary in zip(hits_by_target, summaries):
        counts = summary.duplicate_body_counts
        refreshed_hits_by_target.append(
            (
                target,
                [
                    replace(hit, duplicate_count=counts.get(hit.body_hash, 1))
                    if hit.body_hash is not None
                    else hit
                    for hit in target_hits
                ],
            )
        )
    hits_by_target = refreshed_hits_by_target
    hits = [hit for _, target_hits in hits_by_target for hit in target_hits]

    if args.sort:
        # Sort within each target so multi-target runs keep their
        # per-target groups (and the -o "# Target:" section headers stay
        # aligned); the live terminal lines already printed in completion
        # order and are untouched.
        hits_by_target = [
            (target, sort_hits_by_path(target_hits))
            for target, target_hits in hits_by_target
        ]
        hits = [hit for _, target_hits in hits_by_target for hit in target_hits]

    if args.output:
        try:
            needs_separator = False
            if args.append:
                # Appending to a file whose last line has no trailing
                # newline would glue the first new hit onto that line.
                existing = Path(args.output)
                if existing.is_file() and existing.stat().st_size > 0:
                    needs_separator = existing.read_bytes()[-1:] != b"\n"
            with open(args.output, "a" if args.append else "w", encoding="utf-8") as handle:
                if needs_separator:
                    handle.write("\n")
                for base_url, target_hits in hits_by_target:
                    if len(base_urls) > 1:
                        handle.write(f"# Target: {base_url}\n")
                    if target_hits:
                        handle.write(render_plain_results(target_hits, only_titles=args.only_titles))
                        handle.write("\n")
                    if len(base_urls) > 1:
                        handle.write("\n")
        except OSError as exc:
            log.error(f"[bold red]✗[/bold red] Could not write output file: {exc}")
            return 2
        if not args.quiet:
            verb = "Appended" if args.append else "Saved"
            console.print(f"[dim]{verb} {len(hits)} hit(s) to {args.output}[/dim]")

    duration = time.time() - start_time

    if args.json:
        try:
            with open(args.json, "w", encoding="utf-8") as handle:
                handle.write(render_json_report(hits_by_target, summaries, duration))
                handle.write("\n")
        except OSError as exc:
            log.error(f"[bold red]✗[/bold red] Could not write JSON report: {exc}")
            return 2
        if not args.quiet:
            console.print(f"[dim]Saved JSON report to {args.json}[/dim]")

    if args.csv:
        try:
            with open(args.csv, "w", encoding="utf-8", newline="") as handle:
                handle.write(render_csv_report(hits_by_target))
        except OSError as exc:
            log.error(f"[bold red]✗[/bold red] Could not write CSV report: {exc}")
            return 2
        if not args.quiet:
            console.print(f"[dim]Saved CSV report to {args.csv}[/dim]")

    if args.jsonl:
        try:
            with open(args.jsonl, "w", encoding="utf-8") as handle:
                handle.write(render_jsonl_report(hits_by_target))
        except OSError as exc:
            log.error(f"[bold red]✗[/bold red] Could not write JSONL report: {exc}")
            return 2
        if not args.quiet:
            console.print(f"[dim]Saved JSONL report to {args.jsonl}[/dim]")

    if args.save_bodies:
        # Saved after the other durable outputs (and after --sort), so
        # the bodies land in the same order the reports were written in.
        # Runs before the --fail-on gate below, like every other output.
        try:
            saved = save_bodies(hits, args.save_bodies)
        except OSError as exc:
            log.error(f"[bold red]✗[/bold red] Could not save bodies: {exc}")
            return 2
        if not args.quiet:
            console.print(f"[dim]Saved {saved} body snippet(s) to {args.save_bodies}[/dim]")
        if args.save_headers:
            # Headers land next to their bodies, in the same directory.
            try:
                saved_headers = save_headers(hits, args.save_bodies)
            except OSError as exc:
                log.error(f"[bold red]✗[/bold red] Could not save headers: {exc}")
                return 2
            if not args.quiet:
                console.print(f"[dim]Saved {saved_headers} header file(s) to {args.save_bodies}[/dim]")

    if not args.quiet:
        total_hits = sum(summary.hits for summary in summaries)
        total_filtered = sum(summary.wildcard_filtered for summary in summaries)
        total_listings = sum(summary.directory_listings for summary in summaries)
        total_errors = sum(summary.errors for summary in summaries)
        total_completed = sum(summary.completed for summary in summaries)
        total_scanned = sum(summary.total for summary in summaries)
        filtered_note = (
            f" ({total_filtered} hidden by wildcard filter)"
            if total_filtered
            else ""
        )
        listing_note = (
            f" ({total_listings} directory listing(s) flagged)"
            if total_listings
            else ""
        )
        total_status_counts: dict[int, int] = {}
        for summary in summaries:
            for code, count in summary.status_counts.items():
                total_status_counts[code] = (
                    total_status_counts.get(code, 0) + count
                )
        breakdown = format_status_breakdown(total_status_counts)
        status_note = f" (by status: {breakdown})" if breakdown else ""
        total_dupes = sum(summary.duplicate_bodies_collapsed for summary in summaries)
        duplicate_note = (
            f" ({total_dupes} duplicate body(s) collapsed)"
            if total_dupes
            else ""
        )
        total_recursed = sum(summary.recursed_directories for summary in summaries)
        recurse_note = (
            f" ({total_recursed} director{'y' if total_recursed == 1 else 'ies'} recursed into)"
            if total_recursed
            else ""
        )
        error_note = (
            f" ({total_errors} request error(s))"
            if total_errors
            else ""
        )
        if len(base_urls) > 1:
            console.print(f"\n[dim]Finished in {duration:.2f}s. Total hits across {len(base_urls)} targets: {total_hits}{filtered_note}{listing_note}{status_note}{duplicate_note}{recurse_note}{error_note}[/dim]")
        else:
            console.print(f"\n[dim]Finished in {duration:.2f}s. Total hits: {total_hits}{filtered_note}{listing_note}{status_note}{duplicate_note}{recurse_note}{error_note}[/dim]")
        latency_summary = render_latency_summary(hits)
        if latency_summary:
            console.print(f"[dim]Latency: {latency_summary}[/dim]")
        tech_summary = format_tech_headers_summary(_aggregate_tech_headers(summaries))
        if tech_summary:
            console.print(f"[dim]Tech headers: {tech_summary}[/dim]")
        console.print(f"[dim]Progress: {total_completed} / {total_scanned} (100.00%)[/dim]")

    if fail_on:
        # CI gate: any displayed hit whose status is in --fail-on fails
        # the run. Checked after every output is written, so the reports
        # still land even when the exit code is 1; the code, not the
        # message, is the signal, so it fires in quiet mode too.
        matched = [hit for hit in hits if hit.status_code in fail_on]
        if matched:
            matched_codes = ", ".join(
                str(code)
                for code in sorted({hit.status_code for hit in matched})
            )
            noun = "hit" if len(matched) == 1 else "hits"
            if not args.quiet:
                console.print(
                    f"[bold red][!] {len(matched)} {noun} matched --fail-on "
                    f"({matched_codes}). Exiting 1.[/bold red]"
                )
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
