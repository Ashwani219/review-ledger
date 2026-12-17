"""Offline SARIF validation against the OASIS 2.1.0 schema (see fixtures/SARIF-NOTICE.txt)."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft4Validator, FormatChecker

from review_ledger import __version__, cli, triage
from review_ledger._sarif import render_sarif
from tests.test_triage import CHECKS, FINDINGS

_RECORDS = Path(__file__).resolve().parents[1] / "examples" / "records"
_PAIR = ["triage", "triage", str(_RECORDS / "REV-001.findings.md"), str(_RECORDS / "CHK-001.checks.md")]
_SCHEMA = json.loads((Path(__file__).parent / "fixtures/sarif-schema-2.1.0.json").read_text(encoding="utf-8"))
_VALIDATOR = Draft4Validator(_SCHEMA, format_checker=FormatChecker())


def test_sarif_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Check the actual CLI file, including accepted, unverified and checker findings."""
    out, raw = tmp_path / "results.sarif", tmp_path / "report.json"
    assert cli.main([*_PAIR, "--sample-size", "0", "--sarif", str(out), "--json", str(raw)]) == 0
    report = json.loads(raw.read_bytes())
    assert capsys.readouterr().out == triage.render_md(report)
    doc = json.loads(out.read_bytes())
    _VALIDATOR.validate(doc)
    assert doc["$schema"] == _SCHEMA["id"]
    (run,) = doc["runs"]
    driver = run["tool"]["driver"]
    assert driver["name"] == "review-ledger" and driver["version"] == __version__
    results = run["results"]
    assert [r["level"] for r in results] == ["error", "note", "note", "note", "warning"]
    assert [r["properties"]["finding_id"] for r in results] == [
        row["finding_id"] for row in report["rows"] + report["new_findings"]
    ]
    assert len(driver["rules"]) == 4
    assert {rule["id"] for rule in driver["rules"]} == {r["ruleId"] for r in results}
    assert results[0]["ruleId"] == results[-1]["ruleId"] == "review-ledger/defect"
    assert "disagree" in results[0]["message"]["text"]
    assert results[0]["properties"]["escalated"] == ["disagreement"]
    assert results[2]["locations"][0]["physicalLocation"]["region"] == {"startLine": 90, "endLine": 105}
    assert results[3]["locations"] == []
    assert results[-1]["locations"] == [
        {"physicalLocation": {"artifactLocation": {"uri": "src/service.py"}, "region": {"startLine": 67}}}
    ]


def test_sarif_paths_and_empty_review() -> None:
    """Encode paths, never invent a line or emit a nonlocal URI, and allow clean reviews."""
    report = triage.triage(FINDINGS, "0" * 64, CHECKS, legacy=True)
    row = report["rows"][0]
    row.update(file_line="./src/a #%.py", severity="critical")
    report["rows"][1]["file_line"] = "../other.py:2"
    report["rows"][2]["file_line"] = "/absolute.py"
    doc = json.loads(render_sarif(report))
    _VALIDATOR.validate(doc)
    results = doc["runs"][0]["results"]
    assert results[0]["level"] == "error"
    assert results[0]["locations"] == [
        {"physicalLocation": {"artifactLocation": {"uri": "src/a%20%23%25.py"}}}
    ]
    assert results[1]["locations"] == results[2]["locations"] == []
    empty = json.loads(render_sarif({"rows": [], "new_findings": []}))
    _VALIDATOR.validate(empty)
    assert empty["runs"][0]["results"] == []


def test_sarif_refuses_collisions(tmp_path: Path) -> None:
    """An output cannot silently replace a record or another requested report."""
    record = tmp_path / "findings.md"
    original = Path(_PAIR[2]).read_bytes()
    record.write_bytes(original)
    assert cli.main([*_PAIR[:2], str(record), _PAIR[3], "--sarif", str(record)]) == 1
    assert record.read_bytes() == original
    out = tmp_path / "same"
    assert cli.main([*_PAIR, "--md", str(out), "--sarif", str(out)]) == 1
    assert not out.exists()
