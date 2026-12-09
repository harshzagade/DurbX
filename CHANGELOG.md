# Changelog

All notable changes to DurbX are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

### Added
- `--only-titles`: print only the path, status, and page title per hit (compact one-line mode) in terminal and `-o` output, for quick triage of large scans; `--json`/`--jsonl`/`--csv` are unchanged (they already carry `page_title`). 7 new unit tests.
- `--content-type PATTERN`: show only hits whose `Content-Type` response header matches a regex (e.g. `application/json`, case-insensitive), for zeroing in on API surface; the media type is captured on `FetchOutcome`/`ScanResult` and carried as `content_type` in `--json`/`--jsonl`/`--csv` output, and hits with no `Content-Type` header never match. 7 new unit tests.
- `--save-headers`: save each displayed hit's response headers to a `.headers` file under the `--save-bodies DIR` directory (e.g. `/admin/login.php` -> `DIR/admin/login.php.headers`, a trailing-slash path -> `index.html.headers` inside it), for offline inspection of server, authentication, cache, CORS and other response headers without re-scanning the target. `fetch_with_retry()` in `enumerator.py` captures the final response's headers as a plain dict for every HTTP status, carried on `FetchOutcome` / `ScanResult` as `headers`; repeated header names collapse to a single value. `save_headers()` in `formatter.py` reuses `body_filename()` for mirrored path mapping and writes one `Name: value` line per header in captured order, with a trailing newline. Headers are saved for every displayed response, including redirects and other hits without body snippets; failed requests carrying no headers are skipped silently. The shared filename collision helper preserves existing body filenames and adds `__2`/`__3` suffixes before `.headers`, reserving body filenames so header output cannot overwrite them. Requires `--save-bodies DIR`; missing dependency or unwritable output fails fast with exit 2. Header files are written before the `--fail-on` gate, like the other durable outputs. 12 new unit tests.
- `--show-errors`: display failed requests (connection errors and timeouts) instead of silently dropping them, using the existing `ScanResult.reason` to carry the error detail and a `-` status code in terminal and plain-text output. The flag is threaded through `enumerate_directories()` in `enumerator.py`, where failed requests are reported through the existing `on_result` callback and counted separately in `ScanSummary.errors`, without entering HTTP hit counts, status breakdowns, duplicate-body counts or technology headers. `format_result()` / `plain_result_line()` in `formatter.py` include the error reason without changing normal hit output; failed rows also reach `-o`, `--json`, `--jsonl` and `--csv` through the existing output pipeline. `cli.py` adds a request-error count to the final summary when non-zero. Errors never match `--fail-on` and cannot trigger wildcard filtering or directory recursion. Off by default, preserving existing scan behaviour. 12 new unit tests.
- `--save-bodies DIR`: save the first 8 KB of each displayed hit's body to a
  file mirrored by its path under DIR (e.g. `/admin/login.php` ->
  `DIR/admin/login.php`, a trailing-slash path -> `index.html` inside it),
  for offline review after the scan. The snippet is the same decoded 8 KB
  window the hash/title/grep checks already read, carried on `FetchOutcome`
  / `ScanResult` as `body_snippet`, so no second fetch is needed;
  `body_filename()` / `save_bodies()` in `formatter.py` handle the
  path mapping (traversal-safe, collisions get `__2`/`__3` suffixes) and
  the writing (unwritable directory fails fast with exit 2, like the
  other durable outputs). 10 new unit tests.
- `-w/--wordlist` now accepts multiple files: repeat the flag (`-w words1.txt -w words2.txt`)
  or give a comma-separated list in one value (`-w words1.txt,words2.txt`); all files are
  loaded in order and merged with first-occurrence-wins deduplication across files, so split
  wordlists combine without a manual `cat`. `parse_wordlist_args()` in `enumerator.py`
  flattens and validates the values; `"-"` (stdin) may still appear but only alone — mixing
  it with real files fails fast at startup. The banner label shows all file names joined
  by `", "` for multi-file runs. 25 new unit tests.
- `--max-backoff SECONDS`: cap the retry backoff sleep (default 60s, the
  previous hardcoded clamp), so a long `Retry-After` value or a deep
  retry chain cannot stall a scan. `parse_max_backoff()` fails fast with
  exit 2 on non-positive, non-numeric, or non-finite values; the cap is
  threaded through `parse_retry_after()`, `retry_delay()`,
  `fetch_with_retry()`, the soft-404 wildcard probe, and
  `enumerate_directories()`. 9 new unit tests.
- `--host-header HOST`: override the `Host` header sent with every
  request (e.g. `--host-header vhost.example.com`, optional `:port`),
  for vhost scanning behind shared IPs or load balancers — the request
  still goes to the target URL's host, only the header changes, and the
  soft-404 probe carries it too since it shares the session. Passed to
  aiohttp with `skip_auto_headers={"HOST"}` so the override is actually
  sent instead of being silently replaced by the URL's host; an
  explicit `-H Host` still wins, matching the `-H`-over-convenience-flag
  rule, and `-H Host` now gets the same treatment. `parse_host_header()`
  fails fast with exit 2 on empty values, whitespace, or `/`/`?`/`#`.
  11 new unit tests.
- `--base-path PREFIX`: prepend a path prefix to every entry (e.g.
  `--base-path /api/v1` scans `admin` as `/api/v1/admin`) without
  editing the wordlist. Applied after `--include-path`/`--exclude-path`
  (which match the entry as written) and before `-x` expansion, so
  extension variants are prefixed too; the soft-404 wildcard probe also
  runs under the prefix, so the fingerprint describes the scanned
  namespace. Resumed runs need the same `--base-path`, since checkpoints
  store prefixed entries. `parse_base_path()` fails fast with exit 2 on
  empty values, whitespace inside the prefix, or `?`/`#`. 16 new unit
  tests.
- `--include-path REGEX`: allowlist counterpart to `--exclude-path` — only
  wordlist entries matching the regex are scanned, for scoping a run to
  one subtree (e.g. `--include-path '^api/'`). `parse_include_paths()` /
  `filter_included_paths()` mirror the exclude helpers (matched against
  the entry as written, before `-x` expansion; empty or uncompilable
  patterns fail fast with exit 2); the include filter runs first, then
  exclude, so the scanned set is (included AND NOT excluded). 11 new unit
  tests.
- `--recurse DEPTH`: replay the wordlist under each discovered directory,
  up to DEPTH levels deep, so nested paths are found in one run. A hit
  counts as a directory when it is a trailing-slash path, a 301/302/307/308
  (to a trailing-slash target, same-origin only), or a 200 directory
  listing; unconfirmed statuses (e.g. 403 on a slash path) never recurse.
  Already-scanned entries are never re-queued, so looping directory trees
  cannot spin forever. The final summary reports how many directories were
  recursed into, and `--json` stats carry `recursed_directories`. Recursion
  is independent of the display filters, so a 301 to `/admin/` still
  recurses even when the status filter hides 301s. Incompatible with
  `--checkpoint`/`--resume` (fail fast with exit 2); `parse_recurse_depth()`
  fails fast with exit 2 on non-integer or negative values. 15 new unit
  tests.
- `--grep PATTERN`: search the first 8 KB of each hit's 200 body (the
  window already read for listing/hash/title checks) for a regex and tag
  matching hits as `(grep: <pattern>)` in terminal, `-o`, and
  `--json`/`--jsonl`/`--csv` output (`grep_match` + `grep_pattern` per
  hit), so interesting strings surface without a second fetch.
  Tagging only, never a filter — a non-matching hit still shows.
  `parse_grep_pattern()` fails fast with exit 2 on an invalid regex;
  matching is case-sensitive unless the pattern uses `(?i)`. 8 new unit
  tests.
- `--max-size N`: hide responses larger than N bytes, the large-response
  counterpart to `--min-size` for cutting big-file noise (e.g. huge JS
  bundles). `parse_max_size()` fails fast with exit 2 on non-integer or
  negative values; the gate is checked before the `--all` default rule
  and combined (AND) with the other size filters, and the boundary is
  inclusive (a body of exactly N bytes still shows). 7 new unit tests.
- `--min-size N`: hide responses smaller than N bytes, the small-response
  counterpart to `--filter-length`/`--match-length` for cutting empty-page
  noise. `parse_min_size()` fails fast with exit 2 on non-integer or
  negative values; the gate is checked before the `--all` default rule
  and combined (AND) with the other size filters. 7 new unit tests.
- Checkpoint on Ctrl-C: interrupting a scan now writes the checkpoint file
  before exiting (exit 130), so progress since the last periodic write is
  kept and `--resume` picks the scan back up exactly where it stopped
  instead of re-scanning; the CLI prints the resume command on interrupt.
  A scan that was already fully scanned when the interrupt landed is marked
  finished. 3 new unit tests.
- Wildcard probe twice: `detect_wildcard()` now probes two independent
  random nonexistent paths and activates the soft-404 filter only when
  both agree on status + body size, so a one-off anycast fluke cannot
  hide real hits for the whole scan. Either probe 404ing, failing, or
  disagreeing fails open (no filter). 5 new unit tests.
- `--basic-auth USER:PASS`: convenience flag to scan behind HTTP Basic
  auth instead of hand-writing `-H 'Authorization: Basic ...'`.
  `build_basic_auth_header()` base64-encodes the credentials (RFC 7617;
  split on the first `:`, so passwords may contain `:`; empty passwords
  allowed) and fails fast with exit 2 on a missing `:` or an empty user;
  an explicit `-H Authorization` still wins. 10 new unit tests.
- `--cookie NAME=VALUE`: convenience flag (repeatable) to send a session
  cookie with every request instead of hand-writing `-H 'Cookie: ...'`.
  `parse_cookies()` validates names (RFC 9110 token) and values (no `;`,
  `,`, `"`, whitespace, or control characters; empty values allowed) and
  fails fast with exit 2; `build_cookie_header()` combines pairs into one
  `Cookie` header, and an explicit `-H Cookie` still wins. 13 new unit
  tests.
- `--no-progress`: hide the live `\r` progress bar while keeping hit lines
  and the final summary, for clean piped logs without `-q`'s silence.
  `enumerate_directories()` takes a `show_progress` flag (default `True`);
  with it off, neither the bar nor the line-clear before each hit line is
  printed. 5 new unit tests.
- `--fail-on CODES`: exit 1 when a displayed hit matches the given status
  codes (lists and ranges like `500-599` accepted via the existing
  status-code grammar; bad codes fail fast with exit 2), so CI pipelines
  can gate on findings. All outputs are written before the exit code is
  returned, and the gate fires in quiet mode too. 5 new unit tests.
- Page-title capture: `extract_page_title()` in enumerator.py reads the
  `<title>` from the same first-8KB 200-body snippet that feeds the
  directory-listing and body-hash checks (no second fetch); shown as
  `(title: ...)` in terminal and `-o` output (cut to 60 chars) and
  carried as `page_title` in `--json`/`--jsonl`/`--csv` output.
  6 new unit tests.
- `--sort`: sort hits by path (case-insensitive, per target) in `-o`/`--json`/
  `--jsonl`/`--csv` output instead of worker completion order, so repeated
  runs diff cleanly. `sort_hits_by_path()` in formatter.py; the live
  terminal lines still print in completion order. 8 new unit tests.
- `--jsonl FILE`: JSON Lines report (one JSON object per hit) alongside
  `--json`, for streaming pipelines. `render_jsonl_report()` in formatter.py
  shares the per-hit dict with the JSON report via `_hit_to_dict()`, so both
  outputs always carry the same fields; no `stats` block. An unwritable
  path fails fast with exit 2. 7 new unit tests.
- `--no-color`: disable ANSI colors in terminal output (banner, hit lines,
  summary) without suppressing any output the way `-q` does, for clean
  piped logs. `format_result()` / `render_results()` take a `color=False`
  flag (the plain line is byte-identical to the `-o` output), and
  `utils.set_no_color()` swaps the shared rich console for a no-color one
  (also honored by `--help`). 9 new unit tests; the conftest rich stub
  Console now accepts constructor kwargs and records `no_color`.
- `--retry-on CODES`: retry 500/502/503 (or user-given codes, ranges like
  `500-599` accepted) with the same exponential backoff and `Retry-After`
  handling as 429, instead of only retrying 429. `fetch_with_retry()` takes
  a `retry_on` tuple (default `(429,)`), threaded through
  `detect_wildcard()` and `enumerate_directories()`; the CLI parses it with
  the existing status-code list grammar (bad codes fail fast with exit 2).
  10 new unit tests.
- `--csv FILE`: CSV report (one row per hit) alongside `--json`, for
  spreadsheet pipelines. `render_csv_report()` in formatter.py carries the
  same per-hit fields as the JSON report (target, path, URL, status, reason,
  size, attempts, directory listing, redirect target, duplicate count,
  latency); the `csv` module quotes fields containing commas, quotes, or
  newlines so they round-trip exactly, and the header row is always written
  even with no hits. An unwritable path fails fast with exit 2.
  6 new unit tests.
- `--exclude-path REGEX`: repeatable flag to skip wordlist entries matching a
  regex before any request is sent, for cutting noisy subtrees (e.g.
  `--exclude-path '^assets/'`). Matching is against the entry as written in
  the wordlist, before `-x` extension expansion, so one pattern drops the
  whole subtree including its variants; the skipped count is reported
  (`Excluded N wordlist entries via --exclude-path.`). `parse_exclude_paths()`
  / `filter_excluded_paths()` in enumerator.py; empty or uncompilable
  patterns fail fast with exit 2, and excluding every entry fails fast too.
  7 new unit tests.
- Tech-header summary: `Server` and `X-Powered-By` values seen across
  displayed hits are counted per value and reported in the final summary
  (`Tech headers: Server: nginx/1.18 (2), Apache (1); X-Powered-By:
  PHP/8.1 (1)`), and carried as `stats.tech_headers` in `--json`
  reports. Only rows that pass the display filters are counted, so
  filtered-out responses never contribute. 6 new unit tests.
- Body-hash dedupe: 200 responses whose first 8 KB hash identically
  (SHA-256, computed from the same single read that feeds directory-listing
  detection) collapse into one representative row with an
  `(xN identical bodies)` count in terminal and `-o` output, a
  `duplicate_count` field on `--json` hits, and a
  `duplicate_bodies_collapsed` stats count plus a
  `(N duplicate body(s) collapsed)` note in the final summary — for
  template-duplicate pages the wildcard filter cannot catch (same size is
  not required, same first-8KB hash is). Only displayed 200 hits seed the
  map; non-200s, hashless bodies (empty bodies, HEAD responses, responses
  without a body reader) are never collapsed, and bodies differing only
  past 8 KB still collapse (documented). 8 new unit tests.
- Per-status breakdown in the final summary: hit counts per status code
  (`by status: 200: 3, 403: 1`) instead of only a total, aggregated
  across targets for multi-target runs; `--json` reports carry the same
  breakdown as `stats.status_counts`. Only displayed hits are counted —
  wildcard-filtered rows and failed requests never appear. 6 new unit
  tests.
- Request latency: every hit records its wall-clock request time in
  milliseconds (retries and their backoff included); the final summary
  prints the average plus the 3 slowest hits, and `--json` reports carry
  `avg_latency_ms`, `slowest_hits`, and per-hit `latency_ms`. Hits built
  without a measurement (e.g. older code paths) report `null` and are
  excluded from the averages. 6 new unit tests (one existing exact-dict
  JSON test updated for the new hit field).
- Redirect-target capture: 3xx hits now record the response's `Location`
  header, so terminal/`-o` output shows `-> <destination>` instead of
  repeating the requested URL (which said nothing about where the
  redirect goes); other 3xx codes (303/307/308) gain the suffix too, and
  `--json` hits carry a `redirect_target` field (null when absent).
  Hits without a captured target keep the old `-> <url>` suffix.
  6 new unit tests.
- `--random-agent`: rotate the User-Agent per scan request from a small
  built-in list of common browser agents (Chrome/Firefox/Safari/Edge on
  Windows, macOS, and Linux), round-robin so scans stay reproducible.
  Overrides `--user-agent` for scan requests; an explicit `-H User-Agent`
  header still wins (existing precedence), and the soft-404 probe keeps
  the session agent. 7 new unit tests.
- Directory-listing detection: 200 responses whose first 8 KB look like a
  server autoindex page (`<title>`/`<h1>` "Index of /..." markers, as used
  by Apache/nginx/lighttpd) are flagged `(directory listing)` in terminal
  and `-o` output, carried as `directory_listing` in `--json` hits and a
  `directory_listings` stats count, and tallied in the final summary.
  Detection reads only the first 8 KB, is off for the wildcard probe, and
  fails open when a response exposes no body reader. 6 new unit tests.
- `--append` for `-o/--output`: append hits to the output file instead of
  overwriting it, for accumulating results across multiple runs.
  `--append` without `-o` fails fast with exit 2, and appending to a file
  whose last line has no trailing newline inserts a separator first so
  the first new hit never glues onto the previous line. 5 new unit tests.
- Retry attempts recorded on `ScanResult`: `fetch_with_retry()` already
  counted attempts, but `scan()` dropped them — hits now carry
  `attempts` (default 1, so existing constructions are unaffected) and
  hits that needed 429 retries show `(retried N)` in terminal output,
  `-o` plain output, and the `--json` report (`attempts` field), so
  rate-limit pressure is visible instead of silent. 4 new unit tests.
- Status-code ranges in `--status`/`--exclude`: `parse_status_codes()`
  now accepts inclusive ranges alongside single codes
  (e.g. `--status 200,301,500-599`), expanded in order and deduplicated;
  malformed tokens, reversed ranges, and endpoints outside 100-599 fail
  fast with exit 2. 7 new unit tests.
- HTTP-date form of `Retry-After`: `parse_retry_after()` now honors RFC 9110
  HTTP-dates alongside delta-seconds (converted to seconds-from-now, past
  dates retry immediately, still clamped to the 60s maximum); previously
  the date form was ignored and fell back to exponential backoff.
  The old test asserting the date form returned `None` was updated, and
  2 new tests cover parsing plus an end-to-end 429 retry.
- `--rate-limit RPS`: global requests-per-second throttle via a token bucket
  shared across all workers (`RateLimiter` in enumerator.py; bucket holds one
  second's worth of tokens, refills continuously). Complements the per-worker
  `--delay` pause for targets with strict global rate limits; non-positive
  values fail fast with exit 2. 6 new unit tests.
- `--stdin` path input: read candidate paths from stdin instead of a wordlist
  file, so DurbX pipes cleanly from other recon tools
  (`other-tool | durbx -u example.com --stdin`); `-w -` is an alias for the
  same source. Shared `parse_wordlist_lines()` normalization means stdin and
  file inputs behave identically (blanks, `#` comments, duplicates dropped);
  `-w/--wordlist` is no longer argparse-required, and `--stdin` combined with
  a real `-w` file fails fast with exit 2. 9 new unit tests.
- `--match-length N`: inverse of `--filter-length` — show ONLY responses whose
  body size equals N (comma-separated for several sizes), for zeroing in on a
  known interesting size. `parse_match_lengths()` shares the size-list grammar
  and fail-fast validation of `parse_filter_lengths()`; the allowlist is
  checked before the `--all` default rule and combined (AND) with the status
  filters and `--filter-length`; threaded through `enumerate_directories()`
  and `render_results()`. 8 new unit tests.
- `--checkpoint FILE` + `--resume FILE`: resume support for interrupted
  scans (single-target only). `--checkpoint` writes progress checkpoints
  (target, full expanded entry list, completed entries, finished flag) at scan
  start, at most every 10s during the scan, and at completion — via a temp
  file + rename so a kill can never leave a corrupt checkpoint, and a failed
  write warns once without killing the scan. `--resume` continues where the
  scan stopped: already-scanned entries are skipped, scan stats count the
  whole original scan, and progress is written back to the checkpoint file.
  `--resume` fails fast (exit 2) on a missing/corrupt checkpoint, a
  finished scan, a `-u` target or wordlist/extensions that no longer match
  the checkpoint, and on combination with `--targets` (ditto `--checkpoint`).
  `write_checkpoint()`/`load_checkpoint()` in enumerator.py with versioned
  payload validation. 10 new unit tests.
- `--json FILE`: machine-readable final report for pipelines — writes a JSON
  document with a `stats` block (targets, completed/total counts, hit count,
  wildcard-filtered count, duration) plus every hit (target, path, URL, status
  code, reason, size). Works with single-target and `--targets` multi-target
  runs; an unwritable path fails fast with exit 2.
  4 new unit tests.
- `--targets FILE`: scan multiple base URLs from a file, one per line (use
  instead of `-u/--url`, which is no longer required; the two are mutually
  exclusive). Blank lines and `#` comments are skipped, targets are normalized
  (`example.com` -> `https://example.com`) and deduped; each target is scanned
  sequentially with its own wildcard probe and per-target progress, and `-o`
  output groups hits under `# Target: <url>` section headers. A missing file,
  an empty file, or an invalid line all fail fast with exit 2.
  7 new unit tests.
- `--filter-length N`: hide responses whose body size equals N (gobuster-style),
  for cutting through identical-size noise. Comma-separated for several sizes
  (`--filter-length 1234,5678`); `parse_filter_lengths()` fails fast with exit
  2 on non-integer or negative values; the filter is checked before the `--all`
  default rule so an explicit user filter always wins; `render_results()` also
  honors it. 7 new unit tests.
- `-m/--method METHOD`: choose the HTTP request method instead of hard-coded
  GET — one of `GET` (default), `HEAD`, `POST`. `fetch_with_retry()` now
  dispatches via `session.request(method, ...)`, and `parse_method()`
  normalizes case and fails fast with exit 2 on unknown verbs.
  6 new unit tests.
- `--follow-redirects`: follow 3xx redirects instead of the hard-coded
  `allow_redirects=False`. `enumerate_directories(follow_redirects=...)`
  threads the policy through `fetch_with_retry()` and `detect_wildcard()`
  so the soft-404 fingerprint matches what the scan actually sees.
  3 new unit tests.
### Fixed
- TTY color bug: on color terminals, scan result lines rendered mangled
  output like literal `ESC[1m[ESC[0m32m` because rich's `ReprHighlighter`
  was splitting colorama's ANSI escapes when highlighting numbers inside
  them. The result-line `console.print()` in `cli.py` now passes
  `highlight=False`; output renders as clean colorama colors again.

### Added
- `-H/--header` repeatable flag: send custom HTTP headers (auth cookies,
  tokens) with every request. `parse_headers()` validates the `Name: value`
  form (RFC 9110 token names; values may contain colons) and fails fast
  with exit 2 on malformed input; headers merge into the session and take
  precedence over `--user-agent` (curl parity). 12 new unit tests.
- Wildcard/soft-404 detection: before the scan, a random unguessable path
  (`durbx-wildcard-<hex>`) is probed and its (status, body size) recorded as
  a fingerprint; scan results indistinguishable from it are auto-filtered as
  wildcard noise and counted in the summary
  (`(N hidden by wildcard filter)`). Enabled by default; `--no-wildcard`
  disables it. Probe failure fails open (no filtering). `WildcardFingerprint`
  / `detect_wildcard()` / `is_wildcard_match()` in `enumerator.py`,
  `ScanSummary` gains `wildcard_filtered` + `fingerprint`; 10 new unit tests.
- `--delay SECONDS`: per-worker pause between requests for stealthy scans
  against rate-limited targets (default 0; negative values fail fast with
  exit 2). 4 new unit tests (CLI parsing, negative-value rejection,
  recorded inter-request sleeps, zero-delay no-op).
- `--user-agent UA`: override the hard-coded `DurbX/0.1` User-Agent header
  (empty values fail fast with exit 2). 4 new unit tests (CLI parsing,
  empty-value rejection, default and custom header wiring).
- `-o/--output FILE`: save discovered hits to a file as plain uncolored lines
  (path, code, size, redirect target). Write errors exit 2 instead of
  crashing mid-run. `plain_result_line()` / `render_plain_results()` in
  `formatter.py`, 5 new unit tests.
- `-x/--extensions` flag: probe file extensions for every wordlist entry
  (e.g. `-x php,html` requests `/admin`, `/admin.php`, `/admin.html`).
  Bare entries come first, directory guesses (`trailing/`) get no extension
  variants, duplicates are dropped, and malformed tokens (empty, containing
  `/` or whitespace) fail fast. `parse_extensions()` / `expand_extensions()`
  in `enumerator.py`, plus 7 new unit tests.
- Backoff + retry on HTTP 429 responses: new `--retries` flag (default 3;
  `0` disables). Requests that hit rate limiting are retried with
  exponential backoff (1s, 2s, 4s, ...) unless the server's `Retry-After`
  header names a delay (clamped to 60s, HTTP-date form ignored).
  `FetchOutcome` / `fetch_with_retry()` in `enumerator.py`, plus 11 new
  unit tests (backoff, Retry-After parsing, retry-then-succeed, give-up
  after max retries, zero-retries disabled, error propagation).
- `assets/screenshots/`: real terminal captures — `01-help.png` (help screen)
  and `02-live-scan.png` (scan against a local `http.server` test instance).
  Both were recorded from actual runs, not mockups.
- `CHANGELOG.md` to track release history.

### Changed
- README rewritten around verified facts only: every usage example was checked
  against `durbx --help`, and the sample output is a real localhost run.
- Removed unverified benchmark claims (third-party tool timing comparisons).
- Feature list corrected to match the code (e.g. graceful per-request error
  handling instead of "automatic retry logic").

## [0.1.0] - 2026-06-01

### Added
- Initial professional release: async directory/file discovery over `aiohttp`.
- CLI: `-u/--url`, `-w/--wordlist`, `-t/--threads` (default 50),
  `-a/--all`, `--status`, `--exclude`, `--timeout` (default 3.0s),
  `--proxy`, `-v/--verbose`, `-q/--quiet`.
- Status-code filtering: show only `200` by default, `--all` shows everything
  except 404, `--status` allowlist / `--exclude` denylist.
- Bounded `TCPConnector` worker pool with 300s DNS cache.
- Live progress bar with ETA, color-coded results, ASCII banner branding.
- Wordlist handling: whitespace/leading-slash stripping, dedup, `#` comments.
- URL normalization (`example.com` → `https://example.com`).
- Unit test suite (`tests/test_core.py`): URL normalization, wordlist parsing,
  status-code parsing, filtering, formatting, CLI flags.
- `TESTING_NOTES.md` with manual localhost test procedure.

### Fixed
- `--all` flag hanging: `should_show_result()` was missing the `all_codes`
  parameter (`ee4c627`).

[Unreleased]: https://github.com/harshzagade/DurbX/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/harshzagade/DurbX/releases/tag/v0.1.0
