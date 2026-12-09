from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from colorama import Fore, Style, init

from .enumerator import ScanResult, ScanSummary, should_show_result


init(autoreset=True)


def is_discovered(result: ScanResult) -> bool:
    return result.status_code is not None and 200 <= result.status_code < 400


def _color_for_status(status_code: int | None) -> str:
    if status_code == 200:
        return Fore.GREEN
    if status_code == 403:
        return Fore.YELLOW
    if status_code in {301, 302}:
        return Fore.MAGENTA
    if status_code is None:
        return Fore.RED
    return Fore.CYAN


def _retry_note(result: ScanResult) -> str:
    """`` (retried N)`` suffix for hits that needed 429 retries.

    ``attempts`` counts every request (first try + retries), so the
    number of retries is ``attempts - 1``; a single-attempt hit gets no
    note, keeping normal output byte-identical to before.
    """
    if result.attempts > 1:
        return f" (retried {result.attempts - 1})"
    return ""


def _listing_note(result: ScanResult) -> str:
    """`` (directory listing)`` suffix for hits whose 200 body looks like
    a server autoindex page; unflagged hits render exactly as before."""
    if result.is_directory_listing:
        return " (directory listing)"
    return ""


def _duplicate_note(result: ScanResult) -> str:
    """`` (xN identical bodies)`` suffix for a representative row that
    absorbed N-1 duplicate-body rows; a lone row renders exactly as
    before (duplicate_count defaults to 1)."""
    if result.duplicate_count > 1:
        return f" (x{result.duplicate_count} identical bodies)"
    return ""


_TITLE_MAX_LEN = 60


def _title_note(result: ScanResult) -> str:
    """`` (title: ...)`` suffix for hits whose 200 body carried a
    ``<title>``; hits without one render exactly as before. Long titles
    are cut to 60 characters with an ellipsis so one noisy page cannot
    stretch the hit line across the terminal."""
    if not result.page_title:
        return ""
    title = result.page_title
    if len(title) > _TITLE_MAX_LEN:
        title = title[:_TITLE_MAX_LEN] + "..."
    return f" (title: {title})"


def _grep_note(result: ScanResult) -> str:
    """`` (grep: <pattern>)`` suffix for hits whose 200 body matched the
    ``--grep`` pattern; non-matching hits render exactly as before.
    The pattern is cut to 60 characters like titles, so a long regex
    cannot stretch the hit line across the terminal."""
    if not result.grep_match or not result.grep_pattern:
        return ""
    pattern = result.grep_pattern
    if len(pattern) > _TITLE_MAX_LEN:
        pattern = pattern[:_TITLE_MAX_LEN] + "..."
    return f" (grep: {pattern})"


def _url_suffix(result: ScanResult) -> str:
    """`` -> <destination>`` suffix for hits that carry a URL worth showing.

    A 3xx hit with a captured ``Location`` header points at its redirect
    target — previously the suffix just repeated the requested URL, which
    said nothing about where the redirect goes. Without a captured target
    (or for 200s), the suffix falls back to the requested URL as before,
    and other statuses get no suffix.
    """
    if (
        result.status_code is not None
        and 300 <= result.status_code < 400
        and result.redirect_target
    ):
        return f" -> {result.redirect_target}"
    if result.status_code in {200, 301, 302}:
        return f" -> {result.url}"
    return ""


def format_title_line(result: ScanResult) -> str:
    """Compact one-line hit: path, status, and page title only.

    ``--only-titles`` triage mode drops the size, the suffix notes, and
    the URL, so a big scan reads as one short line per page. A hit
    without a title renders as path + status only (trailing spaces
    stripped, so the line never dangles); a failed request still shows
    its error reason, since a bare ``-`` says nothing.
    """
    status = str(result.status_code) if result.status_code is not None else "-"
    title = result.page_title or ""
    line = f"{result.path:<20} {status:<5} {title}"
    if result.status_code is None and result.reason:
        line += f" ({result.reason})"
    return line.rstrip()


def format_result(result: ScanResult, *, color: bool = True, only_titles: bool = False) -> str:
    """One color-coded hit line for the terminal.

    ``color=False`` (``--no-color``) returns the same text with no ANSI
    escapes, so piped logs stay clean without suppressing the hit the
    way ``-q`` does. The plain line is identical to
    :func:`plain_result_line`, which the ``-o`` output already uses.
    ``only_titles=True`` (``--only-titles``) renders the compact
    title-only line instead.
    """
    line = plain_result_line(result, only_titles=only_titles)
    if not color:
        return line
    return _color_for_status(result.status_code) + line + Style.RESET_ALL


def plain_result_line(result: ScanResult, *, only_titles: bool = False) -> str:
    """Single-line hit without ANSI colors, for output files and piping.

    Failed requests use a dash instead of an HTTP status code and
    include their error reason. HTTP responses render as before.
    ``only_titles=True`` renders the compact title-only line instead.
    """
    if only_titles:
        return format_title_line(result)
    status = str(result.status_code) if result.status_code is not None else "-"
    size = f"{result.size}B"
    line = f"{result.path:<20} {status:<5} {size:<10}{_retry_note(result)}{_listing_note(result)}{_duplicate_note(result)}{_title_note(result)}{_grep_note(result)}"
    line += _url_suffix(result)
    if result.status_code is None and result.reason:
        line += f" ({result.reason})"
    return line


def render_plain_results(results: list[ScanResult], *, only_titles: bool = False) -> str:
    """Plain (uncolored) multi-line rendering of a hit list.

    ``only_titles=True`` renders each hit as its compact title-only
    line instead of the full hit line.
    """
    return "\n".join(
        plain_result_line(result, only_titles=only_titles) for result in results
    )


def format_status_breakdown(status_counts: dict[int, int] | None) -> str:
    """``200: 3, 403: 1`` breakdown of hit counts per status code.

    Codes sort ascending so the summary reads deterministically; an
    empty (or absent) breakdown renders as ``""`` so callers can omit
    the note entirely when there are no hits.
    """
    if not status_counts:
        return ""
    return ", ".join(
        f"{code}: {status_counts[code]}" for code in sorted(status_counts)
    )


def _aggregate_status_counts(summaries: list[ScanSummary]) -> dict[int, int]:
    """Sum per-status hit counts across per-target summaries."""
    totals: dict[int, int] = {}
    for summary in summaries:
        for code, count in (summary.status_counts or {}).items():
            totals[code] = totals.get(code, 0) + count
    return totals


def format_tech_headers_summary(tech_headers: dict[str, dict[str, int]] | None) -> str | None:
    """``Server: nginx/1.18 (2), Apache (1); X-Powered-By: PHP/8.1 (1)``.

    One group per header (headers sorted by name), values ranked by count
    descending then name so the most common server stands out. Empty
    input returns ``None`` so the caller omits the line entirely.
    """
    if not tech_headers:
        return None
    groups: list[str] = []
    for header_name in sorted(tech_headers):
        values = tech_headers[header_name]
        if not values:
            continue
        ranked = sorted(values.items(), key=lambda item: (-item[1], item[0]))
        groups.append(
            f"{header_name}: "
            + ", ".join(f"{value} ({count})" for value, count in ranked)
        )
    if not groups:
        return None
    return "; ".join(groups)


def _aggregate_tech_headers(summaries: list[ScanSummary]) -> dict[str, dict[str, int]]:
    """Sum per-value tech-header counts across per-target summaries."""
    totals: dict[str, dict[str, int]] = {}
    for summary in summaries:
        for header_name, values in (summary.tech_headers or {}).items():
            per_header = totals.setdefault(header_name, {})
            for value, count in values.items():
                per_header[value] = per_header.get(value, 0) + count
    return totals


def render_latency_summary(hits: list[ScanResult]) -> str | None:
    """``avg X ms; slowest: /a (Y ms), /b (Z ms)`` for the final summary.

    Only hits with a measured latency count toward the average or the
    slowest-3 list; when no hit carries a measurement there is nothing
    to summarize and this returns ``None`` so the caller omits the line.
    """
    measured = [hit for hit in hits if hit.latency_ms is not None]
    if not measured:
        return None
    average = sum(hit.latency_ms for hit in measured) / len(measured)
    slowest = sorted(measured, key=lambda hit: hit.latency_ms, reverse=True)[:3]
    slowest_text = ", ".join(
        f"{hit.path} ({hit.latency_ms:.1f}ms)" for hit in slowest
    )
    return f"avg {average:.1f}ms; slowest: {slowest_text}"


def sort_hits_by_path(hits: list[ScanResult]) -> list[ScanResult]:
    """Return hits ordered by path (case-insensitive, exact path as tie-break).

    Scans complete in worker order, so repeated runs diff noisily; sorting
    by path makes ``-o``/``--json``/``--csv`` output deterministic. The
    live terminal lines keep completion order — only the durable outputs
    are sorted, and only when the caller asks (``--sort``). Sorting is
    per target: multi-target runs keep their per-target groups.
    """
    return sorted(hits, key=lambda hit: (hit.path.lower(), hit.path))


def body_filename(path: str) -> str:
    """Map a hit's URL path to a sanitized relative file path for --save-bodies.

    ``/admin/login.php`` -> ``admin/login.php`` (subdirectories mirrored),
    a trailing-slash path -> ``index.html`` inside that directory, and the
    root ``/`` -> ``index.html``. ``..`` pops the previous segment and ``.``
    is dropped, so a crafted path can never escape the save directory;
    every remaining segment is scrubbed to ``[A-Za-z0-9._-]`` and capped
    at 100 characters.
    """
    segments: list[str] = []
    for raw in path.split("/"):
        if raw in ("", "."):
            continue
        if raw == "..":
            if segments:
                segments.pop()
            continue
        segments.append(re.sub(r"[^A-Za-z0-9._-]", "_", raw)[:100])
    if not segments or path.endswith("/"):
        segments.append("index.html")
    return "/".join(segments)


def _unique_save_path(rel_path: str, used: set[str]) -> str:
    """Reserve a relative filename, adding a suffix on collision.

    The suffix goes before the final extension, preserving the existing
    body filename convention and putting header collision suffixes
    immediately before ``.headers``.
    """
    if rel_path in used:
        candidate_path = Path(rel_path)
        counter = 2
        while True:
            candidate = candidate_path.with_name(
                f"{candidate_path.stem}__{counter}{candidate_path.suffix}"
            )
            rel_path = candidate.as_posix()
            if rel_path not in used:
                break
            counter += 1
    used.add(rel_path)
    return rel_path


def save_bodies(results: list[ScanResult], directory: str) -> int:
    """Save each hit's first-8KB body snippet under ``directory`` (--save-bodies).

    One file per hit, named by :func:`body_filename` so the saved tree
    mirrors the scanned paths. Hits without a snippet (non-200s, HEAD
    responses, empty bodies) are skipped silently. Duplicate-body rows
    never reach this function at all — the enumerator only reports the
    representative row (see ``enumerate_directories``) — so each distinct
    body is written once. Two hits mapping to the same filename (e.g. the
    same path on two targets in a multi-target run) get ``__2``, ``__3``
    suffixes before the extension.
    Returns the number of files written. Raises ``OSError`` when the
    directory cannot be created or a file cannot be written, so the
    caller can fail fast like the other durable outputs.
    """
    base_dir = Path(directory)
    base_dir.mkdir(parents=True, exist_ok=True)
    used: set[str] = set()
    written = 0
    for result in results:
        if result.body_snippet is None:
            continue
        rel_path = _unique_save_path(body_filename(result.path), used)
        full_path = base_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(result.body_snippet, encoding="utf-8", errors="ignore")
        written += 1
    return written


def save_headers(results: list[ScanResult], directory: str) -> int:
    """Save displayed hits' response headers under ``directory``.

    Each file uses :func:`body_filename` with a ``.headers`` suffix,
    mirroring the scanned paths, so it sits next to its saved body.
    Every displayed response with headers is saved, including redirects
    and other non-200 responses that carry no body snippet. Results
    with no captured headers (None) are skipped silently.

    Headers are written in dict iteration order as one ``Name: value``
    line per entry, ending with a newline. Repeated header names have
    already been collapsed to a single value by ``dict()`` in
    ``fetch_with_retry()``; duplicate values are not preserved.

    Filename collisions get ``__2``, ``__3`` suffixes immediately
    before ``.headers``. Body filenames from this scan are reserved
    first so a header file cannot overwrite an unrelated saved body
    whose path already ends in ``.headers``.
    Returns the number of files written. Raises ``OSError`` when the
    directory cannot be created or a file cannot be written, so the
    caller can fail fast like the other durable outputs.
    """
    base_dir = Path(directory)
    base_dir.mkdir(parents=True, exist_ok=True)

    # Replay the body filename allocation in the same order as
    # save_bodies(). A scanned path can itself end in ".headers",
    # so reserve its body filename before writing any header files.
    used: set[str] = set()
    for result in results:
        if result.body_snippet is not None:
            _unique_save_path(body_filename(result.path), used)

    written = 0
    for result in results:
        if result.headers is None:
            continue
        rel_path = _unique_save_path(
            body_filename(result.path) + ".headers", used
        )
        full_path = base_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(
            f"{name}: {value}"
            for name, value in result.headers.items()
        ) + "\n"
        full_path.write_text(
            content, encoding="utf-8", errors="backslashreplace"
        )
        written += 1
    return written


def _hit_to_dict(target: str, hit: ScanResult) -> dict:
    """One hit as a plain dict — the shared per-hit record for the JSON
    and JSONL reports, so both outputs always carry the same fields."""
    return {
        "target": target,
        "path": hit.path,
        "url": hit.url,
        "status_code": hit.status_code,
        "reason": hit.reason,
        "size": hit.size,
        "attempts": hit.attempts,
        "directory_listing": hit.is_directory_listing,
        "redirect_target": hit.redirect_target,
        "duplicate_count": hit.duplicate_count,
        "page_title": hit.page_title,
        "grep_match": hit.grep_match,
        "grep_pattern": hit.grep_pattern,
        "content_type": hit.content_type,
        "latency_ms": (
            round(hit.latency_ms, 2) if hit.latency_ms is not None else None
        ),
    }


def render_json_report(
    hits_by_target: list[tuple[str, list[ScanResult]]],
    summaries: list[ScanSummary],
    duration: float,
) -> str:
    """Machine-readable JSON report for pipelines.

    Carries every hit (target, path, URL, status, reason, size, request
    attempts, redirect target, page title) plus an
    aggregate ``stats`` block — completed/total counts, hit count,
    wildcard-filtered count, and scan duration — so CI and recon pipelines
    can consume results without parsing terminal output.
    """
    results: list[dict] = []
    for target, target_hits in hits_by_target:
        for hit in target_hits:
            results.append(_hit_to_dict(target, hit))
    all_hits = [hit for _, target_hits in hits_by_target for hit in target_hits]
    measured = [hit for hit in all_hits if hit.latency_ms is not None]
    stats = {
        "targets": len(hits_by_target),
        "completed": sum(summary.completed for summary in summaries),
        "total": sum(summary.total for summary in summaries),
        "hits": sum(summary.hits for summary in summaries),
        "wildcard_filtered": sum(summary.wildcard_filtered for summary in summaries),
        "directory_listings": sum(summary.directory_listings for summary in summaries),
        "duplicate_bodies_collapsed": sum(
            summary.duplicate_bodies_collapsed for summary in summaries
        ),
        "recursed_directories": sum(
            summary.recursed_directories for summary in summaries
        ),
        "tech_headers": _aggregate_tech_headers(summaries),
        "status_counts": _aggregate_status_counts(summaries),
        "avg_latency_ms": (
            round(sum(hit.latency_ms for hit in measured) / len(measured), 2)
            if measured
            else None
        ),
        "slowest_hits": [
            {
                "path": hit.path,
                "status_code": hit.status_code,
                "latency_ms": round(hit.latency_ms, 2),
            }
            for hit in sorted(
                measured, key=lambda hit: hit.latency_ms, reverse=True
            )[:3]
        ],
        "duration_seconds": round(duration, 2),
    }
    return json.dumps({"tool": "DurbX", "stats": stats, "results": results}, indent=2)


def render_jsonl_report(
    hits_by_target: list[tuple[str, list[ScanResult]]],
) -> str:
    """JSON Lines report for streaming pipelines — one JSON object per hit.

    Each line is exactly the per-hit dict from the ``--json`` report
    (same fields, via :func:`_hit_to_dict`), so a consumer can switch
    between the two formats without re-mapping fields. No ``stats``
    block: JSONL is a per-hit format, and the aggregate counts already
    live in ``--json`` and the summary. An empty hit list renders as an
    empty string (no header line, no trailing newline).
    """
    lines = [
        json.dumps(_hit_to_dict(target, hit))
        for target, target_hits in hits_by_target
        for hit in target_hits
    ]
    return "\n".join(lines) + ("\n" if lines else "")


CSV_FIELDNAMES = (
    "target",
    "path",
    "url",
    "status_code",
    "reason",
    "size",
    "attempts",
    "directory_listing",
    "redirect_target",
    "duplicate_count",
    "page_title",
    "grep_match",
    "grep_pattern",
    "content_type",
    "latency_ms",
)


def render_csv_report(
    hits_by_target: list[tuple[str, list[ScanResult]]],
) -> str:
    """CSV report for spreadsheet pipelines — one row per hit.

    Same per-hit fields as the ``--json`` report (target, path, URL,
    status, reason, size, attempts, directory listing, redirect target,
    duplicate count, latency), so the two machine-readable outputs stay
    interchangeable. The ``csv`` module quotes fields containing commas,
    quotes, or newlines, so a reason like ``"Moved, Temporarily"``
    round-trips exactly. The header row is always written, even when
    there are no hits. No ``stats`` block: CSV is a per-hit format, and
    the aggregate counts already live in ``--json`` and the summary.
    """
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    for target, target_hits in hits_by_target:
        for hit in target_hits:
            writer.writerow(
                {
                    "target": target,
                    "path": hit.path,
                    "url": hit.url,
                    "status_code": (
                        "" if hit.status_code is None else hit.status_code
                    ),
                    "reason": hit.reason,
                    "size": hit.size,
                    "attempts": hit.attempts,
                    "directory_listing": (
                        "true" if hit.is_directory_listing else "false"
                    ),
                    "redirect_target": hit.redirect_target or "",
                    "duplicate_count": hit.duplicate_count,
                    "page_title": hit.page_title or "",
                    "grep_match": "true" if hit.grep_match else "false",
                    "grep_pattern": hit.grep_pattern or "",
                    "content_type": hit.content_type or "",
                    "latency_ms": (
                        round(hit.latency_ms, 2)
                        if hit.latency_ms is not None
                        else ""
                    ),
                }
            )
    return buffer.getvalue()


def render_results(results: list[ScanResult], status_filter: list[int] | None = None, exclude_filter: list[int] | None = None, filter_lengths: list[int] | None = None, match_lengths: list[int] | None = None, min_size: int | None = None, max_size: int | None = None, content_type_pattern: re.Pattern[str] | None = None, *, color: bool = True) -> str:
    status_filter = status_filter or []
    exclude_filter = exclude_filter or []
    filter_lengths = filter_lengths or []
    match_lengths = match_lengths or []
    visible = []
    for result in results:
        if not should_show_result(result, status_filter=status_filter, exclude_filter=exclude_filter, filter_lengths=filter_lengths, match_lengths=match_lengths, min_size=min_size, max_size=max_size, content_type_pattern=content_type_pattern):
            continue
        visible.append(result)

    if not visible:
        return "No directories discovered."

    header = f"{'PATH':<20} {'CODE':<5} {'SIZE':<10} RESULT"
    if color:
        header = f"{Style.BRIGHT}{header}{Style.RESET_ALL}"
    lines = [header]
    lines.extend(format_result(result, color=color) for result in visible)
    return "\n".join(lines)
