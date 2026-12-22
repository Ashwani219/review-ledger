"""Runs the README quickstart, steps 2 and 3, with canned answers in place of the Gemini API."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

# Stands in for the `review-ledger` command: the real program, with only the HTTP call replaced.
RUNNER = r'''
import json, re, sys
from review_ledger import cli
from review_ledger.providers import gemini


def call(method, url, key, body=None, timeout=600):
    text = "\n".join(part["text"] for item in body["contents"] for part in item["parts"])
    model = re.search(r"/models/([^:]+):", url).group(1)
    commit = re.search(r'"commit": "([^"]+)"', text).group(1)
    if "`checks_review`" in text:
        finding_ids = sorted(set(re.findall(r'"finding_id": "(REV-001-F\d)"', text)))
        record = {
            "schema": "review-checks/1", "review_id": "CHK-001", "checks_review": "REV-001",
            "findings_sha256": re.search(r"answers/REV-001\.md \[\w+\] \(sha256 (\w{64})", text).group(1),
            "subject_commit": commit, "reader": model, "new_findings": [],
            "checks": [
                {"finding_id": fid, "verdict": verdict, "reason": "Canned reason"}
                for fid, verdict in zip(finding_ids, ("disagree", "agree", "agree"), strict=True)
            ],
        }
    else:
        record = {
            "schema": "review-findings/1", "review_id": "REV-001", "reader": model,
            "subject": {"commit": commit, "files": ["review_ledger/triage.py"]},
            "findings": [
                {"finding_id": f"REV-001-F{n}", "file_line": f"review_ledger/triage.py:{n}",
                 "severity": "low", "claim": f"Canned claim {n}", "verdict": "defect", "patch": None}
                for n in (1, 2, 3)
            ],
        }
    answer = "Canned answer.\n\n```json\n" + json.dumps(record, indent=2) + "\n```\n"
    return {
        "candidates": [{"content": {"parts": [{"text": answer}]}, "finishReason": "STOP"}],
        "modelVersion": model,
    }


gemini.call = call
sys.exit(cli.main())
'''


def quickstart_commands(*steps: int) -> str:
    """Return the bash blocks of the given README quickstart steps as one script."""
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    blocks: list[str] = []
    for step in steps:
        section = re.search(rf"^### {step}\. .*?(?=^### )", readme, re.MULTILINE | re.DOTALL)
        assert section is not None, f"README has no quickstart step {step}"
        found = re.findall(r"^```bash\n(.*?)^```$", section.group(0), re.MULTILINE | re.DOTALL)
        assert found, f"README quickstart step {step} has no commands"
        blocks.extend(found)
    return "\n".join(blocks)


@pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="needs bash")
def test_readme_steps_2_and_3_end_in_a_triage_report(tmp_path: Path) -> None:
    clone = tmp_path / "review-ledger"
    (clone / "review_ledger").mkdir(parents=True)
    shutil.copy(REPO / "review_ledger" / "triage.py", clone / "review_ledger")
    shutil.copytree(REPO / "examples", clone / "examples")
    identity = ["-c", "user.name=Example", "-c", "user.email=example@example.invalid"]
    for args in (["init", "-q"], ["add", "."], [*identity, "commit", "-q", "-m", "Example"]):
        subprocess.run(["git", *args], cwd=clone, check=True, capture_output=True)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    runner = tmp_path / "runner.py"
    runner.write_text(RUNNER, encoding="utf-8")
    command = bin_dir / "review-ledger"
    command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{runner}" "$@"\n', encoding="utf-8")
    python = bin_dir / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    command.chmod(0o755)
    python.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in {"GITHUB_ACTIONS", "GEMINI_MODEL", "XAI_API_KEY"}}
    env |= {
        "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        "PYTHONPATH": str(REPO),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", quickstart_commands(2, 3)],
        cwd=clone, env=env, capture_output=True, text=True, check=False, timeout=60,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "REV-001: answered by gemini-3.8-flash" in result.stdout
    assert "CHK-001: answered by gemini-3.6-flash" in result.stdout, "the checker must be another model"
    report = (clone / "reviews/queue/answers/CHK-001.triage.md").read_text(encoding="utf-8")
    assert report in result.stdout
    assert "3 findings: 1 accepted" in report and "1 disputed" in report
