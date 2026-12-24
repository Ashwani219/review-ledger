"""Post a short summary of a triage run as one pull request comment, and update it on the next run.

``review-ledger triage comment`` reads one or more triage reports written by ``triage triage --json``.
It counts findings per severity, lists the escalated ones, links to the ledger when a URL is given, and
writes all of that as a single comment on the pull request. The comment starts with a hidden marker;
the next run finds the comment by that marker and by its author and edits it instead of adding another.

Only the triage reports are read: no record, brief or attached file. Model text from the reports is
redacted, cut short and put in code spans, so it cannot add HTML, mentions, issue links, autolinks,
emoji, formulas or images to the comment.
Nothing is sent to GitHub unless this command is called, and ``--dry-run`` prints the comment instead.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from review_ledger._security import SecretFilter, checked_path, terminal_text

SEVERITIES: tuple[str, ...] = ("critical", "high", "medium", "low", "info")
MARKER_PREFIX = "<!-- review-ledger:summary"
DEFAULT_KEY = "default"
DEFAULT_AUTHOR = "github-actions[bot]"
#: GitHub refuses comment bodies over 65,536 characters; stay well below.
MAX_BODY = 60_000
MAX_CLAIM = 160
MAX_LISTED = 50
MAX_PAGES = 30
KEY_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)
URL_RE = re.compile(r"\Ahttps://[A-Za-z0-9._~:/?#=&%+,;@-]{1,2000}\Z", re.ASCII)
REPO_RE = re.compile(r"\A[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z", re.ASCII)
#: Exit code when the token may not comment, as on a pull request from a fork.
EXIT_NO_PERMISSION = 3


class CommentError(Exception):
    """A summary could not be built or posted."""


class NoPermission(CommentError):
    """GitHub refused the token: read-only, as on pull requests from forks, or no access."""


def marker(key: str) -> str:
    """Return the hidden first line that identifies this command's comment for ``key``."""
    return f"{MARKER_PREFIX} key={key} -->"


def _plain(value: Any, limit: int, secrets: SecretFilter | None = None) -> str:
    """Make model text inert in one Markdown table cell: redacted, one line, shortened, in a code span.

    GitHub decodes HTML entities before it looks for mentions, issue references, autolinks, emoji and
    math, so escaping is not enough. Text inside a code span is shown as it is and never linked.
    """
    text = str(value if value is not None else "")
    text = (secrets or SecretFilter()).text(text)
    text = " ".join(text.split())
    text = "".join(ch if ch.isprintable() else "\ufffd" for ch in text)
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "\u2026"
    if not text:
        return ""
    # A backtick would end the span; a pipe ends the table cell even inside a span unless escaped.
    return "`" + text.replace("`", "'").replace("|", "\\|") + "`"


def load_reports(paths: list[Path]) -> list[dict[str, Any]]:
    """Read triage JSON reports; refuse anything that is not one."""
    reports: list[dict[str, Any]] = []
    for path in paths:
        try:
            doc = json.loads(checked_path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CommentError(f"{path}: cannot read a triage report ({exc})") from exc
        if not isinstance(doc, dict) or not isinstance(doc.get("counts"), dict) or not isinstance(
            doc.get("rows"), list
        ):
            raise CommentError(f"{path}: not a triage report written by 'triage triage --json'")
        counts = doc["counts"]
        if any(not _is_count(counts.get(key, 0)) for key in ("accepted", "escalated")) or not isinstance(
            doc.get("new_findings", []), list
        ) or not isinstance(doc.get("findings_review", ""), str):
            raise CommentError(f"{path}: a count or list in the triage report has the wrong type")
        reports.append(doc)
    if not reports:
        raise CommentError("no triage report given")
    return reports


def _is_count(value: Any) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool) and value >= 0)


def _items(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [r for r in report.get("rows") or [] if isinstance(r, dict)]
    new = [f for f in report.get("new_findings") or [] if isinstance(f, dict)]
    return rows + new


def render_summary(
    reports: list[dict[str, Any]],
    *,
    key: str = DEFAULT_KEY,
    ledger_url: str | None = None,
    max_body: int = MAX_BODY,
) -> str:
    """Return the comment body: marker, counts per severity, accepted and escalated, and the ledger link."""
    secrets = SecretFilter()
    per_severity = dict.fromkeys(SEVERITIES, 0)
    accepted = escalated = findings = 0
    escalated_rows: list[tuple[str, dict[str, Any]]] = []
    for report in reports:
        review = str(report.get("findings_review") or "?")
        counts = report["counts"]
        accepted += int(counts.get("accepted") or 0)
        escalated += int(counts.get("escalated") or 0)
        for item in _items(report):
            findings += 1
            sev = item.get("severity")
            if isinstance(sev, str) and sev in per_severity:
                per_severity[sev] += 1
            if item.get("escalated"):
                escalated_rows.append((review, item))

    head = [
        marker(key),
        "### review-ledger summary",
        "",
        f"{len(reports)} triage report{'s' if len(reports) != 1 else ''}, {findings} finding"
        f"{'s' if findings != 1 else ''}: **{escalated} escalated** for a person, {accepted} accepted "
        "(both readers agree; not verified).",
        "",
        "| " + " | ".join(SEVERITIES) + " |",
        "| " + " | ".join("---" for _ in SEVERITIES) + " |",
        "| " + " | ".join(str(per_severity[s]) for s in SEVERITIES) + " |",
    ]
    tail: list[str] = []
    if ledger_url:
        tail += ["", f"Full reports: [the ledger]({ledger_url})"]

    body_rows: list[str] = []
    if escalated_rows:
        body_rows += [
            "",
            "#### Escalated",
            "",
            "| Review | Id | Severity | Where | Claim | Why |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    listed = 0
    for review, item in escalated_rows[:MAX_LISTED]:
        why = item.get("escalated")
        why_text = "; ".join(str(x) for x in why) if isinstance(why, list) else str(why)
        line = (
            f"| {_plain(review, 64, secrets)} | {_plain(item.get('finding_id'), 64, secrets)} "
            f"| {_plain(item.get('severity'), 16, secrets)} "
            f"| {_plain(item.get('file_line'), 120, secrets)} "
            f"| {_plain(item.get('claim'), MAX_CLAIM, secrets)} | {_plain(why_text, 120, secrets)} |"
        )
        if len("\n".join(head + body_rows + [line] + tail)) + 200 > max_body:
            break
        body_rows.append(line)
        listed += 1
    if listed < len(escalated_rows):
        body_rows += ["", f"{len(escalated_rows) - listed} more escalated findings are not shown here."]
    return secrets.text("\n".join(head + body_rows + tail) + "\n")


Transport = Callable[[str, str, Mapping[str, str], bytes | None], tuple[int, bytes]]


def _urllib_transport(
    method: str, url: str, headers: Mapping[str, str], data: bytes | None
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=data, method=method, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (https URL checked)
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class GitHub:
    """The four REST calls this command needs, through a replaceable transport."""

    def __init__(self, api_url: str, repo: str, token: str, transport: Transport | None = None) -> None:
        parsed = urllib.parse.urlsplit(api_url)
        local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            raise CommentError("the GitHub API URL must use https")
        if not REPO_RE.fullmatch(repo):
            raise CommentError(f"not an owner/name repository: {repo!r}")
        if not token:
            raise CommentError("no GITHUB_TOKEN in the environment")
        self.base = api_url.rstrip("/")
        self.repo = repo
        self._token = token
        self._send = transport or _urllib_transport

    def _call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "review-ledger",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, raw = self._send(method, f"{self.base}{path}", headers, data)
        if status in (401, 403, 404):
            raise NoPermission(f"GitHub refused {method} {path} with HTTP {status}")
        if not 200 <= status < 300:
            raise CommentError(f"GitHub answered {method} {path} with HTTP {status}; nothing was changed")
        return json.loads(raw.decode("utf-8")) if raw else None

    def comments(self, pr: int) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            batch = self._call("GET", f"/repos/{self.repo}/issues/{pr}/comments?per_page=100&page={page}")
            if not isinstance(batch, list):
                raise CommentError("unexpected answer when listing comments")
            found += [c for c in batch if isinstance(c, dict)]
            if len(batch) < 100:
                return found
        raise CommentError(f"more than {MAX_PAGES * 100} comments; not searching further")

    def create(self, pr: int, body: str) -> dict[str, Any]:
        return self._call("POST", f"/repos/{self.repo}/issues/{pr}/comments", {"body": body})

    def update(self, comment_id: int, body: str) -> dict[str, Any]:
        return self._call("PATCH", f"/repos/{self.repo}/issues/comments/{comment_id}", {"body": body})


def find_own(comments: list[dict[str, Any]], key: str, author: str) -> dict[str, Any] | None:
    """Return the oldest comment that starts with this key's marker and was written by ``author``."""
    first = marker(key)
    for comment in comments:
        user = comment.get("user") if isinstance(comment.get("user"), dict) else {}
        body = comment.get("body")
        if user.get("login") == author and isinstance(body, str) and body.split("\n", 1)[0] == first:
            return comment
    return None


def post_summary(github: GitHub, pr: int, body: str, *, key: str, author: str) -> tuple[str, Any]:
    """Create the comment, or update this command's earlier one; return ``(action, comment id)``."""
    own = find_own(github.comments(pr), key, author)
    if own is None:
        made = github.create(pr, body)
        if not isinstance(made, dict) or not isinstance(made.get("id"), int):
            raise CommentError("GitHub did not confirm the new comment; check the pull request")
        return "created", made["id"]
    if own.get("body") == body:
        return "unchanged", own.get("id")
    github.update(int(own["id"]), body)
    return "updated", own.get("id")


def register_subparser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach the ``comment`` subcommand to the ``triage`` group."""
    p = subparsers.add_parser(
        "comment",
        help="post a run's triage summary as one pull request comment, updated on later runs",
    )
    p.add_argument("reports", nargs="+", type=Path, help="triage JSON reports from 'triage triage --json'")
    p.add_argument("--pr", type=int, help="pull request number (required unless --dry-run)")
    p.add_argument("--repo", help="owner/name (default: $GITHUB_REPOSITORY)")
    p.add_argument("--ledger-url", help="https link to the full reports, shown at the end of the comment")
    p.add_argument(
        "--key", default=DEFAULT_KEY, help="name of this summary, to keep several on one pull request"
    )
    p.add_argument(
        "--comment-author",
        default=DEFAULT_AUTHOR,
        help=f"login whose earlier comment is updated (default: {DEFAULT_AUTHOR})",
    )
    p.add_argument("--api-url", help="GitHub API base URL (default: $GITHUB_API_URL or https://api.github.com)")
    p.add_argument("--dry-run", action="store_true", help="print the comment and send nothing")


def dispatch(args: argparse.Namespace, environ: Mapping[str, str] | None = None,
             transport: Transport | None = None) -> int:
    """Run ``triage comment``; exit 0 on success, 1 on error, 3 when the token may not comment."""
    env = os.environ if environ is None else environ
    try:
        if not KEY_RE.fullmatch(args.key):
            raise CommentError(f"--key must be letters, digits, '.', '_' or '-': {args.key!r}")
        ledger_url = args.ledger_url
        if ledger_url is not None and not URL_RE.fullmatch(ledger_url):
            raise CommentError("--ledger-url must be a plain https link without spaces, quotes or brackets")
        body = render_summary(load_reports(list(args.reports)), key=args.key, ledger_url=ledger_url)
        if args.dry_run:
            sys.stdout.write(body)
            return 0
        if args.pr is None or args.pr < 1:
            raise CommentError("--pr is required to post")
        repo = args.repo or env.get("GITHUB_REPOSITORY", "")
        api_url = args.api_url or env.get("GITHUB_API_URL") or "https://api.github.com"
        github = GitHub(api_url, repo, env.get("GITHUB_TOKEN", ""), transport)
        action, comment_id = post_summary(github, args.pr, body, key=args.key, author=args.comment_author)
    except NoPermission as exc:
        print(
            terminal_text(
                f"error: {exc}. The token may not comment here (pull requests from forks get a "
                "read-only token); nothing was posted."
            ),
            file=sys.stderr,
        )
        return EXIT_NO_PERMISSION
    except (CommentError, ValueError, OSError) as exc:
        print(terminal_text(f"error: {exc}"), file=sys.stderr)
        return 1
    print(terminal_text(f"{action} comment {comment_id} on pull request {args.pr}"))
    return 0
