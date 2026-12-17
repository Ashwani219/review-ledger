"""Critical findings stay with a person, and a turned-off spot-check is visible in the report."""

from __future__ import annotations

import copy
import hashlib
import json

from review_ledger import triage
from tests.test_triage import CHECKS, FINDINGS

F_SHA = hashlib.sha256(json.dumps(FINDINGS).encode()).hexdigest()


def _report(*, severity: str, sample_size: int = 0) -> dict:
    findings = copy.deepcopy(FINDINGS)
    findings["findings"][1]["severity"] = severity  # REV-9-F2, which the checker agrees with
    return triage.triage(findings, F_SHA, CHECKS, legacy=True, sample_size=sample_size)


def _row(report: dict, finding_id: str) -> dict:
    return next(r for r in report["rows"] if r["finding_id"] == finding_id)


def test_an_agreed_critical_finding_is_escalated() -> None:
    report = _report(severity="critical")
    row = _row(report, "REV-9-F2")
    assert row["check"] == "agree"
    assert any("critical finding" in reason for reason in row["escalated"])
    assert report["counts"]["accepted"] == 0
    assert "REV-9-F2" in triage.render_md(report).split("## Escalated", 1)[1].split("##", 1)[0]


def test_an_agreed_high_finding_is_still_accepted() -> None:
    report = _report(severity="high")
    assert _row(report, "REV-9-F2")["escalated"] == []
    assert report["counts"]["accepted"] == 1


def test_a_turned_off_spot_check_is_named_in_the_report() -> None:
    off = triage.render_md(_report(severity="low", sample_size=0))
    on = triage.render_md(_report(severity="low", sample_size=1))
    assert "Spot-check turned off" in off
    assert "Spot-check turned off" not in on


def test_an_allowlist_inside_the_scanned_git_tree_is_refused(tmp_path, capsys) -> None:
    import subprocess

    repo = tmp_path / "repo"
    (repo / "records").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    inside = repo / "known.json"
    outside = tmp_path / "known.json"
    for path in (inside, outside):
        path.write_text('{"records": []}', encoding="utf-8")

    assert triage.main(["scan", str(repo / "records"), "--known", str(inside)]) == 1
    assert "inside the reviewed repository" in capsys.readouterr().err
    assert triage.main(["scan", str(repo / "records"), "--known", str(outside)]) == 0
