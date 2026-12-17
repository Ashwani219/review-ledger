"""SARIF 2.1.0 output for paired review records."""

from __future__ import annotations

import json
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

from review_ledger import __version__

_SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
_LEVELS = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note"}


def _locations(file_line: str) -> list[dict[str, Any]]:
    """Convert a validated file_line without resolving untrusted paths on disk."""
    name, _, lines = file_line.partition(":")
    path = PurePosixPath(name.replace("\\", "/"))
    if file_line == "none" or not path.parts or path.is_absolute() or ".." in path.parts:
        return []
    physical: dict[str, Any] = {"artifactLocation": {"uri": quote(str(path))}}
    if lines:
        start, _, end = lines.partition("-")
        physical["region"] = {"startLine": int(start)}
        if end:
            physical["region"]["endLine"] = int(end)
    return [{"physicalLocation": physical}]


def render_sarif(report: dict[str, Any]) -> str:
    """Render all triage findings, using stable verdict-based rules across reviews."""
    rules = {}
    results = []
    # Checker additions retain the original finding schema. Don't infer their origin
    # from extra fields supplied by a reviewer.
    entries = [(r, r["finding_verdict"], r["check"]) for r in report["rows"]]
    entries.extend((r, r["verdict"], "new finding from checker") for r in report["new_findings"])
    for row, verdict, status in entries:
        rule_id = f"review-ledger/{verdict}"
        rules[rule_id] = {"id": rule_id, "shortDescription": {"text": f"Review finding: {verdict}"}}
        results.append(
            {
                "ruleId": rule_id,
                "level": _LEVELS[row["severity"]],
                "message": {"text": f"{row['finding_id']} ({status}): {row['claim']}"},
                "locations": _locations(row["file_line"]),
                "properties": {key: row[key] for key in ("finding_id", "severity", "escalated")},
            }
        )
    driver = {"name": "review-ledger", "version": __version__, "rules": list(rules.values())}
    run = {"tool": {"driver": driver}, "results": results}
    return json.dumps({"$schema": _SCHEMA, "version": "2.1.0", "runs": [run]}, indent=2) + "\n"
