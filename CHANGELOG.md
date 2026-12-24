# Changelog

## Unreleased

## 0.4.0 (2026-12-24)

Many more kinds of keys and passwords are found before anything is sent to a provider, and a workflow can post its triage summary on the pull request. Two things to know before you upgrade:

- **A brief that was sent before can now be refused**, with exit code `2`, because an attachment holds something that looks like a credential. Harmless lines can be hit too:
  - database URLs with a test password, such as a `postgres://` address with the user `myuser` and the password `mypassword`. Here the length does not matter. Write `password`, `<password>` or `${PASSWORD}` in its place;
  - placeholders and test values, such as `auth_token = "this-is-a-placeholder-value"`, `Authorization: Bearer YOUR_ACCESS_TOKEN_HERE` or a UUID after `token:`. Use a value of fewer than 16 characters;
  - sometimes ordinary code, when a long name with a digit follows a word like `token`, such as `token = self.oauth2Client.accessToken`. There is no switch for a single line, so leave the file out.

  `triage check`, `triage scan` and `triage triage` use the same check and end with exit code `1` for a record that quotes such a line, also for one that passed before.
- Before you add `extra_deny_attach` to `config.json`, update everyone who runs that queue: 0.3.0 and older stop at the unknown key.

Record formats stay the same.

- Security: the credential check before sending also finds OpenAI, Anthropic, Slack, Stripe, SendGrid, GitLab, Hugging Face, PyPI and npm tokens, temporary AWS access keys, Google OAuth client secrets, JSON Web Tokens, `Authorization` headers, values of 20 or more characters with letters and digits after names such as `api_key`, `token`, `secret` and `password`, quoted or not, and passwords in connection URLs. Saved output shows `[REDACTED]` in their place ([#42](https://github.com/javadzareei/review-ledger/issues/42)).
- `review-ledger triage comment` posts the summary of one or more triage reports as one comment on the pull request and edits that comment on later runs. It needs only a `GITHUB_TOKEN` with `pull-requests: write`, sends no record, brief or attached file, and exits `3` when the token may not comment, as on a pull request from a fork. [examples/workflows/review-comment.yml](https://github.com/javadzareei/review-ledger/blob/main/examples/workflows/review-comment.yml) shows it in a workflow ([#23](https://github.com/javadzareei/review-ledger/issues/23)).
- `config.json` accepts `extra_deny_attach`, a list of patterns for more attachment paths that must never be sent. They only add to the built-in list ([#6](https://github.com/javadzareei/review-ledger/issues/6), by [@mdabydeen](https://github.com/mdabydeen)).
- The README shows a recording of the quick start.

## 0.3.0 (2026-12-23)

You can now start a review of your own code from file names, and stop a run at a token or cost limit. One new refusal can stop a brief that was sent before: replace the placeholder `<git-sha>` with the commit under review. Before you put a limit into `config.json`, update everyone who runs that queue: 0.2.2 and older stop at the unknown key. Record formats and exit codes stay the same.

- `brief new FILE...` writes both briefs of a review and its attachment policy from file names, offline.
- `brief run` can stop at a token or cost limit: `--max-tokens-per-run` and `--max-cost-usd`, or `max_tokens_per_run` and `max_cost_usd` in `config.json`. Gemini reports no cost, so a cost limit refuses its briefs.
- `brief run` refuses a brief that still has the `"<git-sha>"` placeholder before sending it, says where it wrote an answer, and says when nothing was due; the errors about attachments and the policy file name the file and what to do.
- An answer that was cut off now says which limit it reached, how much of it was thinking, and which settings of the brief to change. The example briefs and `brief new` use low thinking, a streamed answer and 32,768 output tokens, because 16,384 at medium thinking was too little for a real review and a long answer in one piece can hit the ten-minute limit.
- A streamed answer may take 600 seconds to start, as long as an answer in one piece. Before, it was given up after 240 seconds without data, also when the model was only slow to begin.
- Reading a brief no longer slows down badly on a front matter line with a very long run of spaces.

## 0.2.2 (2026-12-22)

More API keys are found before anything is sent to a provider, and the report commands no longer overwrite their own inputs. A long placeholder can now stop a brief or a triage run, see the first two entries.

- Security: the credential check before sending also finds quoted keys under longer names, such as `GEMINI_API_KEY="..."`, `geminiApiKey` or a quoted JSON name, and Google keys that end in a dash. A long placeholder such as `OPENAI_API_KEY="your-openai-api-key-goes-here"` is refused too; shorten it or leave the file out.
- The same check reads findings and checks records, so `triage check` and `triage scan` can refuse a record that quotes such a line and that they accepted before.
- `triage --md`, `--json` and `--sarif` and `extract -o` refuse an output path that resolves to an input record or another output, including through a symlink, before writing anything.
- The random spot-check draws only from findings that would otherwise be accepted, and the report says when there was none. Reports of the same records can name a different finding than before, and count one accepted finding fewer.
- `triage scan` accepts a `--known` list outside the `--root` tree, so the two flags work together.
- `triage scan` can write a JSON summary of record, pairing, escalation, known-invalid and error counts with `--summary-json PATH`.

## 0.2.1 (2026-12-22)

Answers you already paid for are kept, and exit codes and output are stricter. If a script retries on exit code `3`, read the second and third entries.

- `brief run` keeps a recorded answer and no longer sends the brief again when its inputs or `--revision` change. Add a new brief to review changed inputs.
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
- CI pins every GitHub Action to a commit, checks out without saved credentials, lints the workflows with zizmor and reports test coverage.

## 0.2.0 (2026-12-18)

Feature and hardening release. `triage scan` no longer reads `reviews/known-invalid.json` by default; pass `--known` to keep using it.

- `brief probe --json` prints redacted probe results to stdout without requiring an output directory.
- A `critical` finding is escalated even when the checker agrees, so it never counts as accepted without a person.
- A triage report says so in its header when `--sample-size 0` turned the spot-check off.
- `triage scan` no longer reads `reviews/known-invalid.json` by default. Pass the allowlist with `--known`; a list inside `--root` or inside the Git work tree of a scanned directory is refused, so a change under review cannot add its own exceptions. A note is printed when the old default file is present.
- README explains where answers go in `--revision` mode.
- `review-ledger triage triage --sarif results.sarif` also writes the findings as SARIF 2.1.0 for code scanning tools: critical and high findings become errors, medium findings warnings, low and info findings notes. It works with `--json`. (#38)
- `same_as` passes `--end-of-options` before the revision and path, so Git never reads a revision as an option. (#50)
- A review brief with a duplicate front matter key is rejected, and the error does not print the values. (#45)
- When a review file is rejected for a credential pattern, the error names the file and the rule without printing the match. (#36)
- A missing status reports the attempt file name and stops before a second call, and only a non-empty file counts as an answer, so a brief whose answer is a directory stays due. (#31)
- The Gemini and Grok arithmetic probes need the expected number on its own, so a reply such as 144 or 440 no longer passes just because it contains the expected digits. (#30)
- A trailing `null` finishReason no longer clears an earlier `STOP` in Gemini responses, and model listing follows page tokens, with an error after 10 pages. (#29)
- The Grok User-Agent takes its version from `review_ledger.__version__`. (#34)
- Tests and docs cover queue behaviour when `fcntl` is not available. (#32)
- Project files: issue forms, a pull request template, a governance document, a current status section in the roadmap, a pinned PyPI publish action, a weekly Dependabot check for GitHub Actions and a CONTRIBUTORS.md file.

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
