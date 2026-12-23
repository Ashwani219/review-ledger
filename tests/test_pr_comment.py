"""``review-ledger triage comment``: one pull request comment per run, against a local fake GitHub API."""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from review_ledger import cli, pr_comment

REPO = Path(__file__).resolve().parent.parent
EXAMPLES = REPO / "examples" / "records"
BOT = "github-actions[bot]"


class FakeGitHub:
    """Enough of the issue comments API to create, list, page and edit comments."""

    def __init__(self, *, refuse: int | None = None) -> None:
        self.comments: list[dict] = []
        self.requests: list[tuple[str, str, dict | None]] = []
        self.refuse = refuse
        self.next_id = 1000
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep the test output quiet
                pass

            def _answer(self, status: int, payload) -> None:
                raw = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                fake.requests.append((method, self.path, body))
                if self.headers.get("Authorization") != "Bearer test-token":
                    return self._answer(401, {"message": "Bad credentials"})
                if fake.refuse is not None and method != "GET":
                    return self._answer(fake.refuse, {"message": "Resource not accessible by integration"})
                listing = re.fullmatch(r"/repos/o/r/issues/7/comments\?per_page=100&page=(\d+)", self.path)
                if method == "GET" and listing:
                    page = int(listing[1])
                    return self._answer(200, fake.comments[(page - 1) * 100 : page * 100])
                if method == "POST" and self.path == "/repos/o/r/issues/7/comments":
                    fake.next_id += 1
                    made = {"id": fake.next_id, "user": {"login": BOT, "type": "Bot"}, "body": body["body"]}
                    fake.comments.append(made)
                    return self._answer(201, made)
                edit = re.fullmatch(r"/repos/o/r/issues/comments/(\d+)", self.path)
                if method == "PATCH" and edit:
                    for comment in fake.comments:
                        if comment["id"] == int(edit[1]):
                            comment["body"] = body["body"]
                            return self._answer(200, comment)
                return self._answer(404, {"message": "Not Found"})

            def do_GET(self) -> None:
                self._handle("GET")

            def do_POST(self) -> None:
                self._handle("POST")

            def do_PATCH(self) -> None:
                self._handle("PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def writes(self) -> list[str]:
        return [method for method, _, _ in self.requests if method != "GET"]


@pytest.fixture
def github():
    fake = FakeGitHub()
    yield fake
    fake.close()


@pytest.fixture
def env(github, monkeypatch):
    environ = {"GITHUB_TOKEN": "test-token", "GITHUB_REPOSITORY": "o/r", "GITHUB_API_URL": github.url}
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    return environ


def example_report(tmp_path: Path) -> Path:
    out = tmp_path / "triage.json"
    assert cli.main([
        "triage", "triage", str(EXAMPLES / "REV-001.findings.md"), str(EXAMPLES / "CHK-001.checks.md"),
        "--json", str(out), "--md", str(tmp_path / "triage.md"),
    ]) == 0
    return out


def hostile_report(tmp_path: Path, claim: str, n: int = 1) -> Path:
    report = json.loads(example_report(tmp_path).read_text())
    row = report["rows"][0]
    report["rows"] = [{**row, "finding_id": f"F{i}", "claim": claim, "escalated": ["disagreement"]}
                      for i in range(n)]
    report["new_findings"] = []
    path = tmp_path / "hostile.json"
    path.write_text(json.dumps(report))
    return path


def run(*args: str) -> int:
    return cli.main(["triage", "comment", *args])


def test_first_run_creates_one_comment(tmp_path, github, env, capsys):
    report = example_report(tmp_path)
    assert run(str(report), "--pr", "7", "--ledger-url", "https://github.com/o/r/tree/main/reviews") == 0
    assert github.writes() == ["POST"]
    body = github.comments[0]["body"]
    assert body.startswith(pr_comment.marker("default") + "\n")
    assert "**4 escalated** for a person, 0 accepted" in body
    assert "| 0 | 1 | 1 | 2 | 1 |" in body
    assert "[the ledger](https://github.com/o/r/tree/main/reviews)" in body
    assert "created comment 1001 on pull request 7" in capsys.readouterr().out


def test_next_run_updates_the_same_comment(tmp_path, github, env, capsys):
    report = example_report(tmp_path)
    assert run(str(report), "--pr", "7") == 0
    assert run(str(report), "--pr", "7") == 0
    assert "unchanged comment 1001" in capsys.readouterr().out
    assert run(str(report), "--pr", "7", "--ledger-url", "https://example.org/ledger") == 0
    assert github.writes() == ["POST", "PATCH"]
    assert len(github.comments) == 1
    assert "https://example.org/ledger" in github.comments[0]["body"]
    assert "updated comment 1001" in capsys.readouterr().out


def test_finds_its_comment_on_a_later_page_and_ignores_copies_by_others(tmp_path, github, env):
    marker = pr_comment.marker("default")
    github.comments = [{"id": n, "user": {"login": "someone"}, "body": "chat"} for n in range(1, 151)]
    github.comments[3]["body"] = marker + "\nfake summary by a person"
    github.comments.append({"id": 500, "user": {"login": BOT}, "body": marker + "\nold"})
    assert run(str(example_report(tmp_path)), "--pr", "7") == 0
    assert github.writes() == ["PATCH"]
    assert github.requests[-1][1] == "/repos/o/r/issues/comments/500"
    assert github.comments[3]["body"] == marker + "\nfake summary by a person"


def test_another_key_gets_its_own_comment(tmp_path, github, env):
    report = str(example_report(tmp_path))
    assert run(report, "--pr", "7") == 0
    assert run(report, "--pr", "7", "--key", "nightly") == 0
    assert github.writes() == ["POST", "POST"]
    assert run(report, "--pr", "7", "--key", "bad key") == 1


@pytest.mark.parametrize("status", [403, 404])
def test_no_permission_posts_nothing_and_exits_3(tmp_path, env, status, capsys):
    fake = FakeGitHub(refuse=status)
    try:
        code = run(str(example_report(tmp_path)), "--pr", "7", "--api-url", fake.url)
    finally:
        fake.close()
    assert code == pr_comment.EXIT_NO_PERMISSION == 3
    assert fake.comments == []
    err = capsys.readouterr().err
    assert "read-only token" in err and "nothing was posted" in err


def test_missing_token_is_an_error(tmp_path, github, env, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN")
    assert run(str(example_report(tmp_path)), "--pr", "7") == 1
    assert github.requests == []


def test_dry_run_and_bad_input_send_nothing(tmp_path, github, env, capsys):
    report = example_report(tmp_path)
    assert run(str(report), "--dry-run") == 0
    assert capsys.readouterr().out.startswith(pr_comment.marker("default"))
    not_a_report = tmp_path / "x.json"
    not_a_report.write_text('{"schema": "review-findings/1"}')
    assert run(str(not_a_report), "--pr", "7") == 1
    assert run(str(report)) == 1  # no --pr
    assert run(str(report), "--pr", "7", "--ledger-url", "javascript:alert(1)") == 1
    assert run(str(report), "--pr", "7", "--ledger-url", "https://x.org/a) [b](https://evil") == 1
    assert run(str(report), "--pr", "7", "--api-url", "http://api.example.org") == 1
    assert github.requests == []


def test_model_text_cannot_add_mentions_html_links_or_images(tmp_path, github, env):
    claim = (
        "@octocat @org/team please look <img src=x onerror=alert(1)> <!-- hidden --> "
        "[click](https://evil.example) ![pixel](https://evil.example/p.png) #12 | col https://evil.example"
    )
    assert run(str(hostile_report(tmp_path, claim)), "--pr", "7") == 0
    body = github.comments[0]["body"]
    table = body.split("#### Escalated", 1)[1]
    for raw in ("@", "<", ">", "](", "![", " #12", "https://evil"):
        assert raw not in table, raw
    assert "&#64;octocat" in table and "&#60;img" in table
    # The model text stays in one cell of the row.
    row = next(line for line in table.splitlines() if line.startswith("| REV-001 | F0 "))
    assert row.count(" | ") == 5


def test_too_long_text_is_cut_to_fit_one_comment(tmp_path, github, env):
    assert run(str(hostile_report(tmp_path, "x" * 5000, n=300)), "--pr", "7") == 0
    body = github.comments[0]["body"]
    assert len(body) <= pr_comment.MAX_BODY
    assert "x" * pr_comment.MAX_CLAIM not in body
    assert f"{300 - pr_comment.MAX_LISTED} more escalated findings are not shown here." in body
    small = pr_comment.render_summary(
        pr_comment.load_reports([tmp_path / "hostile.json"]), max_body=3000
    )
    assert len(small) <= 3000
    assert "more escalated findings are not shown here." in small


def test_several_reports_are_added_up(tmp_path):
    report = example_report(tmp_path)
    body = pr_comment.render_summary(pr_comment.load_reports([report, report]))
    assert "2 triage reports, 10 findings: **8 escalated**" in body
    assert "| 0 | 2 | 2 | 4 | 2 |" in body


def test_command_is_listed_under_triage(capsys):
    with pytest.raises(SystemExit):
        cli.main(["triage", "--help"])
    assert "comment" in capsys.readouterr().out


def test_example_workflow_is_pinned_least_privilege_and_skips_forks():
    yaml = pytest.importorskip("yaml")
    path = REPO / "examples" / "workflows" / "review-comment.yml"
    text = path.read_text()
    workflow = yaml.load(text, Loader=yaml.BaseLoader)
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["comment"]
    assert job["permissions"] == {"contents": "read", "pull-requests": "write"}
    assert job["if"] == "github.event.pull_request.head.repo.full_name == github.repository"
    assert "pull_request_target" not in text and "${{ secrets." not in text
    for step in job["steps"]:
        if "uses" in step:
            revision = step["uses"].split("@")[1]
            assert len(revision) == 40 and int(revision, 16)
            if step["uses"].startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] == "false"
