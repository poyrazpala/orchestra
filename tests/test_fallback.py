import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import agents, doctor, fallback, providers, usage


ROOT = Path(__file__).resolve().parents[1]
SONNET = {"provider": "claude", "model": "sonnet"}
CARBON = {"provider": "antigravity", "model": "gemini-4-carbon-high"}
CODEX = {"provider": "codex", "model": "gpt-a"}
FREE = {"provider": "opencode", "model": "oc/free"}
LIMIT = "You’ve hit your usage limit. Upgrade to Pro or try again at Dec 27th, 2026 12:06 AM."
AGY_LIMIT = ("RESOURCE_EXHAUSTED (code 429): Individual quota reached. Please upgrade your subscription to increase your "
             "limits. Resets in 2h32m52s.")
RENEWS = time.time() + 3600


def limit(text=LIMIT):
    return providers.ProviderError(f"claude çalıştırma hatası (1): {text}", text)


class Case(unittest.TestCase):
    """A chat of Claude Code whose execution role has a fallback. `script` plays each model."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.workspace = self.folder / "project"
        self.workspace.mkdir()
        self.chat = self.folder / "home" / "chats" / "claude" / "chat-1"
        self.chat.mkdir(parents=True)
        self.calls, self.measured, self.left, self.script = [], [], {}, {}
        quotas = {provider: lambda provider=provider: self.quota(provider) for provider in usage.QUOTAS}
        for target in (patch.dict(os.environ, ORCHESTRA_HOME=str(self.folder / "home")), patch.dict(usage.QUOTAS, quotas),
                       patch.object(fallback, "CHECK", 0), patch.object(agents, "run_task", self.run_task), patch.object(agents, "_note", lambda text: None)):
            target.start()
            self.addCleanup(target.stop)
        self.assign_spare()

    def assign_spare(self, spare=CARBON, role="execution"):
        fallback.save("claude", {role: spare} if spare else {})

    def quota(self, provider):
        """One row for each provider, as much left as `left` says."""
        self.measured.append(provider)
        value = self.left.get(provider, 50)
        if isinstance(value, Exception):
            raise value
        if isinstance(value, list):
            return value
        name = "Gemini Models, haftalık" if provider == "antigravity" else "haftalık"
        return [{"provider": provider, "name": name, "left": value, "resets": RENEWS, "noted": None}]

    def run_task(self, task, workspace, prompt, session):
        self.calls.append({**task, "prompt": prompt, "resumed": session.id})
        session.id = session.id or f"{task['provider']}-{len(self.calls)}"
        queue = self.script.get(task["provider"])
        answer = queue.pop(0) if queue else "ok"
        if callable(answer):
            answer = answer()
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def give(self, message="Do it", selection=SONNET, role="execution", **options):
        try:
            return agents.assign(self.chat, role, selection, self.workspace, message, **options)
        except agents.SentBack as error:
            if not options.get("new") or "bir kez daha gönder" not in str(error):
                raise
            # The first message with --new only asks whether the open session may end.
            return agents.assign(self.chat, role, selection, self.workspace, message, **{**options, "arrived": None})

    def refused(self, *words, **options):
        with self.assertRaises(RuntimeError) as caught:
            self.give(**options)
        for word in words:
            self.assertIn(word, str(caught.exception))
        return str(caught.exception)

    def spend(self, provider="claude"):
        """The next message to this provider fails because its quota is spent."""
        self.left[provider] = 0
        self.script[provider] = [limit()]

    def used(self):
        return [call["provider"] for call in self.calls]


class Takeover(Case):
    def test_first_message_goes_straight_to_the_fallback_and_the_answer_says_so(self):
        self.spend()
        answer = self.give("Build it")
        when = time.strftime("%d.%m %H:%M", time.localtime(RENEWS))
        self.assertEqual(answer, "ok\n\n[orchestra] Bu işi yedek yaptı: antigravity gemini-4-carbon-high. "
                                 f"claude sonnet kotası {when} yenilenir.")
        self.assertEqual(self.used(), ["claude", "antigravity"])
        self.assertIn("rolündesin", self.calls[1]["prompt"])
        self.assertTrue(self.calls[1]["prompt"].endswith("Build it"))
        self.assertTrue((self.chat / "execution.fallback.json").exists())
        entries = [json.loads(line) for line in usage.ledger().read_text().splitlines()]
        self.assertEqual([(entry["model"], entry["done"]) for entry in entries],
                         [("sonnet", False), ("gemini-4-carbon-high", True)])
        # The next one does not try the spent model again.
        self.give("More")
        self.assertEqual(self.used()[2:], ["antigravity"])
        self.assertEqual(self.calls[2]["resumed"], "antigravity-2")

    def test_model_with_history_is_not_replaced_without_telling_the_chief(self):
        self.give("One")
        self.spend()
        when = time.strftime("%d.%m %H:%M", time.localtime(RENEWS))
        self.assertEqual(self.refused(), f"execution: claude sonnet kotası bitti ({when} yenilenir). Yedek antigravity "
                         "gemini-4-carbon-high hazır ama bu sohbetteki önceki mesajları bilmiyor. İşi baştan ve eksiksiz "
                         "anlatarak yeniden gönder, yedeğe gidecek.")
        self.assertEqual(self.used(), ["claude", "claude"])
        self.assertIn("yedek yaptı", self.give("All of it"))
        # And back, once the quota is new.
        self.left["claude"] = 80
        self.assertEqual(self.refused(), "execution: claude sonnet kotası yenilendi. Yedeğin bu arada yaptıklarını bilmiyor. "
                         "İşi baştan ve eksiksiz anlatarak yeniden gönder, asıl modele gidecek.")
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.give("All of it again"), "ok")
        self.assertEqual((self.used()[-1], self.calls[-1]["resumed"]), ("claude", "claude-1"))
        self.assertEqual(fallback._records(), {})

    def test_new_does_not_stop_in_either_direction_and_starts_both_over(self):
        self.give("One")
        self.spend()
        self.assertIn("yedek yaptı", self.give("Other work", new=True))
        self.left["claude"] = 80
        self.assertEqual(self.give("Third", new=True), "ok")
        self.assertEqual(self.used(), ["claude", "claude", "antigravity", "claude"])
        self.assertIsNone(self.calls[-1]["resumed"])
        self.assertFalse((self.chat / "execution.fallback.json").exists())

    def test_fallback_that_the_user_removes_or_changes_is_announced(self):
        self.spend()
        self.give()
        self.assign_spare(CODEX)
        self.refused("Yedek codex gpt-a hazır")
        self.assign_spare()
        self.give()
        self.assign_spare(None)
        self.left["claude"] = 80
        self.refused("Yedeğin bu arada yaptıklarını bilmiyor", "asıl modele gidecek")
        self.assertEqual(self.give(), "ok")

    def test_half_done_work_reaches_the_fallback_and_stays_in_every_text(self):
        def git(*args):
            subprocess.run(["git", "-C", self.workspace, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
        git("init", "-q")

        def half(name):
            def work():
                (self.workspace / name).write_text("half")
                return limit()
            return work

        self.left["claude"] = 0
        self.script["claude"] = [half("a.py")]
        answer = self.give("Build it", write=True)
        self.assertRegex(self.calls[1]["prompt"], r"(?s)yarıda bıraktı\..*değişen dosyalar: a\.py\..*Build it$")
        self.assertRegex(answer, r"(?s)yarıda bıraktı\..*a\.py.*yedek yaptı")
        # With history the list is in the message that sends the work back.
        self.left["claude"] = 80
        self.assertEqual(self.give("Again", new=True), "ok")
        self.left["claude"] = 0
        self.script["claude"] = [half("b.py")]
        self.refused("yedeğe gidecek", "değişen dosyalar: b.py", write=True)
        # And in the error when the fallback cannot go on either.
        self.left["antigravity"] = 0
        self.script["antigravity"] = [limit(AGY_LIMIT)]
        (self.chat / "execution.route").unlink()
        (self.chat / "execution.json").unlink()
        fallback._note(SONNET, None)
        self.script["claude"] = [half("c.py")]
        self.refused("kotaları bitti", "c.py", write=True)

    def test_both_spent_is_one_error_and_no_model_is_called_again(self):
        self.spend()
        self.spend("antigravity")
        message = self.refused("claude sonnet ve yedek antigravity gemini-4-carbon-high kotaları bitti")
        self.assertEqual(message.count("yenilenir"), 2)
        self.assertEqual(len(self.calls), 2)
        self.refused("kotaları bitti")
        self.assertEqual(len(self.calls), 2)

    def test_without_a_fallback_the_error_says_how_to_assign_one(self):
        self.assign_spare(None)
        self.spend()
        self.refused(LIMIT, "orchestra roles set execution SAĞLAYICI MODEL --fallback --host claude")
        self.assertEqual(len(self.calls), 1)
        self.assertIn("claude sonnet", fallback._records())


    def outcome(self, messages, **options):
        """Send messages that all arrived now, one after the other, and return what each one got."""
        arrived, found = time.time(), []
        time.sleep(0.02)  # A coarse clock must still see the handover as later.
        for message in messages:
            try:
                found.append(self.give(message, arrived=arrived, **options))
            except RuntimeError as error:
                found.append(str(error))
        return found

    def test_message_that_waited_for_a_handover_gets_the_same_error(self):
        self.give("One")
        self.spend()
        self.script["claude"] = [lambda: time.sleep(0.3) or limit()]
        errors = []

        def send():
            try:
                self.give()
            except RuntimeError as error:
                errors.append(str(error))

        threads = [threading.Thread(target=send) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual((len(errors), errors[0]), (2, errors[-1]))
        self.assertEqual(self.used(), ["claude", "claude"])
        self.assertIn("yedek yaptı", self.give("All of it"))
        # And back. A message with --new does not stop.
        self.left["claude"] = 80
        first, second = self.outcome(["a", "b"])
        self.assertIn("asıl modele gidecek", first)
        self.assertEqual(second, first)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.outcome(["c"], new=True), ["ok"])

    def test_resend_is_not_stopped_by_a_late_message_and_the_late_one_still_is(self):
        self.give("One")
        self.spend()
        arrived = time.time()
        time.sleep(0.02)
        self.refused("yedeğe gidecek")
        time.sleep(0.02)
        self.assertIn("yedek yaptı", self.give("All of it"))
        self.refused("yedeğe gidecek", arrived=arrived)
        self.assertIn("yedek yaptı", self.give("More"))

    def test_blocks_of_one_chief_answer_share_their_arrival(self):
        self.give("One")
        self.spend()
        orders = [("execution", {}, "a"), ("execution", {}, "b")]
        results = agents._delegate(self.chat, {"execution": SONNET}, self.workspace, orders, False)
        self.assertEqual(results.count("yedeğe gidecek"), 2)
        self.assertEqual(self.used(), ["claude", "claude"])

    def test_cancelled_assignment_calls_no_model(self):
        self.addCleanup(setattr, providers, "_cancelled", False)
        providers._cancelled = True
        self.refused("iptal")
        self.assertEqual(self.calls, [])

    def test_cancel_before_the_fallback_keeps_the_half_done_work(self):
        subprocess.run(["git", "-C", self.workspace, "init", "-q"], check=True)
        self.addCleanup(setattr, providers, "_cancelled", False)

        def work():
            (self.workspace / "a.py").write_text("half")
            return limit()

        def spent(selection):
            if selection == CARBON:
                providers._cancelled = True

        self.left["claude"] = 0
        self.script["claude"] = [work]
        with patch.object(fallback, "spent", spent):
            self.refused("iptal", "a.py", write=True)

    def test_fallback_with_the_model_of_the_role_is_dropped(self):
        notes = []
        self.assign_spare({**SONNET, "effort": "low"})
        with patch.object(agents, "_note", notes.append):
            self.give()
        self.assertEqual(fallback.load(), {})
        self.assertIn("yedeği silindi", notes[0])


class Stops(unittest.TestCase):
    def test_no_program_starts_after_a_cancel(self):
        self.addCleanup(setattr, providers, "_cancelled", False)
        providers._cancelled = True
        with patch.object(providers.system, "Program", side_effect=AssertionError("started")):
            with self.assertRaisesRegex(RuntimeError, "iptal"):
                providers._invoke(["codex"])

    def test_antigravity_failure_without_a_result_keeps_what_it_said(self):
        for output in ('{"event": "init"}', "[]", ""):
            with self.subTest(output=output):
                done = subprocess.CompletedProcess(["agy"], 1, output, "quota exceeded")
                with self.assertRaises(providers.ProviderError) as caught:
                    providers._antigravity_payload(done, True)
                self.assertIn("quota exceeded", caught.exception.own)


class WhatCountsAsSpent(Case):
    def test_passing_rate_limit_and_unknown_quota_do_not_switch(self):
        for left in (2, RuntimeError("no answer"), []):
            with self.subTest(left=left):
                self.left["claude"] = left
                self.script["claude"] = [limit("429 rate limit")]
                message = self.refused("429 rate limit", new=True)
                self.assertNotIn("Yedek", message)
        self.assertEqual(set(self.used()), {"claude"})
        self.assertEqual(fallback._records(), {})

    def test_only_the_error_of_the_provider_is_read(self):
        self.left["claude"] = 0
        for error in (RuntimeError("usage limit"), providers.ProviderError("x: usage limit in the answer", "no such model")):
            with self.subTest(error=str(error)):
                self.script["claude"] = [error]
                self.refused("usage limit", new=True)
        self.script["claude"] = ["The quota and rate limit code is done"]
        self.assertEqual(self.give(new=True), "The quota and rate limit code is done")
        self.assertEqual(set(self.used()), {"claude"})
        self.assertEqual(self.measured, [])  # Nothing is measured before or after other messages.

    def test_texts_that_raise_the_question(self):
        for text in (LIMIT, AGY_LIMIT, "Claude AI usage limit reached", "You've hit your session limit · resets 5pm",
                     "weekly limit reached", "5-hour limit reached", "429 Too Many Requests", "Quota exceeded"):
            with self.subTest(text=text):
                self.assertRegex(text, fallback.QUOTA_ERROR)
        for text in ("context length limit", "model not found", "timeout after 4290 s"):
            self.assertNotRegex(text, fallback.QUOTA_ERROR)

    def test_rows_that_count_for_a_model(self):
        def rows(*found):
            return [{"name": name, "left": left, "resets": resets, "noted": None} for name, left, resets in found]

        self.left["claude"] = rows(("5 saatlik", 40, None), ("haftalık", 60, None), ("Opus, haftalık", 0, RENEWS))
        self.assertEqual(fallback.measure(SONNET), (False, None))
        for model in ("opus", "claude-opus-5-5"):
            self.assertEqual(fallback.measure({"provider": "claude", "model": model}), (True, RENEWS))
        # The latest of the spent limits decides.
        self.left["claude"] = rows(("5 saatlik", 1, RENEWS), ("haftalık", 0, RENEWS + 60))
        self.assertEqual(fallback.measure(SONNET), (True, RENEWS + 60))
        self.left["antigravity"] = rows(("Gemini Models, haftalık", 0, None), ("Other models, haftalık", 80, None))
        self.assertEqual(fallback.measure(CARBON), (True, None))
        self.assertEqual(fallback.measure({"provider": "antigravity", "model": "claude-x"}), (False, None))
        self.left["codex"] = rows(("5 saatlik", 50, None), ("haftalık", 0, RENEWS))
        self.assertEqual(fallback.measure(CODEX), (True, RENEWS))
        self.assertIsNone(fallback.measure(FREE))

    def test_antigravity_model_of_unknown_family_is_not_judged(self):
        self.left["antigravity"] = [{"name": "Other models, haftalık", "left": 0, "resets": None, "noted": None}]
        self.assertIsNone(fallback.measure({"provider": "antigravity", "model": "Neon"}))
        for model in ("claude-x", "gpt-oss"):
            self.assertEqual(fallback.measure({"provider": "antigravity", "model": model}), (True, None))

    def test_opencode_needs_a_text_that_says_spent(self):
        for text in ("429", "429 Too Many Requests", "rate limit exceeded", "You've hit your rate limit",
                     "RESOURCE_EXHAUSTED"):
            with self.subTest(text=text):
                self.assertIsNone(fallback.exhausted(FREE, limit(text)))
        for text in ("Free usage limit reached.", "GoUsageLimitError", "You exceeded your current quota",
                     "insufficient_quota", "Quota exceeded", "weekly limit reached", "You've hit your limit"):
            with self.subTest(text=text):
                self.assertIsNotNone(fallback.exhausted(FREE, limit(text)))

    def test_values_noted_earlier_cannot_say_that_the_quota_is_free(self):
        self.left["codex"] = [{"name": "haftalık", "left": 60, "resets": None, "noted": 1.0}]
        self.assertIsNone(fallback.measure(CODEX))
        self.left["codex"][0]["left"] = 0
        self.assertEqual(fallback.measure(CODEX), (True, None))

    def test_opencode_goes_by_its_text_and_tries_again_after_half_an_hour(self):
        self.assign_spare(SONNET)
        self.script["opencode"] = [limit("Free usage limit reached.")]
        self.assertIn("yedek yaptı: claude sonnet", self.give(selection=FREE))
        self.assertEqual(self.used(), ["opencode", "claude"])
        entry = fallback._records()["opencode oc/free"]
        self.assertAlmostEqual(entry["until"], time.time() + fallback.RETRY, delta=60)
        self.assertIsNotNone(fallback.spent(FREE))
        with patch.object(fallback.time, "time", return_value=time.time() + fallback.RETRY + 1):
            self.assertIsNone(fallback.spent(FREE))

    def test_spent_quota_is_not_measured_for_every_message(self):
        self.spend()
        self.give()
        before = len(self.measured)
        with patch.object(fallback, "CHECK", 300):
            self.assertIsNotNone(fallback.spent(SONNET))
            self.assertEqual(len(self.measured), before)
            with patch.object(fallback.time, "time", return_value=time.time() + 301):
                self.assertIsNotNone(fallback.spent(SONNET))
        self.assertEqual(len(self.measured), before + 1)

    def test_note_is_measured_again_and_trusted_when_that_fails(self):
        self.spend()
        self.give()
        self.left["claude"] = RuntimeError("offline")
        self.assertIsNotNone(fallback.spent(SONNET))
        self.left["claude"] = 90
        self.assertIsNone(fallback.spent(SONNET))
        self.assertEqual(fallback._records(), {})


class AroundTheFallback(Case):
    def test_other_failures_and_a_cancelled_run_never_reach_it(self):
        self.left["claude"] = 0
        self.script["claude"] = [RuntimeError("claude 3600 saniye içinde yanıt vermedi."), KeyboardInterrupt()]
        self.refused("yanıt vermedi")
        with self.assertRaises(KeyboardInterrupt):
            self.give(new=True)

        def stopped():
            providers._cancelled = True
            return limit()

        self.addCleanup(setattr, providers, "_cancelled", False)
        self.script["claude"] = [stopped]
        self.refused(LIMIT, new=True)
        self.assertEqual(set(self.used()), {"claude"})

    def test_chief_gives_work_that_the_fallback_does(self):
        self.spend()
        roles = {"chief": CODEX, "execution": SONNET}
        self.script["codex"] = ['<delegate role="execution">\nBuild it\n</delegate>', "Done"]
        (self.chat / "messages.jsonl").write_text('"Go"\n')
        self.assertEqual(agents.ask_chief(self.chat, roles, self.workspace), "Done")
        self.assertEqual(self.used(), ["codex", "claude", "antigravity", "codex"])
        self.assertIn("Bu işi yedek yaptı", self.calls[-1]["prompt"])

    def test_messages_that_arrive_together_wait_and_only_the_first_tries_the_spent_model(self):
        self.left["claude"] = 0
        self.script["claude"] = [lambda: time.sleep(0.3) or limit()]
        threads = [threading.Thread(target=self.give) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(self.used(), ["claude", "antigravity", "antigravity"])

    def test_damaged_file_stops_the_agent_with_a_clear_error(self):
        for content in ("{", "[]", '{"claude": {"execution": "x"}}', '{"claude": {"chief": {"provider": "codex", "model": "m"}}}'):
            with self.subTest(content=content):
                fallback.path().write_text(content)
                with self.assertRaisesRegex(ValueError, "Yedek model kaydı bozuk"):
                    self.give()
        self.assertEqual(self.calls, [])

    def test_damaged_note_is_ignored(self):
        for content in ("{", "[]", '{"claude sonnet": 1}', '{"claude sonnet": {"until": "x", "resets": null}}'):
            (self.folder / "home" / "spent.json").write_text(content)
            self.assertIsNone(fallback.spent(SONNET))


class Commands(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        environment = patch.dict(os.environ, ORCHESTRA_HOME=str(self.folder), CODEX_HOME=str(self.folder / "codex"))
        environment.start()
        self.addCleanup(environment.stop)

    def orchestra(self, *args, code=0):
        result = subprocess.run([sys.executable, ROOT / "orchestra", "roles", *args], capture_output=True, encoding="utf-8",
                                timeout=30)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout if code == 0 else result.stderr

    def test_fallback_is_saved_shown_and_removed(self):
        self.orchestra("set", "execution", "codex", "gpt-a")
        self.orchestra("pause", "--reason", "model")
        before = (self.folder / "agy-orchestra.json").read_text()
        self.assertNotIn("Yedek", self.orchestra("show"))
        self.assertNotIn("fallbacks", self.orchestra("show", "--json"))
        text = self.orchestra("set", "execution", "antigravity", "gemini-4-carbon-high", "--effort", "high", "--fallback")
        self.assertIn("| Efor | Yedek |", text)
        self.assertIn("| `execution` | `codex` | `gpt-a` | varsayılan | antigravity gemini-4-carbon-high, efor high |", text)
        self.assertIn("| `testing` | — | Atanmadı | — | — |", text)
        self.assertIn("Duraklatıldı (/model seçimi)", text)
        self.assertEqual((self.folder / "agy-orchestra.json").read_text(), before)
        shown = json.loads(self.orchestra("show", "--json"))
        self.assertEqual(shown["fallbacks"]["execution"]["model"], "gemini-4-carbon-high")
        self.assertEqual((shown["active"], shown["paused_by"]), (False, "model"))
        self.assertNotIn("Yedek", self.orchestra("unset", "execution", "--fallback"))
        self.assertEqual((self.folder / "agy-orchestra.json").read_text(), before)
        self.orchestra("set", "testing", "codex", "gpt-a", "--fallback")
        self.orchestra("clear")
        self.assertEqual(json.loads((self.folder / "fallbacks.json").read_text()), {})

    def test_codex_takes_only_fallbacks_here(self):
        self.assertIn("| `testing` | — | Atanmadı | — | claude sonnet |",
                      self.orchestra("set", "testing", "claude", "sonnet", "--fallback", "--host", "codex"))
        self.assertEqual(fallback.load(), {"codex": {"testing": SONNET}})
        self.orchestra("--host", "codex", "unset", "testing", "--fallback")
        with patch.dict(os.environ, CODEX_THREAD_ID="t1"):  # A Codex chat means its own fallbacks.
            self.orchestra("set", "testing", "claude", "sonnet", "--fallback")
            self.assertEqual(list(fallback.load()), ["codex"])
            self.orchestra("unset", "testing", "--fallback")
        self.assertEqual(fallback.load(), {})
        for args in (("show",), ("set", "testing", "codex", "m"), ("clear",)):
            self.assertIn("/orchestra panelinden", self.orchestra(*args, "--host", "codex", code=2))

    def test_spent_tool_hands_over_to_the_fallback_from_the_command_line(self):
        """With stand-ins for the tools, so that their real error and quota texts are read."""
        (self.folder / "bin").mkdir()
        tests.program(self.folder / "bin" / "claude", """import json, sys
if sys.argv[-1] == "/usage":
    print("Current session: 100% used")
else:
    print(json.dumps({"type": "system", "subtype": "init", "session_id": "c-1"}))
    print(json.dumps({"type": "result", "is_error": True, "result": "You've hit your session limit"}))
    sys.exit(1)
""")
        tests.program(self.folder / "bin" / "opencode", """import json
print(json.dumps({"type": "text", "sessionID": "o-1", "part": {"text": "done"}}))
""")
        self.orchestra("set", "execution", "claude", "sonnet", "--host", "claude", "--json")  # A table would start claude.
        self.orchestra("set", "execution", "opencode", "oc/free", "--fallback", "--host", "claude", "--json")
        result = subprocess.run(
            [sys.executable, ROOT / "orchestra", "agent", "execution", "Go"], capture_output=True, encoding="utf-8", timeout=60,
            cwd=self.folder, env={**os.environ, "CLAUDE_CODE_SESSION_ID": "chat-1",
                                  "PATH": f"{self.folder / 'bin'}{os.pathsep}{os.environ['PATH']}"})
        self.assertEqual(result.stdout, "done\n\n[orchestra] Bu işi yedek yaptı: opencode oc/free. "
                                        "claude sonnet kotasının yenilenme zamanı bilinmiyor.\n", result.stderr)

    def test_wrong_fallbacks_are_refused(self):
        self.orchestra("set", "testing", "codex", "gpt-a")
        for message, args in (
            ("chief için yedek atanamaz", ("set", "chief", "codex", "m")),
            ("asıl seçimle aynı", ("set", "testing", "codex", "gpt-a")),
            ("OpenCode yalnızca execution", ("set", "testing", "opencode", "o/m")),
            ("birlikte kullanılamaz", ("set", "testing", "claude", "opus", "--file", str(self.folder / "p.json"))),
        ):
            with self.subTest(message=message):
                self.assertIn(message, self.orchestra(*args, "--fallback", code=2))
        self.assertFalse((self.folder / "fallbacks.json").exists())
        (self.folder / "fallbacks.json").write_text("{")
        self.assertIn("bozuk", self.orchestra("show", code=2))

    def test_fallback_is_never_the_model_of_the_role(self):
        self.orchestra("set", "testing", "codex", "gpt-a")
        self.assertIn("asıl seçimle aynı", self.orchestra("set", "testing", "codex", "gpt-a", "--effort", "high",
                                                           "--fallback", code=2))
        self.orchestra("set", "testing", "codex", "gpt-b", "--fallback")
        result = subprocess.run([sys.executable, ROOT / "orchestra", "roles", "set", "testing", "codex", "gpt-b"],
                                capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual((result.returncode, result.stderr.count("yedeği silindi")), (0, 1), result.stderr)
        self.assertEqual(fallback.load(), {})

    def test_doctor_looks_at_the_fallbacks(self):
        profiles = {"codex": {"active": True, "roles": {}}}
        spares = {"codex": {"execution": {"provider": "antigravity", "model": "gemini-old"}}}
        with patch.object(doctor, "list_models", return_value="gemini-a  Gemini A"), \
                patch.object(doctor, "_executable", side_effect=RuntimeError("agy komutu bulunamadı.")), \
                patch.object(doctor, "check_panel", return_value=[]), \
                patch.dict(usage.QUOTAS, {"antigravity": lambda: [{"provider": "antigravity", "name": "x", "left": 3,
                                                                  "resets": None}]}):
            text, works = doctor.report(profiles, spares)
            self.assertFalse(works)
            for words in ("codex execution yedeği:", "agy komutu bulunamadı", "%3 kaldı"):
                self.assertIn(words, text)
            text, works = doctor.report(profiles, ValueError("Yedek model kaydı bozuk: x"))
        self.assertIn("✗ Yedek model kaydı bozuk", text)


if __name__ == "__main__":
    unittest.main()
