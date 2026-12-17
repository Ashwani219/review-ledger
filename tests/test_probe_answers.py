"""Offline provider arithmetic checks."""

from unittest import TestCase, mock

from review_ledger.providers import gemini, grok


class ProbeAnswerTests(TestCase):
    def test_numeric_answer_must_stand_alone(self) -> None:
        for module, provider in ((gemini, gemini.GeminiProvider()), (grok, grok.GrokProvider())):
            for text in ("44", "The result is 44.", "144", "440", "44.5", "-44", "1.44"):
                with (
                    self.subTest(provider=provider.name, text=text),
                    mock.patch.object(module, "call", return_value={"data": [], "models": []}),
                    mock.patch.object(module, "_probe_call", return_value=({}, "200", 0, "")),
                    mock.patch.object(module, "render", return_value=(text, {})),
                ):
                    result = provider.probe({"attach": ["example"]}, "test", log=[], sleep=lambda _: None)
                    self.assertEqual(result.probes[0]["correct"], text in ("44", "The result is 44."))
