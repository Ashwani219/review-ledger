"""The live provider check reads the README's quickstart and the example briefs, which may change."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from review_ledger import brief

from .test_readme_first_run import RUNNER

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/live_provider_briefs.py"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file(), reason="scripts/ is not in the source distribution")

IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def test_briefs_policies_and_models_come_from_the_quickstart(tmp_path):
    spec = importlib.util.spec_from_file_location("live_provider_briefs", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    root, out = tmp_path / "repo", tmp_path / "out"
    out.mkdir()
    shutil.copytree(REPO / "examples", root / "examples")
    shutil.copy(REPO / "README.md", root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "--allow-empty", "-m", "t"], cwd=root, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()

    queue = root / "reviews/queue/briefs"
    for week, file in enumerate(script.FILES):
        assert (REPO / file).is_file()
        assert script.write(out, week, root) == file
        meta, prompt = brief.parse_brief((queue / "REV-001.md").read_text(encoding="utf-8"))
        assert meta["attach"] == [file]
        assert head in prompt and "<git-sha>" not in prompt
        meta, _ = brief.parse_brief((queue / "CHK-001.md").read_text(encoding="utf-8"))
        assert meta["attach"] == ["reviews/queue/answers/REV-001.md", file]
        policy = json.loads((out / "policy-2.json").read_text())
        assert sorted(policy["attachments"]) == sorted(meta["attach"])
    models = (out / "models.txt").read_text().split()
    assert len(models) == 2 and models[0] != models[1]


@pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="needs bash")
def test_the_check_runs_in_actions_with_canned_answers(tmp_path):
    clone, out, bin_dir = tmp_path / "repo", tmp_path / "out", tmp_path / "bin"
    out.mkdir()
    bin_dir.mkdir()
    for directory in ("review_ledger", "examples", "scripts"):
        shutil.copytree(REPO / directory, clone / directory, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "README.md", clone)
    for args in (["init", "-q"], ["add", "."], [*IDENTITY, "commit", "-q", "-m", "t"]):
        subprocess.run(["git", *args], cwd=clone, check=True)
    (tmp_path / "runner.py").write_text(RUNNER, encoding="utf-8")
    python = bin_dir / "python"  # `python -m review_ledger`, with only the HTTP call replaced
    python.write_text(f'#!/bin/sh\nshift 2\nexec "{sys.executable}" "{tmp_path / "runner.py"}" "$@"\n')
    python.chmod(0o755)
    summary = tmp_path / "summary.md"
    env = {k: v for k, v in os.environ.items() if k not in {"GEMINI_MODEL", "XAI_API_KEY"}} | {
        "GEMINI_API_KEY": "canned-key", "GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "PYTHONPATH": str(clone),
        "TMPDIR": str(tmp_path),
    }
    subprocess.run([sys.executable, "scripts/live_provider_briefs.py", out], cwd=clone, env=env, check=True)

    result = subprocess.run(
        ["bash", "scripts/live_provider_check.sh", out],
        cwd=clone, env=env, capture_output=True, text=True, check=False, timeout=60,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "::warning::" not in result.stdout
    models = (out / "models.txt").read_text().split()
    report = summary.read_text(encoding="utf-8")
    assert f"- REV-001: answered by `{models[0]}`" in report
    assert f"- CHK-001: answered by `{models[1]}`" in report
    assert "3 findings: 1 accepted" in report
