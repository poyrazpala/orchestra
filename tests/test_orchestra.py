import tests  # Must stay first: isolates settings, tools and the network.

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1] / "orchestra"
FAKE = '''import json, os, pathlib, sys
args = sys.argv[1:]
if args == ["models"]:
    if pathlib.Path(sys.argv[0]).stem == "opencode":
        print(os.environ.get("TEST_OPENCODE_CATALOG", "opencode/big-pickle\\nopencode/mimo-v2.6-flash-free"))
    else:
        print(os.environ.get("TEST_AGY_CATALOG", "Gemini (gemini-test)"))
    sys.exit(0)
model = args[args.index("--model") + 1]
if pathlib.Path(sys.argv[0]).stem == "codex":
    prompt = sys.stdin.read()
    if "hazir_gorevler" in prompt:
        pathlib.Path("planner-prompt").write_text(prompt)
        pathlib.Path("planner-args").write_text(json.dumps(args))
        fixture = pathlib.Path("planner-result")
        output = fixture.read_text() if fixture.exists() else json.dumps({"tasks": [{"id": "incele", "prompt": "Dosyaları incele"}]})
    elif model == "supervisor":
        with open("reviews", "a") as log:
            print(json.dumps([args[args.index("resume") + 1] if "resume" in args else None, prompt]), file=log)
        print(json.dumps({"type": "thread.started", "thread_id": "codex-chief"}))
        output = os.environ["TEST_REVIEW"]
        if output == "crash":
            sys.exit(1)
    elif model == "ui":
        assert "--json" in args
        print(json.dumps({"type": "item.completed", "item": {
            "type": "mcp_tool_call", "server": "cua_repl", "tool": "js",
            "status": os.environ.get("TEST_UI_STATUS", "failed"),
        }}))
        output = "UI_OK\\nSettings visible"
    elif "fail-me" in prompt:
        sys.exit(42)
    else:
        output = model + " cevap"
    pathlib.Path(args[args.index("--output-last-message") + 1]).write_text(output)
elif pathlib.Path(sys.argv[0]).stem == "opencode":
    assert args[0] == "run" and "--format" in args and args[args.index("--format") + 1] == "json"
    assert "--archived" in args
    prompt = args[args.index("--") + 1]
    if "fail-limit" in prompt:
        print(json.dumps({"type": "error", "error": {"type": "provider.free-limit", "message": "Free usage limit reached."}}))
        sys.exit(1)
    mode = "auto" if "--auto" in args else "manual"
    print(json.dumps({"type": "step_start", "part": {"type": "step-start"}}))
    print(json.dumps({"type": "text", "part": {"type": "text", "text": f"{model} ({mode}) cevap"}}))
else:
    assert "--sandbox" in args
    mode = args[args.index("--mode") + 1]
    prompt = args[args.index("-p") + 1]
    if args[args.index("--output-format") + 1] == "stream-json":
        assert mode == "plan"
        with open("reviews", "a") as log:
            print(json.dumps([args[args.index("--conversation") + 1] if "--conversation" in args else None, prompt]), file=log)
        print(json.dumps({"event": "init", "conversation_id": "agy-chief"}))
        print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": os.environ["TEST_REVIEW"]}}))
    elif "UI_OK" in prompt:
        print(json.dumps({"status": "SUCCESS", "response": os.environ.get("TEST_AGY_UI_RESPONSE", "UI tool unavailable")}))
    elif mode == "auto":
        pathlib.Path("agy-write-result").write_text("workspace edit authorized")
        print(json.dumps({"status": "SUCCESS", "response": model + " wrote files"}))
    else:
        assert mode == "plan"
        assert not pathlib.Path("private.txt").exists()
        assert pathlib.Path("allowed.txt").read_text() == "authorized"
        assert "astra-test cevap" in prompt
        print(json.dumps({"status": "SUCCESS", "response": model + " cevap"}))
'''


class TerminalCase(unittest.TestCase):
    """Runs the command line in a workspace whose codex, agy and opencode are fakes."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.plan = self.workspace / "task.json"
        self.env = dict(
            os.environ, PATH=f"{self.workspace}{os.pathsep}{os.environ['PATH']}",
            PYTHONDONTWRITEBYTECODE="1",
        )
        for name in ("codex", "agy", "opencode"):
            tests.program(self.workspace / name, FAKE)
        tests.program(self.workspace / "claude", tests.CLAUDE)
        (self.workspace / "allowed.txt").write_text("authorized")
        (self.workspace / "private.txt").write_text("private")

    def invoke(self, *args, inputs=None):
        return subprocess.run(
            [sys.executable, str(CLI), *args], cwd=self.workspace, env=self.env,
            input=inputs, text=True, capture_output=True, timeout=15,
        )

    def save(self, tasks):
        self.plan.write_text(json.dumps({"tasks": tasks}))

    def summary(self):
        path, = self.workspace.glob(".orchestra/runs/*/summary.json")
        return json.loads(path.read_text())

    def role_plan(self, assignments, tasks, *flags):
        (self.workspace / "planner-result").write_text(json.dumps({"tasks": tasks}))
        return self.invoke("plan", str(self.plan), "Repo incele", "--role-models", json.dumps(assignments), *flags)


class TerminalFlow(TerminalCase):
    def test_selected_models_and_cross_provider_dependency(self):
        self.save([
            {"id": "review", "provider": "antigravity", "model": "gemini-test",
             "prompt": "Review", "depends_on": ["analysis"], "files": ["allowed.txt"]},
            {"id": "analysis", "provider": "codex", "model": "astra-test", "prompt": "Analyze"},
        ])
        result = self.invoke("run", str(self.plan))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.summary()["tasks"]["review"]["status"], "success")
        path, = self.workspace.glob(".orchestra/runs/*/review.txt")
        self.assertEqual(path.read_text().strip(), "gemini-test cevap")

    def test_unavailable_gemini_model_fails_without_running_another_model(self):
        self.save([
            {"id": "review", "provider": "antigravity", "model": "gemini-test-extra",
             "prompt": "Review"},
        ])
        result = self.invoke("run", str(self.plan))
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("kataloğunda bulunamadı", self.summary()["tasks"]["review"]["detail"])
        self.assertFalse(list(self.workspace.glob(".orchestra/runs/*/review.txt")))

    def test_failed_dependency_blocks_only_its_dependents(self):
        self.save([
            {"id": "failed", "provider": "codex", "model": "astra-test", "prompt": "fail-me"},
            {"id": "blocked", "provider": "codex", "model": "astra-test", "prompt": "Review",
             "depends_on": ["failed"]},
            {"id": "independent", "provider": "codex", "model": "sol-test", "prompt": "Write"},
        ])
        result = self.invoke("run", str(self.plan))
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertEqual(
            {key: task["status"] for key, task in self.summary()["tasks"].items()},
            {"failed": "failed", "blocked": "blocked", "independent": "success"},
        )

    def test_dry_run_rejects_cycles_without_creating_a_run(self):
        self.save([
            {"id": "first", "provider": "codex", "model": "astra-test", "prompt": "Analyze",
             "depends_on": ["second"]},
            {"id": "second", "provider": "codex", "model": "sol-test", "prompt": "Write",
             "depends_on": ["first"]},
        ])
        result = self.invoke("run", str(self.plan), "--dry-run")
        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        self.assertIn("döngü", result.stderr.lower())
        self.assertFalse((self.workspace / ".orchestra").exists())

    def test_codex_plans_then_terminal_configures_a_gemini_task(self):
        result = self.invoke("plan", str(self.plan), "Repo incele")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        result = self.invoke("configure", str(self.plan), inputs="antigravity\ngemini-test\n")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        task, = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual((task["id"], task["provider"], task["model"]),
                         ("incele", "antigravity", "gemini-test"))
        dry_run = self.invoke("run", str(self.plan), "--dry-run")
        self.assertEqual(dry_run.returncode, 0, dry_run.stderr)
        self.assertIn("gemini-test", dry_run.stdout)
        self.assertFalse((self.workspace / ".orchestra").exists())

    def supervised_plan(self):
        chief = {"provider": "codex", "model": "supervisor", "effort": "high"}
        worker = {"provider": "codex", "model": "worker"}
        result = self.role_plan({"chief": chief, "reasoning": worker}, [
            {"id": "first", "role": "reasoning", "prompt": "Inspect"},
            {"id": "next", "role": "reasoning", "prompt": "Explain", "depends_on": ["first"]},
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.plan.read_text())["chief"], chief)
        args = json.loads((self.workspace / "planner-args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "supervisor")
        self.assertIn('model_reasoning_effort="high"', args)

    def test_overriding_planner_keeps_chief_and_ui_role_out_of_fallback(self):
        chief = {"provider": "codex", "model": "supervisor", "effort": "high"}
        result = self.role_plan({"chief": chief}, [
            {"id": "ui", "role": "computer_use", "prompt": "Inspect", "fallback_eligible": True},
        ], "--model", "explicit", "--antigravity-fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.plan.read_text())
        self.assertEqual(plan["chief"], chief)
        self.assertEqual(plan["tasks"][0]["provider"], "codex")
        args = json.loads((self.workspace / "planner-args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "explicit")
        self.assertNotIn('model_reasoning_effort="high"', args)
        preview = self.invoke("run", str(self.plan), "--dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("Chief  codex/supervisor", preview.stdout)
        self.assertFalse((self.workspace / ".orchestra").exists())

    def reviews(self):
        """The session and the message of every review that the fake Chief has done."""
        return [json.loads(line) for line in (self.workspace / "reviews").read_text().splitlines()]

    def test_chief_approval_releases_dependent_task(self):
        self.supervised_plan()
        self.env["TEST_REVIEW"] = json.dumps({"approved": True, "feedback": "Verified"})
        result = self.invoke("run", str(self.plan))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        for task in self.summary()["tasks"].values():
            self.assertTrue(task["review"]["approved"])
            self.assertEqual(task["status"], "success")
        (first_session, first), (next_session, later) = self.reviews()
        self.assertEqual((first_session, next_session), (None, "codex-chief"))
        self.assertIn("Repo incele", first)
        # The same session has already seen the goal and the first result.
        self.assertNotIn("Repo incele", later)
        self.assertNotIn("Inspect", later)
        self.assertIn("Explain", later)
        self.assertIn("worker cevap", later)

    def test_review_after_a_failed_one_starts_a_new_session(self):
        chief, worker = ({"provider": "codex", "model": name} for name in ("supervisor", "worker"))
        self.role_plan({"chief": chief, "reasoning": worker}, [
            {"id": name, "role": "reasoning", "prompt": "Inspect"} for name in ("one", "two")
        ])
        self.env["TEST_REVIEW"] = "crash"
        self.assertEqual(self.invoke("run", str(self.plan)).returncode, 1)
        self.assertEqual([task["status"] for task in self.summary()["tasks"].values()], ["failed", "failed"])
        for session, message in self.reviews():
            self.assertIsNone(session)
            self.assertIn("Repo incele", message)

    def test_chief_rejection_blocks_dependent_task(self):
        self.supervised_plan()
        self.env["TEST_REVIEW"] = json.dumps({"approved": False, "feedback": "Missing evidence"})
        result = self.invoke("run", str(self.plan))
        self.assertEqual(result.returncode, 1)
        tasks = self.summary()["tasks"]
        self.assertIn("Missing evidence", tasks["first"]["detail"])
        self.assertEqual(tasks["next"]["status"], "blocked")

    def test_invalid_chief_response_cannot_approve(self):
        self.supervised_plan()
        self.env["TEST_REVIEW"] = '{"approved":"false","feedback":"missing"}'
        self.assertEqual(self.invoke("run", str(self.plan)).returncode, 1)
        self.assertEqual(self.summary()["tasks"]["next"]["status"], "blocked")

    def test_computer_use_requires_tool_success_even_if_agent_claims_success(self):
        self.save([{"id": "ui", "role": "computer_use", "provider": "codex",
                    "model": "ui", "prompt": "Check settings"}])
        failed = self.invoke("run", str(self.plan))
        self.assertEqual(failed.returncode, 1)
        self.assertIn("cua_repl", failed.stdout)
        self.env["TEST_UI_STATUS"] = "completed"
        passed = self.invoke("run", str(self.plan))
        self.assertEqual(passed.returncode, 0, passed.stderr + passed.stdout)
        path, = self.workspace.glob(".orchestra/runs/*/ui.txt")
        self.assertEqual(path.read_text(), "Settings visible")

    def test_role_models_apply_to_matching_tasks_and_preview(self):
        selected = {"provider": "antigravity", "model": "gemini-test", "effort": "high"}
        result = self.role_plan({"debugging": selected}, [
            {"id": "cause", "prompt": "Tanı koy", "role": "debugging"},
            {"id": "fix", "prompt": "Düzelt", "role": "execution", "kind": "writing",
             "depends_on": ["cause"], "write": True},
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        first, second = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual({key: first[key] for key in selected}, selected)
        self.assertEqual(first["role"], "debugging")
        self.assertEqual((second["provider"], second["model"], second["depends_on"], second["write"]),
                         ("codex", "gpt-6.2-sol", ["cause"], True))
        for role in ("reasoning", "execution", "debugging", "testing"):
            self.assertIn(role, (self.workspace / "planner-prompt").read_text())
        preview = self.invoke("run", str(self.plan), "--dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("debugging", preview.stdout)
        self.assertIn("high", preview.stdout)

    def test_invalid_role_selection_never_calls_planner(self):
        for selection in ([], {"unknown": {}}, {"testing": {}},
                          {"testing": {"provider": "agy", "model": "gemini"}},
                          {"testing": {"provider": "codex", "model": "bad model"}},
                          {"testing": {"provider": "antigravity", "model": "gemini", "effort": "ultra"}},
                          {"testing": {"provider": "codex", "model": "valid", "write": False}}):
            with self.subTest(selection=selection):
                result = self.role_plan(selection, [])
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Hata", result.stderr)
                self.assertFalse((self.workspace / "planner-prompt").exists())

    def test_role_models_accept_research_and_image_generation(self):
        assignments = {
            "research": {"provider": "codex", "model": "research-test", "effort": "high"},
            "image_generation": {"provider": "codex", "model": "image-test"},
        }
        result = self.role_plan(assignments, [
            {"id": "sources", "role": "research", "prompt": "Kaynakları araştır"},
            {"id": "illustration", "role": "image_generation", "prompt": "Bir görsel üret"},
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        tasks = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual([(task["role"], task["provider"], task["model"], task.get("effort")) for task in tasks], [
            ("research", "codex", "research-test", "high"),
            ("image_generation", "codex", "image-test", None),
        ])

    def test_fallback_keeps_unassigned_research_and_image_generation_on_codex(self):
        result = self.role_plan({}, [
            {"id": "sources", "role": "research", "prompt": "Find sources", "fallback_eligible": True},
            {"id": "illustration", "role": "image_generation", "prompt": "Generate an image",
             "fallback_eligible": True},
        ], "--antigravity-fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        tasks = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual([(task["provider"], task["model"]) for task in tasks], [
            ("codex", "gpt-6.2-astra"), ("codex", "gpt-6.2-astra"),
        ])

    def test_role_mode_allows_explicit_antigravity_execution_writes(self):
        selection = {"execution": {"provider": "antigravity", "model": "gemini-test"}}
        missing = self.role_plan(selection, [{"id": "fix", "prompt": "Düzelt"}])
        self.assertEqual(missing.returncode, 2, missing.stderr)
        self.assertIn("rol", missing.stderr)
        self.assertFalse(self.plan.exists())

        result = self.role_plan(selection, [{"id": "fix", "role": "execution", "prompt": "Düzelt",
                                             "write": True}])
        self.assertEqual(result.returncode, 0, result.stderr)
        task, = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual((task["provider"], task["write"]), ("antigravity", True))
        run = self.invoke("run", str(self.plan))
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual((self.workspace / "agy-write-result").read_text(), "workspace edit authorized")

        self.plan.unlink()
        rejected = self.role_plan(selection, [{"id": "fix", "role": "execution", "prompt": "Düzelt",
                                               "write": True, "files": ["allowed.txt"]}])
        self.assertEqual(rejected.returncode, 2, rejected.stderr)
        self.assertIn("files", rejected.stderr)

    def test_json_models_and_legacy_catalog(self):
        result = self.invoke("models", "antigravity", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        option, = json.loads(result.stdout)
        self.assertEqual(option["model"], "gemini-test")
        self.assertIsInstance(option["efforts"], list)
        self.assertEqual(self.invoke("models", "antigravity").stdout.strip(), "Gemini (gemini-test)")

    def test_fallback_uses_catalog_by_role_and_keeps_writes_and_explicit_antigravity(self):
        self.env["TEST_AGY_CATALOG"] = "Pro (gemini-3-pro)\nFlash (gemini-3-flash)\nSonnet (claude-sonnet-4)"
        assignments = {
            "reasoning": {"provider": "codex", "model": "astra", "effort": "ultra"},
            "testing": {"provider": "codex", "model": "sol", "effort": "high"},
            "debugging": {"provider": "antigravity", "model": "gemini-3-pro"},
        }
        drafts = [{"id": role, "role": role, "prompt": role, "fallback_eligible": True} for role in
                  ("reasoning", "testing", "execution", "debugging")]
        drafts.append({"id": "fix", "role": "execution", "prompt": "fix", "write": True,
                       "depends_on": ["debugging"]})
        result = self.role_plan(assignments, drafts, "--antigravity-fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        tasks = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual([(task["provider"], task["model"]) for task in tasks], [
            ("codex", "astra"), ("codex", "sol"),
            ("antigravity", "gemini-3-flash"), ("antigravity", "gemini-3-pro"),
            ("codex", "astra")])
        self.assertEqual(tasks[0]["effort"], "ultra")
        self.assertEqual(tasks[1]["effort"], "high")
        self.assertEqual(tasks[-1]["depends_on"], ["debugging"])
        self.assertTrue(all("files" not in task for task in tasks))
        self.assertIn("gemini-3-flash", result.stderr)
        self.assertNotIn("reasoning  codex", result.stderr)

    def test_reasoning_role_selects_the_planner_model_and_effort(self):
        selection = {"reasoning": {"provider": "codex", "model": "reason-test", "effort": "high"}}
        result = self.role_plan(selection, [{"id": "t", "role": "reasoning", "prompt": "think"}])
        self.assertEqual(result.returncode, 0, result.stderr)
        args = json.loads((self.workspace / "planner-args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "reason-test")
        self.assertIn('model_reasoning_effort="high"', args)

    def test_explicit_model_beats_reasoning_role_and_antigravity_reasoning_uses_default(self):
        selection = {"reasoning": {"provider": "codex", "model": "reason-test", "effort": "high"}}
        result = self.role_plan(selection, [{"id": "t", "role": "reasoning", "prompt": "think"}],
                                "--model", "explicit-test")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = json.loads((self.workspace / "planner-args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "explicit-test")
        self.assertNotIn('model_reasoning_effort="high"', args)
        self.plan.unlink()
        selection = {"reasoning": {"provider": "antigravity", "model": "gemini-test"}}
        result = self.role_plan(selection, [{"id": "t", "role": "reasoning", "prompt": "think"}])
        self.assertEqual(result.returncode, 0, result.stderr)
        args = json.loads((self.workspace / "planner-args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "gpt-6.2-astra")

    def test_fallback_reports_unavailable_catalog_and_preserves_choice(self):
        self.env["TEST_AGY_CATALOG"] = ""
        result = self.role_plan({"testing": {"provider": "codex", "model": "sol"}},
                                [{"id": "think", "role": "reasoning", "prompt": "think", "fallback_eligible": True}],
                                "--antigravity-fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Uyarı", result.stderr)
        task, = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual((task["provider"], task["model"]), ("codex", "gpt-6.2-astra"))

    def test_fallback_can_run_without_saved_roles_using_available_second_choices(self):
        drafts = [{"id": "analyze", "role": "reasoning", "prompt": "analyze", "fallback_eligible": True},
                  {"id": "test", "role": "testing", "prompt": "test", "fallback_eligible": True}]
        (self.workspace / "planner-result").write_text(json.dumps({"tasks": drafts}))
        for catalog, expected in (("Pro (gemini-3-pro)", "gemini-3-pro"),
                                  ("Sonnet (claude-sonnet-4)", "claude-sonnet-4")):
            with self.subTest(catalog=catalog):
                self.env["TEST_AGY_CATALOG"] = catalog
                result = self.invoke("plan", str(self.plan), "review", "--antigravity-fallback")
                self.assertEqual(result.returncode, 0, result.stderr)
                tasks = json.loads(self.plan.read_text())["tasks"]
                self.assertEqual([task["model"] for task in tasks], [expected, expected])
                self.plan.unlink()

    def test_fallback_keeps_workspace_inspection_and_local_tests_on_codex(self):
        drafts = [
            {"id": "inspect", "role": "debugging", "prompt": "Read project files"},
            {"id": "test", "role": "testing", "prompt": "Run local tests", "fallback_eligible": False},
            {"id": "review", "role": "testing", "prompt": "Review the test output", "depends_on": ["test"],
             "fallback_eligible": True},
        ]
        result = self.role_plan({}, drafts, "--antigravity-fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        inspect, test, review = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual([task["provider"] for task in (inspect, test, review)],
                         ["codex", "codex", "antigravity"])
        self.assertEqual(review["depends_on"], ["test"])
        self.assertNotIn("files", review)
        self.assertIn("fallback_eligible", (self.workspace / "planner-prompt").read_text())

    def test_fallback_rejects_malformed_eligibility(self):
        result = self.role_plan({}, [{"id": "test", "role": "testing", "prompt": "Run tests",
                                      "fallback_eligible": "false"}], "--antigravity-fallback")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("fallback_eligible", result.stderr)
        self.assertFalse(self.plan.exists())

    def test_antigravity_roles_lifecycle_and_model_pause(self):
        self.env["ORCHESTRA_HOME"] = str(self.workspace / "orchestra-home")
        self.env["CODEX_HOME"] = str(self.workspace / "codex-home")

        initial = self.invoke("roles", "--json", "show")
        self.assertEqual(initial.returncode, 0, initial.stderr)
        self.assertEqual(json.loads(initial.stdout), {"active": False, "paused_by": None, "roles": {}})

        # Resuming with no saved roles fails cleanly.
        empty_resume = self.invoke("roles", "resume")
        self.assertEqual(empty_resume.returncode, 2)

        # Assign bidirectional roles (codex for execution, antigravity for reasoning).
        set_exec = self.invoke("roles", "--json", "set", "execution", "codex", "gpt-5.4", "--effort", "high")
        self.assertEqual(set_exec.returncode, 0, set_exec.stderr)
        state = json.loads(set_exec.stdout)
        self.assertTrue(state["active"])
        self.assertIsNone(state["paused_by"])
        self.assertEqual(state["roles"]["execution"], {"provider": "codex", "model": "gpt-5.4", "effort": "high"})
        self.assertFalse((self.workspace / "codex-home" / "orchestra-role-models.json").exists())

        set_reason = self.invoke("roles", "--json", "set", "reasoning", "antigravity", "gemini-pro")
        self.assertEqual(set_reason.returncode, 0, set_reason.stderr)

        # Pausing via /model keeps saved roles intact while deactivating Orchestra.
        paused = self.invoke("roles", "--json", "pause", "--reason", "model")
        self.assertEqual(paused.returncode, 0, paused.stderr)
        paused_state = json.loads(paused.stdout)
        self.assertFalse(paused_state["active"])
        self.assertEqual(paused_state["paused_by"], "model")
        self.assertEqual(set(paused_state["roles"]), {"execution", "reasoning"})

        shown = self.invoke("roles", "show")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("Duraklatıldı (/model seçimi)", shown.stdout)

        # Resuming re-activates Orchestra with saved roles preserved.
        resumed = self.invoke("roles", "--json", "resume")
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        resumed_state = json.loads(resumed.stdout)
        self.assertTrue(resumed_state["active"])
        self.assertIsNone(resumed_state["paused_by"])
        self.assertEqual(set(resumed_state["roles"]), {"execution", "reasoning"})

        # Unsetting one role keeps the other active; clear resets everything.
        unset = self.invoke("roles", "--json", "unset", "reasoning")
        self.assertEqual(unset.returncode, 0, unset.stderr)
        self.assertEqual(set(json.loads(unset.stdout)["roles"]), {"execution"})

        cleared = self.invoke("roles", "--json", "clear")
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        self.assertEqual(json.loads(cleared.stdout), {"active": False, "paused_by": None, "roles": {}})

    def test_claude_is_refused_for_work_that_needs_tools_it_does_not_have(self):
        self.env["ORCHESTRA_HOME"] = str(self.workspace / "orchestra-home")
        for role in ("chief", "execution", "research"):
            result = self.invoke("roles", "set", role, "claude", "opus", "--effort", "xhigh")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"`{role}` | `claude` | `opus` (Opus 5.6) | `xhigh` |", result.stdout)
        for role in ("image_generation", "computer_use"):
            with self.subTest(role=role):
                self.assertIn("Claude kullanılamaz", self.invoke("roles", "set", role, "claude", "opus").stderr)
                self.save([{"id": "a", "provider": "claude", "model": "opus", "role": role, "prompt": "p"}])
                self.assertIn("a için Claude kullanılamaz", self.invoke("run", str(self.plan), "--dry-run").stderr)

    def test_opencode_models_execution_only_roles_and_task_execution(self):
        self.env["ORCHESTRA_HOME"] = str(self.workspace / "orchestra-home")

        models_json = self.invoke("models", "opencode", "--json")
        self.assertEqual(models_json.returncode, 0, models_json.stderr)
        self.assertEqual(json.loads(models_json.stdout), [
            {"model": "opencode/big-pickle", "efforts": []},
            {"model": "opencode/mimo-v2.6-flash-free", "efforts": []},
        ])

        # OpenCode is allowed for execution without effort.
        set_exec = self.invoke("roles", "--json", "set", "execution", "opencode", "opencode/big-pickle")
        self.assertEqual(set_exec.returncode, 0, set_exec.stderr)
        self.assertEqual(
            json.loads(set_exec.stdout)["roles"]["execution"],
            {"provider": "opencode", "model": "opencode/big-pickle"},
        )

        # OpenCode is rejected for non-execution roles and with effort.
        for bad_args in (
            ("roles", "set", "reasoning", "opencode", "opencode/big-pickle"),
            ("roles", "set", "debugging", "opencode", "opencode/big-pickle"),
            ("roles", "set", "execution", "opencode", "opencode/big-pickle", "--effort", "high"),
        ):
            with self.subTest(bad_args=bad_args):
                bad = self.invoke(*bad_args)
                self.assertEqual(bad.returncode, 2, bad.stderr)
                self.assertIn("OpenCode", bad.stderr)

        # Role planning applies OpenCode to write execution tasks cleanly.
        planned = self.role_plan(
            {"execution": {"provider": "opencode", "model": "opencode/big-pickle"}},
            [{"id": "impl", "role": "execution", "prompt": "Uygula", "write": True}],
        )
        self.assertEqual(planned.returncode, 0, planned.stderr)
        task, = json.loads(self.plan.read_text())["tasks"]
        self.assertEqual((task["provider"], task["model"], task["write"]),
                         ("opencode", "opencode/big-pickle", True))

        # Running the plan executes opencode run --auto --format json --archived.
        run = self.invoke("run", str(self.plan))
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual(self.summary()["tasks"]["impl"]["status"], "success")
        out_file, = self.workspace.glob(".orchestra/runs/*/impl.txt")
        self.assertEqual(out_file.read_text().strip(), "opencode/big-pickle (auto) cevap")

    def test_opencode_error_event_reports_reason_cleanly(self):
        self.save([
            {"id": "impl", "provider": "opencode", "model": "opencode/big-pickle",
             "prompt": "fail-limit", "write": True},
        ])
        run = self.invoke("run", str(self.plan))
        self.assertEqual(run.returncode, 1, run.stderr + run.stdout)
        self.assertIn("Free usage limit reached.", self.summary()["tasks"]["impl"]["detail"])

    def test_antigravity_chief_plans_and_reviews_including_fenced_json(self):
        chief = {"provider": "antigravity", "model": "gemini-test"}
        reasoning = {"provider": "codex", "model": "reason-codex", "effort": "medium"}
        result = self.role_plan({"chief": chief, "reasoning": reasoning}, [
            {"id": "first", "role": "reasoning", "prompt": "Inspect"},
            {"id": "next", "role": "reasoning", "prompt": "Explain", "depends_on": ["first"]},
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.plan.read_text())
        self.assertEqual(plan["chief"], chief)
        args = json.loads((self.workspace / "planner-args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "reason-codex")
        self.assertIn('model_reasoning_effort="medium"', args)

        self.env["TEST_REVIEW"] = '```json\n{"approved": true, "feedback": "Verified"}\n```'
        approved_run = self.invoke("run", str(self.plan))
        self.assertEqual(approved_run.returncode, 0, approved_run.stderr + approved_run.stdout)
        for task in self.summary()["tasks"].values():
            self.assertTrue(task["review"]["approved"])
            self.assertEqual(task["status"], "success")
        self.assertEqual([session for session, _ in self.reviews()], [None, "agy-chief"])

        self.env["TEST_REVIEW"] = json.dumps({"approved": False, "feedback": "Needs fix"})
        existing = set(self.workspace.glob(".orchestra/runs/*/summary.json"))
        rejected_run = self.invoke("run", str(self.plan))
        self.assertEqual(rejected_run.returncode, 1)
        latest, = set(self.workspace.glob(".orchestra/runs/*/summary.json")) - existing
        tasks = json.loads(latest.read_text())["tasks"]
        self.assertIn("Needs fix", tasks["first"]["detail"])
        self.assertEqual(tasks["next"]["status"], "blocked")

    def test_antigravity_computer_use_requires_ui_ok_verification(self):
        self.save([{"id": "ui", "role": "computer_use", "provider": "antigravity",
                    "model": "gemini-test", "prompt": "Check settings"}])
        failed = self.invoke("run", str(self.plan))
        self.assertEqual(failed.returncode, 1)
        self.assertIn("arayüz doğrulaması gerekli", failed.stdout)
        self.env["TEST_AGY_UI_RESPONSE"] = "UI_OK\nScreen verified"
        passed = self.invoke("run", str(self.plan))
        self.assertEqual(passed.returncode, 0, passed.stderr + passed.stdout)
        out_files = sorted(self.workspace.glob(".orchestra/runs/*/ui.txt"))
        self.assertEqual(out_files[-1].read_text(), "Screen verified")

    def test_antigravity_roles_set_allows_antigravity_chief_and_computer_use(self):
        self.env["ORCHESTRA_HOME"] = str(self.workspace / "orchestra-home")
        for role in ("chief", "execution", "reasoning", "debugging", "testing", "research",
                     "image_generation", "computer_use"):
            with self.subTest(role=role):
                ok = self.invoke("roles", "--json", "set", role, "antigravity", "gemini-test")
                self.assertEqual(ok.returncode, 0, ok.stderr)
                self.assertEqual(
                    json.loads(ok.stdout)["roles"][role],
                    {"provider": "antigravity", "model": "gemini-test"},
                )
                opencode = self.invoke("roles", "set", role, "opencode", "opencode/big-pickle")
                if role == "execution":
                    self.assertEqual(opencode.returncode, 0, opencode.stderr)
                else:
                    self.assertEqual(opencode.returncode, 2, opencode.stderr)
                    self.assertIn("OpenCode", opencode.stderr)

    def test_roles_show_prints_all_eight_roles_table_and_accepts_trailing_flags(self):
        custom_file = self.workspace / "custom-agy-profile.json"
        self.assertEqual(
            self.invoke(
                "roles", "set", "chief", "antigravity", "gemini-test",
                "--file", str(custom_file), "--json",
            ).returncode,
            0,
        )
        self.assertEqual(
            self.invoke(
                "roles", "set", "execution", "opencode", "opencode/big-pickle",
                "--file", str(custom_file),
            ).returncode,
            0,
        )
        self.assertEqual(
            self.invoke(
                "roles", "set", "debugging", "codex", "gpt-5.4", "--effort", "high",
                "--file", str(custom_file),
            ).returncode,
            0,
        )

        shown = self.invoke("roles", "show", "--file", str(custom_file))
        self.assertEqual(shown.returncode, 0, shown.stderr)
        output = shown.stdout
        self.assertIn("Antigravity Orchestra: Etkin", output)
        self.assertIn("| # | Rol | Sağlayıcı | Model | Efor |", output)
        for index, role in enumerate(
            ("chief", "reasoning", "execution", "debugging", "testing", "research", "image_generation", "computer_use"),
            start=1,
        ):
            self.assertIn(f"| {index} | `{role}` |", output)
        self.assertIn("| 1 | `chief` | `antigravity` | `gemini-test` | varsayılan |", output)
        self.assertIn("| 2 | `reasoning` | — | Atanmadı | — |", output)
        self.assertIn("| 3 | `execution` | `opencode` | `opencode/big-pickle` | — |", output)
        self.assertIn("| 4 | `debugging` | `codex` | `gpt-5.4` | `high` |", output)

        shown_json = self.invoke("roles", "show", "--file", str(custom_file), "--json")
        self.assertEqual(shown_json.returncode, 0, shown_json.stderr)
        state = json.loads(shown_json.stdout)
        self.assertTrue(state["active"])
        self.assertEqual(set(state["roles"]), {"chief", "execution", "debugging"})

        self.env["ORCHESTRA_HOME"] = str(self.workspace / "orchestra-home")
        default_json = self.invoke("roles", "show", "--json")
        self.assertEqual(default_json.returncode, 0, default_json.stderr)
        self.assertEqual(json.loads(default_json.stdout), {"active": False, "paused_by": None, "roles": {}})


class OldChefName(TerminalCase):
    """The chief role was called `chef`; files and commands from that time keep working."""

    LEAD = {"provider": "codex", "model": "supervisor"}

    def setUp(self):
        super().setUp()
        self.env["ORCHESTRA_HOME"] = str(self.workspace / "home")
        self.profile = self.workspace / "home" / "agy-orchestra.json"
        self.profile.parent.mkdir()

    def roles(self, *args):
        result = self.invoke("roles", "--json", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["roles"]

    def test_saved_profile_is_read_as_chief_and_saved_under_the_new_name(self):
        tester = {"provider": "codex", "model": "t"}
        self.profile.write_text(json.dumps({"active": True, "paused_by": None, "roles": {"chef": self.LEAD}}))
        self.assertEqual(self.roles("show"), {"chief": self.LEAD})
        self.assertEqual(self.roles("set", "testing", "codex", "t"), {"chief": self.LEAD, "testing": tester})
        self.assertEqual(json.loads(self.profile.read_text())["roles"], {"chief": self.LEAD, "testing": tester})

    def test_new_name_wins_when_a_file_has_both(self):
        newer = {"provider": "codex", "model": "newer"}
        self.profile.write_text(json.dumps({"active": True, "roles": {"chief": newer, "chef": self.LEAD}}))
        self.assertEqual(self.roles("show"), {"chief": newer})

    def test_commands_accept_the_old_name(self):
        self.assertEqual(self.roles("set", "chef", "codex", "supervisor"), {"chief": self.LEAD})
        self.assertEqual(self.roles("unset", "chef"), {})
        result = self.role_plan({"chef": self.LEAD}, [{"id": "a", "role": "reasoning", "prompt": "Look"}])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(self.plan.read_text())
        self.assertEqual(plan["chief"], self.LEAD)
        self.assertNotIn("chef", plan)

    def test_old_plan_keeps_its_supervisor(self):
        task = {"id": "work", "provider": "codex", "model": "worker", "prompt": "Inspect"}
        self.plan.write_text(json.dumps({"chef": self.LEAD, "goal": "Goal", "tasks": [task]}))
        self.env["TEST_REVIEW"] = json.dumps({"approved": False, "feedback": "Missing evidence"})
        self.assertEqual(self.invoke("run", str(self.plan)).returncode, 1)
        self.assertIn("Missing evidence", self.summary()["tasks"]["work"]["detail"])
        configured = self.invoke("configure", str(self.plan), inputs="\n\n")
        self.assertEqual(configured.returncode, 0, configured.stderr)
        plan = json.loads(self.plan.read_text())
        self.assertEqual((plan["chief"], "chef" in plan), (self.LEAD, False))

    def test_supervisor_is_still_not_a_worker_role(self):
        self.save([{"id": "a", "provider": "codex", "model": "m", "prompt": "p", "role": "chef"}])
        result = self.invoke("run", str(self.plan), "--dry-run")
        self.assertEqual(result.returncode, 2)
        self.assertIn("denetçi", result.stderr)


class Cancelled(TerminalCase):
    """An agent that outlives a cancelled run would go on editing files."""

    STUBBORN = '''import os, pathlib, signal, time
for name in {"SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"} & set(signal.Signals.__members__):
    signal.signal(signal.Signals[name], signal.SIG_IGN)
if os.name != "nt":
    os.setpgid(0, 0)
pathlib.Path(os.environ["TEST_MARK"]).write_text(str(os.getpid()))
time.sleep(12)
'''

    def setUp(self):
        super().setUp()
        # A shell starts background jobs with Ctrl-C ignored, and the runs below would inherit that.
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)

    def start(self, name, prefix=()):
        """Start a run and return it together with the process id of its agent."""
        mark = self.workspace / name
        process = subprocess.Popen(
            [*prefix, sys.executable, str(CLI), "run", str(self.plan)], cwd=self.workspace, text=True,
            env={**self.env, "TEST_MARK": str(mark)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            # Windows sends the signal to a whole group.
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if tests.WINDOWS else 0,
        )
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 8
        while not (mark.exists() and mark.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        return process, int(mark.read_text())

    def test_ctrl_c_kill_and_a_closed_terminal_stop_the_agent(self):
        tests.program(self.workspace / "codex", self.STUBBORN)
        self.save([{"id": "a", "provider": "codex", "model": "m", "prompt": "p"},
                   {"id": "b", "provider": "codex", "model": "m", "prompt": "p", "depends_on": ["a"]}])
        numbers = (signal.CTRL_BREAK_EVENT,) if tests.WINDOWS else (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
        runs = [(number, *self.start(number.name)) for number in numbers]
        for number, process, _ in runs:
            process.send_signal(number)
        for number, process, agent in runs:
            with self.subTest(signal=number.name):
                self.assertEqual(process.wait(timeout=9), 130)
                self.assertFalse(tests.is_running(agent))
        summaries = [json.loads(path.read_text())["tasks"] for path in self.workspace.glob(".orchestra/runs/*/summary.json")]
        self.assertEqual([[task["status"] for task in tasks.values()] for tasks in summaries],
                         [["interrupted", "interrupted"]] * len(numbers))

    def test_agent_does_not_outlive_a_run_that_was_killed(self):
        if not tests.WINDOWS:
            self.skipTest("No program can react to SIGKILL here, and nothing ties the agent to it.")
        tests.program(self.workspace / "codex", self.STUBBORN)
        self.save([{"id": "a", "provider": "codex", "model": "m", "prompt": "p"}])
        process, agent = self.start("killed")
        process.kill()
        process.wait(timeout=9)
        time.sleep(0.5)
        self.assertFalse(tests.is_running(agent))

    @unittest.skipIf(tests.WINDOWS, "Windows has no nohup")
    def test_run_started_with_nohup_survives_a_closed_terminal(self):
        tests.program(self.workspace / "codex", self.STUBBORN.replace("time.sleep(12)", '''time.sleep(1)
import sys
pathlib.Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text("ok")'''))
        self.save([{"id": "a", "provider": "codex", "model": "m", "prompt": "p"}])
        process, _ = self.start("nohup", prefix=("nohup",))
        process.send_signal(signal.SIGHUP)
        self.assertEqual(process.wait(timeout=9), 0)


class LoadedProgram(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(CLI.parent))
        try:
            loader = importlib.machinery.SourceFileLoader("orchestra_under_test", str(CLI))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            cls.orchestra = importlib.util.module_from_spec(spec)
            loader.exec_module(cls.orchestra)
        finally:
            sys.path.remove(str(CLI.parent))


class RunResults(LoadedProgram):
    """However a run ends, its summary tells what happened to every task."""

    def execute(self, run_task, *tasks):
        tasks = [{"provider": "codex", "model": "m", "prompt": "p", **task} for task in tasks]
        with tempfile.TemporaryDirectory() as directory, patch.object(self.orchestra, "run_task", run_task), \
                contextlib.redirect_stdout(io.StringIO()):
            folder = Path(directory)
            try:
                code = self.orchestra.execute(tasks, folder, folder / "task.json", 2)
            except KeyboardInterrupt:
                code = "interrupted"
            summary, = folder.glob(".orchestra/runs/*/summary.json")
            return code, json.loads(summary.read_text(encoding="utf-8"))["tasks"]

    def test_unexpected_error_fails_one_task_and_the_others_continue(self):
        def run_task(task, workspace, prompt):
            if task["id"] == "broken":
                raise KeyError("usage")
            return "done"
        code, tasks = self.execute(run_task, {"id": "broken"}, {"id": "after", "depends_on": ["broken"]}, {"id": "other"})
        self.assertEqual(code, 1)
        self.assertEqual({key: task["status"] for key, task in tasks.items()},
                         {"broken": "failed", "after": "blocked", "other": "success"})
        self.assertIn("KeyError", tasks["broken"]["detail"])

    def test_interrupted_run_keeps_what_is_finished_and_marks_the_rest(self):
        def run_task(task, workspace, prompt):
            if task["id"] == "second":
                raise KeyboardInterrupt
            return "done"
        code, tasks = self.execute(run_task, {"id": "first"}, {"id": "second", "depends_on": ["first"]},
                                   {"id": "third", "depends_on": ["second"]})
        self.assertEqual(code, "interrupted")
        self.assertEqual([task["status"] for task in tasks.values()], ["success", "interrupted", "interrupted"])


class RoleAndTaskRules(LoadedProgram):
    def validate_task(self, **fields):
        task = {"id": "task", "prompt": "Do the work", "provider": "codex", "model": "gpt-6.2-astra"}
        task.update(fields)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            return self.orchestra.validate({"tasks": [task]}, workspace / "task.json")

    def test_role_table_names_the_version_behind_a_claude_alias(self):
        opus, own = {"provider": "claude", "model": "opus", "effort": "low"}, {"provider": "codex", "model": "opus"}
        table = lambda **roles: self.orchestra.format_profile("claude", {"active": True, "paused_by": None, "roles": roles})
        with patch.object(self.orchestra, "claude_names", return_value={"opus": "Opus 5.6"}):
            text = table(testing=opus, reasoning=own, research={**opus, "model": "claude-new"})
        self.assertIn("| `testing` | `claude` | `opus` (Opus 5.6) | `low` |", text)
        self.assertIn("| `reasoning` | `codex` | `opus` | varsayılan |", text)
        self.assertIn("| `research` | `claude` | `claude-new` | `low` |", text)
        with patch.object(self.orchestra, "claude_names", side_effect=AssertionError("Claude Code is not needed")):
            table(testing=own)

    def test_parse_role_models_accepts_chief_and_computer_use_for_codex_and_antigravity(self):
        for assignments in (
            {
                "chief": {"provider": "codex", "model": "chief-test"},
                "computer_use": {"provider": "codex", "model": "computer-test"},
            },
            {
                "chief": {"provider": "antigravity", "model": "gemini-test"},
                "computer_use": {"provider": "antigravity", "model": "gemini-test"},
            },
        ):
            with self.subTest(assignments=assignments):
                self.assertEqual(
                    self.orchestra.parse_role_models(json.dumps(assignments)),
                    assignments,
                )

    def test_parse_role_models_rejects_opencode_chief_and_computer_use(self):
        selection = {"provider": "opencode", "model": "opencode/big-pickle"}
        for role in ("chief", "computer_use"):
            with self.subTest(role=role):
                with self.assertRaises(ValueError):
                    self.orchestra.parse_role_models(json.dumps({role: selection}))

    def test_validate_rejects_chief_task_role(self):
        with self.assertRaises(ValueError):
            self.validate_task(role="chief")

    def test_validate_rejects_opencode_computer_use_task(self):
        selection = {"provider": "opencode", "model": "opencode/big-pickle"}
        with self.assertRaises(ValueError):
            self.validate_task(role="computer_use", **selection)

    def test_validate_accepts_codex_and_antigravity_computer_use_task(self):
        for selection in (
            {"provider": "codex", "model": "gpt-6.2-astra"},
            {"provider": "antigravity", "model": "gemini-test"},
        ):
            with self.subTest(selection=selection):
                _, tasks = self.validate_task(role="computer_use", **selection)
                self.assertEqual(
                    (tasks[0]["role"], tasks[0]["provider"]),
                    ("computer_use", selection["provider"]),
                )
