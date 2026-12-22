"""A provider is added in one place: ``PROVIDERS``. Nothing else may know providers by name."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from review_ledger import brief
from review_ledger._security import SecretFilter, attachment_policy
from review_ledger.providers import PROVIDERS, BriefError, gemini, grok, transport_module
from tests.test_brief import _FakeOkProvider

KEY = "synthetic-key-of-a-third-provider"


@pytest.fixture
def third(monkeypatch: pytest.MonkeyPatch) -> type:
    """Register a third provider that lives in its own module with its own transport functions."""
    module = ModuleType("third_provider")
    module.merge_chunks = lambda chunks: {"text": "".join(c["third"] for c in chunks)}  # type: ignore[attr-defined]
    module.render = lambda merged: (f"third: {merged['text']}\n", {})  # type: ignore[attr-defined]

    class ThirdProvider(_FakeOkProvider):
        name = "third"
        api_key_env = "THIRD_API_KEY"
        default_model_env = "THIRD_MODEL"

    ThirdProvider.__module__ = module.__name__
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setitem(PROVIDERS, "third", ThirdProvider)
    return ThirdProvider


def _attempt(tmp_path: Path, provider: str) -> tuple[Path, Path, Path]:
    """Write a complete attempt that has no rendered text yet, as an interrupted run leaves it."""
    answers = tmp_path / "answers"
    directory = answers / ".runs" / "REV-1" / "fingerprint"
    directory.mkdir(parents=True)
    attempt = directory / "attempt-1.json"
    attempt.write_text(json.dumps({
        "attempt_id": "1", "provider": provider, "input_fingerprint": "fingerprint",
        "chunks": [{"third": "a"}, {"third": "b"}], "answer_fields": {}, "rendered_text": None,
    }), encoding="utf-8")
    return directory, attempt, answers


def test_built_in_providers_find_their_own_module() -> None:
    assert transport_module("gemini") is gemini
    assert transport_module("grok") is grok
    assert transport_module("nonexistent") is None


def test_every_registered_provider_can_render_its_chunks() -> None:
    for name in PROVIDERS:
        module = transport_module(name)
        assert callable(module.merge_chunks), name
        assert callable(module.render), name


def test_stored_answer_is_rendered_by_the_provider_that_wrote_it(tmp_path: Path, third: type) -> None:
    directory, attempt, answers = _attempt(tmp_path, "third")
    brief._publish_attempt(directory, attempt, answers, "REV-1")
    assert (answers / "REV-1.md").read_text(encoding="utf-8").endswith("third: ab\n")


def test_stored_answer_of_an_unknown_provider_is_refused(tmp_path: Path) -> None:
    directory, attempt, answers = _attempt(tmp_path, "gone")
    with pytest.raises(BriefError, match="unknown provider 'gone'"):
        brief._publish_attempt(directory, attempt, answers, "REV-1")
    assert not (answers / "REV-1.md").exists()


def test_policy_accepts_every_registered_provider_and_no_other(tmp_path: Path, third: type) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    policy = tmp_path / "policy.json"
    for name in ("gemini", "grok", "third"):
        policy.write_text(json.dumps({"provider": name, "attachments": []}), encoding="utf-8")
        assert attachment_policy(policy, root)[0] == name
    for bad in ("nonexistent", "", 3, ["gemini"]):
        policy.write_text(json.dumps({"provider": bad, "attachments": []}), encoding="utf-8")
        with pytest.raises(BriefError, match="must be one of: gemini, grok, third"):
            attachment_policy(policy, root)


def test_keys_of_all_registered_providers_are_redacted(third: type) -> None:
    secrets = SecretFilter({"THIRD_API_KEY": KEY})
    assert KEY not in secrets.text(f"the answer repeats {KEY}")
    with pytest.raises(BriefError, match="configured API key"):
        secrets.check(f"a brief with {KEY}")
