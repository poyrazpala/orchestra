import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import patch

from core import providers


class ModelOptionsTests(unittest.TestCase):
    def test_codex_returns_visible_models_with_their_own_efforts(self):
        catalog = {"models": [
            {"slug": "solver", "visibility": "list",
             "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "ultra"}]},
            {"slug": "writer", "visibility": "list", "supported_reasoning_levels": []},
            {"slug": "hidden", "visibility": "hide"},
        ]}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CODEX_HOME=tmp):
            (Path(tmp) / "models_cache.json").write_text(json.dumps(catalog))
            self.assertEqual(providers.model_options("codex"), [
                {"model": "solver", "efforts": ["medium", "ultra"]},
                {"model": "writer", "efforts": []},
            ])
            self.assertEqual(providers.list_models("codex"),
                             "Codex yerel model kataloğu\nsolver (medium, ultra)\nwriter")

    def test_codex_recovers_from_a_broken_cache_using_bundled_metadata(self):
        bundled = {"models": [{"slug": "bundled", "visibility": "list",
                               "supported_reasoning_levels": [{"effort": "low"}]}]}
        result = CompletedProcess(["codex"], 0, json.dumps(bundled), "")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CODEX_HOME=tmp), \
                patch("core.providers._executable", return_value="codex"), \
                patch("core.providers._invoke", return_value=result):
            (Path(tmp) / "models_cache.json").write_text("corrupt")
            self.assertEqual(providers.model_options("codex"),
                             [{"model": "bundled", "efforts": ["low"]}])

    def test_antigravity_reads_slugs_from_plain_and_bulleted_catalog_entries(self):
        result = CompletedProcess(["agy"], 0, "Available models:\nGemini (gemini-test)\n"
                                  "- Gemini Pro (Preview) (gemini-pro-v2)\n", "")
        with patch("core.providers._executable", return_value="agy"), \
                patch("core.providers._invoke", return_value=result):
            self.assertEqual(providers.model_options("antigravity"), [
                {"model": "gemini-test", "efforts": ["low", "medium", "high", "xhigh", "max"]},
                {"model": "gemini-pro-v2", "efforts": ["low", "medium", "high", "xhigh", "max"]},
            ])

    def test_unreadable_antigravity_catalog_reports_error(self):
        result = CompletedProcess(["agy"], 0, "No models available", "")
        with patch("core.providers._executable", return_value="agy"), \
                patch("core.providers._invoke", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "Antigravity"):
                providers.model_options("antigravity")

    def test_antigravity_picker_lists_pinned_variants_without_an_effort_prompt(self):
        result = CompletedProcess(["agy"], 0, "gemini-4-neon-high  Gemini 4 Neon (High)\n"
                                  "Claude Sonnet 5.5 (Low)\nOrchestrator (Argon)\n", "")
        with patch("core.providers._executable", return_value="agy"), \
                patch("core.providers._invoke", return_value=result):
            self.assertEqual(providers.model_options("antigravity"), [
                {"model": "gemini-4-neon-high", "efforts": []},
                {"model": "Claude Sonnet 5.5 (Low)", "efforts": []},
                {"model": "Orchestrator (Argon)", "efforts": []},
            ])

    def test_claude_says_which_version_an_alias_stands_for(self):
        rows = [{"value": "default", "displayName": "Default"}, {"value": "opus", "displayName": "Opus 5.6"},
                {"value": "claude-opus-5-5", "displayName": "Opus 5.5"}, {"value": "haiku", "displayName": None}]
        greeting = {"type": "control_response", "response": {"response": {"models": rows}}}
        result = CompletedProcess(["claude"], 0, 'no JSON\n{"type": "system"}\n' + json.dumps(greeting), "")
        with patch("core.providers._executable", return_value="claude"), \
                patch("core.providers._invoke", return_value=result) as invoke:
            self.assertEqual(providers.claude_names(),
                             {"default": "Default", "opus": "Opus 5.6", "claude-opus-5-5": "Opus 5.5"})
            options = providers.model_options("claude")
            self.assertEqual([option["model"] for option in options], ["fable", "opus", "sonnet", "haiku"])
            self.assertEqual(options[1], {"model": "opus", "efforts": ["low", "medium", "high", "xhigh", "max"],
                                          "name": "Opus 5.6"})
            self.assertIn("\nopus = Opus 5.6 (low, medium", providers.list_models("claude"))
        self.assertEqual(json.loads(invoke.call_args.kwargs["prompt"])["request"], {"subtype": "initialize"})

    def test_claude_offers_its_aliases_when_it_names_no_versions(self):
        for output in ("", '{"type": "control_response", "response": {"error": "old"}}',
                       '{"type": "control_response", "response": {"response": {"models": ["opus"]}}}'):
            with patch("core.providers._executable", return_value="claude"), \
                    patch("core.providers._invoke", return_value=CompletedProcess(["claude"], 1, output, "")):
                self.assertEqual(providers.model_options("claude")[1],
                                 {"model": "opus", "efforts": ["low", "medium", "high", "xhigh", "max"]})
                self.assertIn("\nopus (low, medium", providers.list_models("claude"))
        with patch("core.providers._executable", return_value="claude"), \
                patch("core.providers._invoke", side_effect=RuntimeError("claude 30 saniye içinde yanıt vermedi.")):
            self.assertEqual(providers.claude_names(), {})
        with patch("core.providers._executable", side_effect=RuntimeError("claude komutu bulunamadı.")), \
                self.assertRaises(RuntimeError):
            providers.model_options("claude")

    def test_opencode_lists_models_without_efforts_and_deduplicates(self):
        result = CompletedProcess(
            ["opencode"],
            0,
            "opencode/big-pickle\nopencode/deepseek-v4.1-flash-free\nopencode/big-pickle\n",
            "",
        )
        with patch("core.providers._executable", return_value="opencode"), \
                patch("core.providers._invoke", return_value=result):
            self.assertEqual(providers.model_options("opencode"), [
                {"model": "opencode/big-pickle", "efforts": []},
                {"model": "opencode/deepseek-v4.1-flash-free", "efforts": []},
            ])
            self.assertEqual(
                providers.list_models("opencode"),
                "opencode/big-pickle\nopencode/deepseek-v4.1-flash-free\nopencode/big-pickle",
            )

    def test_unreadable_opencode_catalog_reports_error(self):
        result = CompletedProcess(["opencode"], 0, "No models available", "")
        with patch("core.providers._executable", return_value="opencode"), \
                patch("core.providers._invoke", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "OpenCode"):
                providers.model_options("opencode")
