"""Offline checks for review input, output and workflow trust boundaries."""

import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from review_ledger import brief, triage
from review_ledger._security import SecretFilter
from review_ledger.providers import ApiError, BriefError, gemini
from tests.test_ledger_integrity import BRIEF, RESPONSE, offline_queue, put

REPO = Path(__file__).resolve().parents[1]
SYNTHETIC_KEY = "fixture-key-for-redaction"
ACTION_ENV = {"GITHUB_ACTIONS": "true", "GEMINI_API_KEY": SYNTHETIC_KEY}


def commit_snapshot(root: Path) -> str:
    """Create a synthetic Git commit and return its full revision."""
    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "Snapshot")
    return git("rev-parse", "HEAD")


def test_queue_rejects_symlinked_output_before_provider_call(tmp_path, monkeypatch):
    queue, sent = offline_queue(tmp_path / "repo", monkeypatch, [RESPONSE])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (queue / "answers").symlink_to(elsewhere, target_is_directory=True)
    assert brief.run_queue(root=tmp_path / "repo", environ={"GEMINI_API_KEY": SYNTHETIC_KEY}) == 2
    assert not sent and not list(elsewhere.iterdir())


def test_queue_rejects_outside_queue_root(tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    queue, sent = offline_queue(outside, monkeypatch, [RESPONSE])
    root = tmp_path / "repo"
    put(root / "data/a.txt", "approved root fixture")
    env = {"GEMINI_API_KEY": SYNTHETIC_KEY}
    assert brief.run_queue(root=root, queue_rel=str(queue), environ=env) == 2
    assert not sent


def test_attachment_requires_external_approval(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    _, sent = offline_queue(root, monkeypatch, [RESPONSE])
    env = {"GEMINI_API_KEY": SYNTHETIC_KEY}
    assert brief.run_queue(root=root, environ=env) == 2
    policy = put(root / "policy.json", '{"attachments":["data/a.txt"]}')
    assert brief.run_queue(root=root, policy_path=policy, environ=env) == 2
    assert not sent


def deny_queue(root: Path, monkeypatch, patterns: object, attached: str) -> tuple[Path, list[str], Path]:
    """Queue a brief that attaches ``attached``, approved by policy, with ``extra_deny_attach`` set."""
    queue, sent = offline_queue(root, monkeypatch, [RESPONSE])
    put(root / attached, "synthetic fixture\n")
    put(queue / "briefs/T1.md", BRIEF.replace("data/a.txt", attached))
    put(queue / "config.json", json.dumps({"extra_deny_attach": patterns}))
    policy = put(root.with_suffix(".policy.json"), json.dumps({"attachments": [attached]}))
    return queue, sent, policy


@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.parametrize(("pattern", "attached", "denied"), [
    (r"\.csv$", "data/export.csv", True),
    (r"\.csv$", "data/2026/q4/export.CSV", True),
    (r"(^|/)customers/", "customers/a.txt", True),
    (r"(^|/)customers/", "data/eu/customers/north/a.txt", True),
    (r"^data/private/", "data/private/deep/a.txt", True),
    (r"(^|/)customers/", "data/customers.txt", False),
    (r"^private/", "data/private/a.txt", False),
])
def test_extra_deny_patterns_match_nested_paths(
    tmp_path, monkeypatch, capsys, pattern, attached, denied, committed,
):
    root = tmp_path / "repo"
    _, sent, policy = deny_queue(root, monkeypatch, [r"\.never$", pattern], attached)
    revision = commit_snapshot(root) if committed else None
    env = {"GEMINI_API_KEY": SYNTHETIC_KEY}
    result = brief.run_queue(root=root, policy_path=policy, revision=revision, environ=env)
    err = capsys.readouterr().err
    assert (result, len(sent)) == ((2, 0) if denied else (0, 1)), err
    assert ("attach path not allowed by extra_deny_attach" in err) is denied


@pytest.mark.parametrize("patterns", [[], [r"\.csv$"]])
@pytest.mark.parametrize("attached", [".env", "config/secrets/a.txt", "deep/er/server.key", "certs/a.pem"])
def test_extra_deny_patterns_keep_the_builtin_deny_list(tmp_path, monkeypatch, capsys, patterns, attached):
    root = tmp_path / "repo"
    _, sent, policy = deny_queue(root, monkeypatch, patterns, attached)
    assert brief.run_queue(root=root, policy_path=policy, environ={"GEMINI_API_KEY": SYNTHETIC_KEY}) == 2
    assert not sent
    assert "attach path not allowed: " in capsys.readouterr().err


@pytest.mark.parametrize("patterns", [
    ["("], [r"\.csv$", "[a-"], ["a{99999999999999999999}"], [""], [" "], [1], [None], r"\.csv$", None, {},
])
def test_invalid_extra_deny_patterns_stop_the_run(tmp_path, monkeypatch, capsys, patterns):
    root = tmp_path / "repo"
    _, sent, policy = deny_queue(root, monkeypatch, patterns, "data/a.txt")
    assert brief.run_queue(root=root, policy_path=policy, environ={"GEMINI_API_KEY": SYNTHETIC_KEY}) == 2
    assert not sent
    assert "'extra_deny_attach' must be" in capsys.readouterr().err


def test_brief_denied_at_the_comparison_revision_is_sent_once_allowed(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    queue, sent, policy = deny_queue(root, monkeypatch, ["^data/"], "data/a.txt")
    base = commit_snapshot(root)
    env = {"GEMINI_API_KEY": SYNTHETIC_KEY}
    assert brief.run_queue(root=root, policy_path=policy, skip_same_as=base, environ=env) == 2
    put(queue / "config.json", '{"extra_deny_attach": []}')
    assert brief.run_queue(root=root, policy_path=policy, skip_same_as=base, environ=env) == 0
    assert len(sent) == 1


def test_revision_reads_committed_brief_and_attachment_with_tools_off(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    queue, _ = offline_queue(root, monkeypatch, [])
    policy = put(tmp_path / "policy.json", '{"provider":"gemini","attachments":["data/a.txt"]}')
    put(queue / "briefs/T1.md", BRIEF.replace("code_execution: true", "code_execution: false"))
    sha = commit_snapshot(root)
    put(queue / "briefs/T1.md", BRIEF + "\nUncommitted prompt.")
    put(root / "data/a.txt", "Uncommitted attachment.")
    requests = []

    def call(method, url, key, body, timeout):
        requests.append(body)
        return RESPONSE

    monkeypatch.setattr(gemini, "call", call)
    output = tmp_path / "generated"
    assert brief.run_queue(
        root=root, policy_path=policy, revision=sha, output_dir=output, environ=ACTION_ENV,
    ) == 0
    [body] = requests
    content = body["contents"][0]["parts"][0]["text"]
    assert "first version" in content and "Uncommitted" not in content
    assert "tools" not in body
    assert sha in (output / "T1.md").read_text()
    assert not (queue / "answers").exists()


@pytest.mark.parametrize("setting", ["search: true", "provider: grok"])
def test_unattended_brief_cannot_override_tool_or_provider_policy(tmp_path, monkeypatch, setting):
    root = tmp_path / "repo"
    queue, sent = offline_queue(root, monkeypatch, [RESPONSE])
    put(queue / "briefs/T1.md", BRIEF.replace("thinking: high", f"thinking: high\n{setting}"))
    policy = put(tmp_path / "policy.json", '{"provider":"gemini","attachments":["data/a.txt"]}')
    revision = commit_snapshot(root)
    assert brief.run_queue(root=root, policy_path=policy, revision=revision, environ=ACTION_ENV) == 2
    assert not sent


@pytest.mark.parametrize(("value", "rule"), [
    (SYNTHETIC_KEY, "configured API key"),
    ("AKIA" + "X" * 16, "AWS access key pattern"),
])
def test_attachment_credential_rejected_before_send(tmp_path, monkeypatch, capsys, value, rule):
    root = tmp_path / "repo"
    _, sent = offline_queue(root, monkeypatch, [RESPONSE])
    policy = put(tmp_path / "policy.json", '{"attachments":["data/a.txt"]}')
    put(root / "data/a.txt", f"credential = {value}")
    result = brief.run_queue(root=root, policy_path=policy, environ={"GEMINI_API_KEY": SYNTHETIC_KEY})
    assert result == 2 and not sent
    err = capsys.readouterr().err
    assert "potential credential" in err and value not in err
    assert "data/a.txt" in err and rule in err


@pytest.mark.parametrize("failed", [False, True])
def test_provider_echo_redacted_in_attempts_projections_and_logs(tmp_path, monkeypatch, capsys, failed):
    root = tmp_path / "repo"
    echoed = json.loads(json.dumps(RESPONSE))
    echoed["candidates"][0]["content"]["parts"] = [{"text": f"Provider echoed {SYNTHETIC_KEY}"}]
    reply = ApiError(401, f"Error echo {SYNTHETIC_KEY}", partial=[echoed]) if failed else echoed
    queue, sent = offline_queue(root, monkeypatch, [reply])
    policy = put(tmp_path / "policy.json", '{"attachments":["data/a.txt"]}')
    env = {"GEMINI_API_KEY": SYNTHETIC_KEY}
    assert brief.run_queue(root=root, policy_path=policy, environ=env) == int(failed)
    assert len(sent) == 1
    records = [f.read_text() for f in (queue / "answers").rglob("*") if f.is_file()]
    assert records and all(SYNTHETIC_KEY not in record for record in records)
    assert any("REDACTED" in record or "credential detected" in record for record in records)
    assert all(SYNTHETIC_KEY not in stream for stream in capsys.readouterr())


def fixture_records(directory: Path) -> tuple[Path, Path]:
    """Copy valid offline records with filenames equal to their review IDs."""
    findings = REPO / "examples/records/REV-001.findings.md"
    checks = REPO / "examples/records/CHK-001.checks.md"
    return (
        put(directory / "REV-001.md", findings.read_text()),
        put(directory / "CHK-001.md", checks.read_text()),
    )


def test_scan_rejects_symlinked_input_and_output(tmp_path):
    records = tmp_path / "records"
    outside = put(tmp_path / "outside.txt", "leave unchanged")
    fixture_records(records)
    output = records / "CHK-001.triage.md"
    output.symlink_to(outside)
    _, errors = triage.scan([records], write=True)
    assert any("symbolic link" in error for error in errors)
    output.unlink()
    (records / "linked.md").symlink_to(outside)
    _, errors = triage.scan([records], write=True)
    assert any("symbolic link" in error for error in errors)
    assert not output.exists() and outside.read_text() == "leave unchanged"


def test_revision_scan_reads_snapshots_and_only_exports_validated_reports(tmp_path):
    root = tmp_path / "repo"
    directory = root / "records"
    findings, _ = fixture_records(directory)
    sha = commit_snapshot(root)
    findings.write_text("worktree content", encoding="utf-8")
    output = tmp_path / "staged"
    _, errors = triage.scan(
        [directory], write=True, root=root, revision=sha, generated=True, output_dir=output,
    )
    assert not errors
    assert [p.name for p in output.iterdir()] == ["CHK-001.triage.md"]
    assert not (directory / "CHK-001.triage.md").exists()
    _, errors = triage.scan([directory], write=False, root=root, revision=sha, generated=True)
    assert not errors
    with pytest.raises(triage.FormatError, match="separate approved output"):
        triage.scan([directory], write=True, root=root, revision=sha)


def _assert_workflow_read_only_and_pinned(workflow: dict) -> None:
    assert workflow["permissions"] == {"contents": "read"}
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                revision = step["uses"].split("@")[1]
                assert len(revision) == 40 and int(revision, 16)


def test_workflow_templates_are_pinned_and_read_only():
    brief_path = REPO / "examples/workflows/review-briefs.yml"
    triage_path = REPO / "examples/workflows/review-triage.yml"
    brief_template = yaml.load(brief_path.read_text(), Loader=yaml.BaseLoader)
    triage_template = yaml.load(triage_path.read_text(), Loader=yaml.BaseLoader)
    assert set(brief_template["on"]) == set(triage_template["on"]) == {"workflow_dispatch"}
    job = brief_template["jobs"]["answer"]
    assert job["environment"] == "review-provider"
    assert "github.ref_protected" in job["if"] and "default_branch" in job["if"]
    assert "${{ secrets." not in triage_path.read_text()
    for workflow in (brief_template, triage_template):
        _assert_workflow_read_only_and_pinned(workflow)


def test_ci_workflow_distribution_gate_is_pinned_and_read_only():
    if not (REPO / ".github").is_dir():
        pytest.skip(".github directory is not included in the unpacked source distribution")
    ci_path = REPO / ".github/workflows/ci.yml"
    ci = yaml.load(ci_path.read_text(), Loader=yaml.BaseLoader)
    assert "distributions" in ci["jobs"]
    assert "dist/*.whl dist/*.tar.gz" in ci_path.read_text()
    _assert_workflow_read_only_and_pinned(ci)


def test_release_workflow_is_pinned_and_publishes_only_from_main():
    if not (REPO / ".github").is_dir():
        pytest.skip(".github directory is not included in the unpacked source distribution")
    release_path = REPO / ".github/workflows/release.yml"
    release_text = release_path.read_text()
    release = yaml.load(release_text, Loader=yaml.BaseLoader)
    _assert_workflow_read_only_and_pinned(release)
    for line in release_text.splitlines():
        if "uses:" in line:
            assert re.search(r"@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line), line
    build_steps = release["jobs"]["build"]["steps"]
    assert build_steps[0]["uses"].startswith("actions/checkout@")
    assert build_steps[0]["with"]["fetch-depth"] == "0"
    runs = [step.get("run", "") for step in build_steps]
    on_main = next(i for i, run in enumerate(runs) if "--is-ancestor" in run)
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in runs[on_main]
    assert on_main < next(i for i, run in enumerate(runs) if "pip install" in run)
    installs = [line.strip() for run in runs for line in run.splitlines() if "pip install" in line]
    assert installs and all("--require-hashes" in line for line in installs)
    assert "python -m build --no-isolation" in runs
    assert release["jobs"]["publish"]["needs"] == ["build", "test"]


def test_credential_in_source_path_is_redacted():
    with pytest.raises(BriefError) as exc:
        SecretFilter(ACTION_ENV).check(SYNTHETIC_KEY, source=f"data/{SYNTHETIC_KEY}.txt")
    assert SYNTHETIC_KEY not in str(exc.value)
    assert "data/[REDACTED].txt" in str(exc.value)


VALUE = "v" * 24
GOOGLE_DASH = "AIza" + "A" * 34 + "-"


@pytest.mark.parametrize(
    ("line", "rule"),
    [
        (f'api_key = "{VALUE}"', "credential assignment"),
        (f'GEMINI_API_KEY="{VALUE}"', "credential assignment"),
        (f"export OPENAI_API_KEY='{VALUE}'", "credential assignment"),
        (f'STRIPE_API_KEY: "{VALUE}"', "credential assignment"),
        (f'my_client_secret = "{VALUE}"', "credential assignment"),
        (f'geminiApiKey: "{VALUE}"', "credential assignment"),
        (f'{{"SERVICE_ACCESS_TOKEN": "{VALUE}"}}', "credential assignment"),
        (GOOGLE_DASH, "Google API key pattern"),
        (f"key {GOOGLE_DASH} here", "Google API key pattern"),
        (f"'{GOOGLE_DASH}'", "Google API key pattern"),
        (f"key_{GOOGLE_DASH}", "Google API key pattern"),
        ("AIza" + "A" * 35 + "-suffix", "Google API key pattern"),
        (f"{GOOGLE_DASH}_old.txt", "Google API key pattern"),
        (f"{GOOGLE_DASH}2", "Google API key pattern"),
        ("xai-" + "a" * 24 + "-_old.txt", "xAI key pattern"),
    ],
)
def test_secret_filter_finds_prefixed_names_and_keys_ending_in_a_dash(line, rule):
    secrets = SecretFilter({})
    with pytest.raises(BriefError, match=re.escape(f"({rule})")) as exc:
        secrets.check(line)
    assert VALUE not in str(exc.value) and "AIza" not in str(exc.value)
    cleaned = secrets.text(line)
    assert "[REDACTED]" in cleaned
    assert VALUE not in cleaned and "AIza" not in cleaned


@pytest.mark.parametrize(
    "line",
    [
        'GEMINI_API_KEY="your-api-key"',
        'api_key = os.environ["GEMINI_API_KEY"]',
        'api_key_env = "GEMINI_API_KEY"',
        "the API key: see the settings page of the provider",
        "AIza" + "A" * 36,
        "xAIza" + "A" * 35,
        "AIza" + "A" * 20,
    ],
)
def test_secret_filter_leaves_ordinary_lines_alone(line):
    secrets = SecretFilter({})
    secrets.check(line)
    assert secrets.text(line) == line
