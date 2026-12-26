"""The use of tokens, the quotas and the check of the installation. None of them may call a model."""
import tests  # Must stay first: isolates settings, tools and the network.

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import doctor, providers, usage


CODEX = {"provider": "codex", "model": "gpt-a", "effort": "high"}
AGY = {"provider": "antigravity", "model": "gemini-a"}
AGY_USAGE = ("Gemini Models\tWeekly Limit Remaining\t6%\t2026-12-27T17:58:49Z\n"
             "Gemini Models\tFive Hour Limit Remaining\t93%\t2026-12-24T12:49:53Z\n"
             "Other models\tNew Limit\t100%\t\n")
CLAUDE_USAGE = ("You are currently using your subscription to power your Claude Code usage\n\n"
                "Current session: 4% used · 16m of 5h · resets Dec 25 at 4:50am (Europe/Istanbul)\n"
                "Current week (all models): 0% used · day 1 of 7 · resets Dec 31 at 7pm (Europe/Istanbul)\n"
                "Current week (Opus): 30% used\n\nLast 24h · 558 requests\n")


class HomeCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        environment = patch.dict(os.environ, **tests.home(self.home), ORCHESTRA_HOME=str(self.home / "orchestra"),
                                 CODEX_HOME=str(self.home / "codex"))
        environment.start()
        self.addCleanup(environment.stop)


class Ledger(HomeCase):
    def test_messages_are_added_up_per_role_and_model(self):
        usage.record("codex", "testing", CODEX, 61.4, {"input": 100, "cached": 900, "output": 10}, True)
        usage.record("antigravity", "testing", CODEX, 60, {"input": 50, "cached": 0, "output": 5}, False)
        usage.record("codex", "research", AGY, 5, {"input": 1000, "cached": 1, "output": 1}, True)
        usage.record("codex", "research", AGY, 5, None, False)
        research, testing = usage.summary(7)
        self.assertEqual({name: testing[name] for name in ("messages", "failed", "uncounted", "seconds", *usage.TOKENS)},
                         {"messages": 2, "failed": 1, "uncounted": 0, "seconds": 121, "input": 150, "cached": 900, "output": 15})
        self.assertEqual((research["role"], research["messages"], research["uncounted"]), ("research", 2, 1))
        with patch.dict(usage.QUOTAS, clear=True):
            text = usage.report(7)
        self.assertIn("| `testing` | codex `gpt-a` | 2 (1 hatalı) | 150 | 900 | 15 | 2 dk 1 sn |", text)
        self.assertIn("| 1.000 |", text)
        self.assertIn("1 mesajın token sayısı bilinmiyor", text)

    def test_quotas_are_asked_at_the_same_time_and_keep_their_order(self):
        meeting = threading.Barrier(2, timeout=20)

        def quota(name):
            meeting.wait()  # Nobody passes alone.
            if name == "b":
                raise RuntimeError("offline")
            return [{"provider": name, "name": "haftalık", "left": 5, "resets": None}]

        with patch.dict(usage.QUOTAS, {"a": lambda: quota("a"), "b": lambda: quota("b")}, clear=True):
            self.assertEqual(usage.report(7).splitlines()[-2:],
                             ["a haftalık kota: %5 kaldı", "b kota: okunamadı (offline)"])

    def test_interrupt_stops_the_tools_that_are_asked(self):
        self.addCleanup(setattr, providers, "_cancelled", False)
        tool = tests.program(self.home / "claude", "import time\ntime.sleep(60)")
        started = threading.Event()

        def quota():
            started.set()
            return providers._invoke([str(tool)], timeout=50)

        def interrupted(*args, **options):
            started.wait(20)
            raise KeyboardInterrupt

        before = time.monotonic()
        with patch.dict(usage.QUOTAS, {"claude": quota}, clear=True), patch.object(usage, "wait", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                usage.report(7)
        self.assertLess(time.monotonic() - before, 40)

    def test_file_is_private_and_a_damaged_or_old_line_is_left_out(self):
        usage.record("codex", "testing", CODEX, 1, {"input": 1, "cached": 0, "output": 1}, True)
        if not tests.WINDOWS:  # There the home folder is private as a whole.
            self.assertEqual(stat.S_IMODE(usage.ledger().stat().st_mode), 0o600)
        good = json.loads(usage.ledger().read_text())
        with usage.ledger().open("a") as handle:
            handle.write("\n".join(("{", "[]", "{}", '{"time": "x"}', json.dumps({**good, "time": time.time() - 8 * 86400}))) + "\n")
        self.assertEqual([row["messages"] for row in usage.summary(7)], [1])
        self.assertEqual([row["messages"] for row in usage.summary(9)], [2])

    def test_answer_survives_when_nothing_can_be_written(self):
        with patch.dict(os.environ, ORCHESTRA_HOME=tests.UNWRITABLE):
            usage.record("codex", "testing", CODEX, 1, None, True)
        self.assertEqual(usage.summary(7), [])


class Quotas(HomeCase):
    def session(self, name, *events, age=0):
        path = self.home / "codex/sessions/2026/12/24" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(event) + "\n" for event in events))
        os.utime(path, (time.time() - age,) * 2)

    def limits(self, when, used, resets):
        window = lambda minutes: {"used_percent": used, "window_minutes": minutes, "resets_at": resets}
        return {"timestamp": when, "payload": {"type": "token_count", "rate_limits": {"primary": window(300), "secondary": window(10080)}}}

    def codex(self, source):
        """Put a stand-in for Codex on PATH."""
        folder = self.home / "bin"
        folder.mkdir(exist_ok=True)
        tests.program(folder / "codex", source)
        path = patch.dict(os.environ, PATH=f"{folder}{os.pathsep}{os.environ['PATH']}")
        path.start()
        self.addCleanup(path.stop)

    def test_codex_tells_its_present_quota(self):
        later = int(time.time()) + 1000
        window = lambda minutes, used, resets: {"usedPercent": used, "windowDurationMins": minutes, "resetsAt": resets}
        limits = {"primary": window(300, 25, later), "secondary": window(10080, 20, None)}
        self.session("a.jsonl", self.limits("2026-12-24T09:00:00Z", 98.0, later))
        # Like the real server it gives no answer once its input has ended.
        self.codex(f"""import json, sys, threading
assert sys.argv[1:] == ["app-server"]
ended = threading.Event()
for line in iter(sys.stdin.readline, ""):
    if json.loads(line).get("method") == "account/rateLimits/read":
        threading.Thread(target=lambda: (sys.stdin.read(), ended.set()), daemon=True).start()
        print("starting", flush=True)
        if not ended.wait(0.3):
            print({json.dumps({"id": 2, "result": {"rateLimits": limits}})!r}, flush=True)
            ended.wait(60)
        break
""")
        rows = usage.codex_quota()
        self.assertEqual([(row["name"], row["left"], row["resets"], row["noted"]) for row in rows],
                         [("5 saatlik", 75, later, None), ("haftalık", 80, None, None)])
        self.assertEqual(usage.quota_line(rows[1]), "codex haftalık kota: %80 kaldı")

    def test_codex_that_does_not_answer_is_stopped(self):
        self.session("a.jsonl", self.limits("2026-12-24T09:00:00Z", 98.0, time.time() + 1000))
        for source in ("import time\ntime.sleep(60)", "print('{\"id\": 2, \"error\": {}}')", "import sys\nsys.exit(2)"):
            with self.subTest(source=source), patch.object(usage, "CODEX_ANSWER_TIMEOUT", 1):
                self.codex(source)
                started = time.monotonic()
                rows = usage.codex_quota()
                self.assertLess(time.monotonic() - started, 20)
                self.assertEqual([row["left"] for row in rows], [2, 2])
                when = datetime(2026, 12, 24, 9, tzinfo=timezone.utc).astimezone()
                self.assertIn(f"({when:%d.%m %H:%M} değeri, güncel olmayabilir)", usage.quota_line(rows[0]))

    def test_codex_quota_comes_from_the_latest_answer(self):
        self.codex("")
        self.assertEqual(usage.codex_quota(), [])
        later = time.time() + 1000
        self.session("a.jsonl", self.limits("2026-12-24T09:00:00Z", 98.0, later), {"payload": {"type": "token_count", "rate_limits": None}}, age=5)
        self.session("b.jsonl", self.limits("2026-12-24T08:00:00Z", 50.0, later), {"payload": "text"})
        self.assertEqual([(row["name"], row["left"], row["resets"]) for row in usage.codex_quota()],
                         [("5 saatlik", 2, later), ("haftalık", 2, later)])

    def test_codex_window_that_has_ended_is_free_again(self):
        self.codex("")
        self.session("a.jsonl", self.limits("2026-12-24T09:00:00Z", 98.0, time.time() - 1))
        self.assertEqual({(row["left"], row["resets"]) for row in usage.codex_quota()}, {(100, None)})

    def test_antigravity_quota_is_read_from_its_own_command(self):
        with patch.object(usage, "_executable", return_value="agy"), \
                patch.object(usage, "_invoke", return_value=subprocess.CompletedProcess([], 0, AGY_USAGE, "")) as invoke:
            rows = usage.antigravity_quota()
            self.assertEqual(invoke.call_args.args[0], ["agy", "usage"])
            self.assertEqual([(row["name"], row["left"], row["resets"]) for row in rows],
                             [("Gemini Models, haftalık", 6, 1798394329.0), ("Gemini Models, 5 saatlik", 93, 1798116593.0),
                              ("Other models, New Limit", 100, None)])
            invoke.return_value = subprocess.CompletedProcess([], 1, "", "not signed in")
            with self.assertRaisesRegex(RuntimeError, "bilgisi vermedi"):
                usage.antigravity_quota()

    def test_claude_quota_is_read_without_a_model(self):
        with patch.object(usage, "_executable", return_value="claude"), \
                patch.object(usage, "_invoke", return_value=subprocess.CompletedProcess([], 0, CLAUDE_USAGE, "")) as invoke:
            rows = usage.claude_quota()
            self.assertEqual(invoke.call_args.args[0][-1], "/usage")
            self.assertEqual([(row["name"], row["left"], bool(row["resets"])) for row in rows],
                             [("5 saatlik", 96, True), ("haftalık", 100, True), ("Opus, haftalık", 70, False)])
            invoke.return_value = subprocess.CompletedProcess([], 0, "You are using an API key", "")
            with self.assertRaisesRegex(RuntimeError, "bilgisi vermedi"):
                usage.claude_quota()

    def test_claude_reset_without_a_year_is_the_next_one(self):
        # A zone that is not known here counts as the one of this computer.
        for name, zone in (("Europe/Istanbul", timezone(timedelta(hours=3))), ("Nowhere/Town", None)):
            with self.subTest(zone=name), patch.object(usage, "datetime", wraps=datetime) as clock:
                clock.now.return_value = datetime(2026, 12, 30, 12, tzinfo=zone)
                for text, when in (("Dec 31 at 7pm", datetime(2026, 12, 31, 19, tzinfo=zone)),
                                   ("Jan 2 at 4:50am", datetime(2027, 1, 2, 4, 50, tzinfo=zone))):
                    self.assertEqual(usage._claude_reset(text, name), when.timestamp())
                self.assertIsNone(usage._claude_reset("soon", name))
        self.assertIsNone(clock.now.call_args.args[0])

    def test_report_names_a_quota_that_cannot_be_read(self):
        def broken():
            raise RuntimeError("no sign-in")
        with patch.dict(usage.QUOTAS, {"codex": lambda: [], "antigravity": broken}, clear=True):
            text = usage.report(7)
        self.assertIn("Kayıt yok.", text)
        self.assertIn("codex kota: bilgi yok\nantigravity kota: okunamadı (no sign-in)", text)


class Doctor(HomeCase):
    def setUp(self):
        super().setUp()
        (self.home / "native").mkdir()
        (self.home / "bin").mkdir()
        self.panel = self.program("native/codex", "codex-cli 1.10.0")
        for name in doctor.panel.HELPERS:
            self.program(f"native/{name}", "")
        self.official = self.program("bin/codex", "codex-cli 1.10.0")
        skills = self.home / ".agents/skills"
        skills.mkdir(parents=True)
        for skill in (doctor.ROOT / ".agents/skills").iterdir():
            if skill.is_dir():
                (skills / skill.name).symlink_to(skill)
        self.quota = 50
        self.catalog = {"codex": [{"model": "gpt-a", "efforts": ["low", "high"]}], "opencode": [{"model": "o/m", "efforts": []}]}
        self.profiles = {"codex": {"active": True, "roles": {"chief": AGY, "testing": CODEX}},
                         "antigravity": {"active": True, "roles": {"chief": AGY}}}
        self.spares = {}
        quota = lambda: [{"provider": "x", "name": "haftalık", "left": self.quota, "resets": None}]
        for target in (patch.object(doctor, "PANEL", self.panel),
                       patch.object(doctor, "_executable", side_effect=lambda provider: str(self.official)),
                       patch.dict(os.environ, PATH=f"{self.official.parent}{os.pathsep}{os.environ['PATH']}"),
                       patch.object(doctor, "list_models", return_value="gemini-a  Gemini A (High)"),
                       patch.object(doctor, "model_options", side_effect=lambda provider: self.catalog[provider]),
                       patch.object(doctor.agy_hook, "is_installed", return_value=True),
                       patch.object(doctor.claude_hook, "is_installed", return_value=True),
                       patch.dict(usage.QUOTAS, {"codex": quota, "antigravity": quota, "claude": quota})):
            target.start()
            self.addCleanup(target.stop)

    def program(self, name, output, code=0):
        return tests.program(self.home / name, f"import sys\nprint({output!r})\nsys.exit({code})\n")

    def assertFound(self, sign, *words, works):
        text, result = doctor.report(self.profiles, self.spares)
        lines = [line for line in text.splitlines() if line.startswith(sign) and all(word in line for word in words)]
        self.assertTrue(lines, text)
        self.assertIs(result, works, text)

    def test_complete_installation_passes(self):
        text, works = doctor.report(self.profiles, self.spares)
        self.assertTrue(works)
        self.assertTrue(text.endswith("\n\nHer şey yolunda"), text)
        self.assertNotIn(doctor.WARNING, text)

    def test_missing_script_host_is_a_problem(self):
        for name in doctor.panel.HELPERS:
            self.panel.with_name(name + self.panel.suffix).unlink()
            self.assertFound(doctor.PROBLEM, name, works=False)

    def test_missing_or_broken_panel_is_a_problem(self):
        self.program("native/codex", "killed", 1)
        self.assertFound(doctor.PROBLEM, "Panelli Codex", works=False)
        self.panel.unlink()
        self.assertFound(doctor.PROBLEM, "Panelli Codex", works=False)

    def test_newer_official_release_and_a_failed_update_are_warnings(self):
        self.program("bin/codex", "codex-cli 1.11.0")
        self.assertFound(doctor.WARNING, "1.11.0", works=True)
        self.program("bin/codex", "codex-cli 1.9.0")
        log = self.panel.with_name("update.log")
        log.write_text("Derleniyor\nHata  cargo\n")
        os.utime(log, (time.time() + 5,) * 2)
        self.assertFound(doctor.WARNING, "arka plan", works=True)
        self.assertNotIn("daha yeni", doctor.report(self.profiles, self.spares)[0])
        os.utime(log, (1, 1))  # A later build has succeeded.
        self.assertTrue(doctor.report(self.profiles, self.spares)[0].endswith("Her şey yolunda"))

    def test_state_of_the_roles(self):
        self.profiles["codex"]["active"] = False
        self.assertFound(doctor.WARNING, "codex", "duraklatılmış", works=True)
        self.profiles["codex"]["roles"] = {}
        self.assertFound(doctor.WARNING, "codex", "atanmamış", works=True)
        self.profiles["codex"] = ValueError("bad JSON")
        self.assertFound(doctor.PROBLEM, "bad JSON", works=False)

    def test_chat_without_its_hook_is_a_problem(self):
        doctor.agy_hook.is_installed.return_value = False
        self.assertFound(doctor.PROBLEM, "kancası", works=False)

    def test_claude_chat_needs_its_hook_and_skill_only_with_roles(self):
        doctor.claude_hook.is_installed.return_value = False
        self.profiles["claude"] = {"active": False, "roles": {}}
        self.assertTrue(doctor.report(self.profiles, self.spares)[0].endswith("Her şey yolunda"))
        self.catalog["claude"] = [{"model": "opus", "efforts": ["high"]}]
        self.profiles["claude"] = {"active": True, "roles": {"chief": {"provider": "claude", "model": "opus", "effort": "high"},
                                                             "testing": {"provider": "claude", "model": "claude-opus-5-5"}}}
        self.assertFound(doctor.PROBLEM, "claude kancası", works=False)
        doctor.claude_hook.is_installed.return_value = True
        self.assertFound(doctor.WARNING, "claude /orchestra skill'i", works=True)
        link = self.home / ".claude/skills/orchestra"
        link.parent.mkdir(parents=True)
        link.symlink_to(doctor.ROOT / ".agents/skills/orchestra")
        self.assertTrue(doctor.report(self.profiles, self.spares)[0].endswith("Her şey yolunda"))
        self.profiles["claude"]["roles"]["testing"]["model"] = "gpt-a"
        self.assertFound(doctor.PROBLEM, "claude testing", "gpt-a", works=False)

    def test_model_or_effort_that_is_gone_is_a_problem(self):
        self.profiles["codex"]["roles"]["testing"] = {**CODEX, "effort": "max"}
        self.assertFound(doctor.PROBLEM, "codex testing", "max", works=False)
        self.catalog["codex"] = [{"model": "gpt-b", "efforts": []}]
        self.assertFound(doctor.PROBLEM, "codex testing", "gpt-a", works=False)
        self.profiles["antigravity"]["roles"]["chief"] = {**AGY, "model": "gemini-old"}
        self.assertFound(doctor.PROBLEM, "antigravity chief", "gemini-old", works=False)

    def test_tool_matters_only_when_a_role_uses_it(self):
        def executable(provider):
            if provider == "opencode":
                raise RuntimeError("opencode komutu bulunamadı.")
            return str(self.official)
        doctor._executable.side_effect = executable
        self.assertTrue(doctor.report(self.profiles, self.spares)[1])
        self.profiles["codex"]["roles"]["execution"] = {"provider": "opencode", "model": "o/m"}
        self.assertFound(doctor.PROBLEM, "opencode", works=False)

    def test_skill_links_are_compared_with_this_installation(self):
        link = self.home / ".agents/skills/orchestra"
        link.unlink()
        self.assertFound(doctor.WARNING, "orchestra", "bağlı değil", works=True)
        link.symlink_to(self.home)
        self.assertFound(doctor.WARNING, "orchestra", "başka bir klasöre", works=True)

    def test_low_quota_is_a_warning(self):
        self.quota = doctor.LOW_QUOTA - 1
        self.assertFound(doctor.WARNING, "%9 kaldı", works=True)

    def test_check_that_breaks_does_not_hide_the_others(self):
        doctor.list_models.side_effect = RuntimeError("offline")
        self.assertFound(doctor.WARNING, "Modeller", "offline", works=True)
        self.assertFound(doctor.OK, "Panelli Codex", works=True)


if __name__ == "__main__":
    unittest.main()
