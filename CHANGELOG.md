# Changelog

## Unreleased

- `brief probe --json` prints redacted probe results to stdout without requiring an output directory.

- A `critical` finding is escalated even when the checker agrees, so it never counts as accepted without a person.
- A triage report says so in its header when `--sample-size 0` turned the spot-check off.
- `triage scan` no longer reads `reviews/known-invalid.json` by default. Pass the allowlist with `--known`; a list inside `--root` or inside the Git work tree of a scanned directory is refused, so a change under review cannot add its own exceptions. A note is printed when the old default file is present.
- README explains where answers go in `--revision` mode.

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
