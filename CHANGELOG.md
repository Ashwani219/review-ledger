# Changelog

## Unreleased

- `brief probe --json` prints redacted probe results to stdout without requiring an output directory.

- A `critical` finding is escalated even when the checker agrees, so it never counts as accepted without a person.
- A triage report says so in its header when `--sample-size 0` turned the spot-check off.
- `triage scan` no longer reads `reviews/known-invalid.json` by default. Pass the allowlist with `--known`; a list inside `--root` or inside the Git work tree of a scanned directory is refused, so a change under review cannot add its own exceptions. A note is printed when the old default file is present.
- README explains where answers go in `--revision` mode.
- Exit code `3` (busy) now means every model tried was busy. A DNS, TLS or refused-connection failure, a malformed response, or one model that answered or rejected the request makes the brief fail with exit code `1`, so a setup problem is not retried forever.
- An HTTP `400` or `404` from one model tries the next fallback model.
- A file error on one brief is reported for that brief, and the queue goes on with the next one.
- Each attached file is framed by start and end lines with a fresh random tag, so a file cannot fake its own end.
- Briefs and attachments are opened without following symbolic links at any step.
- Control characters in model or file text are shown as escapes when printed, and triage Markdown cells drop them.
- `review-findings/1` and `review-checks/1` reject keys they do not define, and the exported JSON Schemas say `additionalProperties: false`.
- The triage report, Markdown and SARIF outputs pass the same secret redaction as scan output.
- A configured API key shorter than 16 characters (a placeholder such as `test`) is no longer treated as a secret, so ordinary words are not refused or blanked out.
- A stream line longer than 8 MiB ends the attempt instead of growing in memory.
- The queue lock moves to `$XDG_RUNTIME_DIR` when it is private to the user, and a lock owned by another user is reported.

## 0.1.1 (2026-12-15)

Small feature release.

- New `review-ledger triage schema` command prints JSON Schema Draft 2020-12 definitions for both record formats (#11, thanks @techkayacodes).
- Clearer test names and a fixed placeholder sentence in the example brief (#12, thanks @pragyaonherlaptop).
- README opens with a short pitch, badges and a sample triage, and installs from PyPI.
- README links are absolute, so they work on the PyPI project page.
- README adds Related tools and Contributing sections that point to the good first issues.
- The Grok provider's User-Agent reports the new version.

## 0.1.0 (2026-12-07)

- Provider-neutral Markdown brief runner (`review-ledger brief run`, `review-ledger brief probe`) with Gemini REST and Grok (xAI) Responses API transports, model fallback chains, wall-clock run budgets, and Git-ref deduplication (`--skip-same-as`).
- Immutable append-only attempt records with SHA-256 input provenance, manifest-backed recovery of interrupted writes, and explicit completion-state classification for complete, truncated, refused, and failed responses.
- Structured multi-reviewer triage (`review-ledger triage check`, `extract`, `triage`, `scan`, `answer`) for `review-findings/1` and `review-checks/1`, binding checks to exact findings-file SHA-256 and subject revision, with deterministic SHA-256-seeded spot-checks and a path-and-digest known-invalid allowlist.
- Security guardrails including external attachment allowlist policies, path-traversal and symlink blocking, credential pattern detection and response redaction, and hardened SHA-pinned GitHub Actions workflow templates.
