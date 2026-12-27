import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import agents, doctor, fallback, providers, usage
from hooks import agy_hook, claude_hook


ROOT = Path(__file__).resolve().parents[1]
MAIN = {"provider": "claude", "model": "sonnet"}
PARTNER = {"provider": "antigravity", "model": "gemini-4-neon", "effort": "xhigh"}
OTHER = {"provider": "codex", "model": "gpt-a"}
LIMIT = "You’ve hit your usage limit."
RENEWS = time.time() + 3600
WHEN = time.strftime("%d.%m %H:%M", time.localtime(RENEWS))


def limit():
    return providers.ProviderError(f"çalıştırma hatası (1): {LIMIT}", LIMIT)


class Case(unittest.TestCase):
    """A chat of Claude Code whose reasoning role has a partner. `script` plays each provider."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.workspace = self.folder / "project"
        self.workspace.mkdir()
        self.chat = self.folder / "home" / "chats" / "claude" / "chat-1"
        self.chat.mkdir(parents=True)
        self.calls, self.left, self.script = [], {}, {}
        quotas = {provider: lambda provider=provider: self.quota(provider) for provider in usage.QUOTAS}
        for target in (patch.dict(os.environ, ORCHESTRA_HOME=str(self.folder / "home")), patch.dict(usage.QUOTAS, quotas),
                       patch.object(fallback, "CHECK", 0), patch.object(agents, "run_task", self.run_task), patch.object(agents, "_note", lambda text: None)):
            target.start()
            self.addCleanup(target.stop)
        fallback.save("claude", {"reasoning": PARTNER}, fallback.PARTNERS)

    def quota(self, provider):
        name = "Gemini Models, haftalık" if provider == "antigravity" else "haftalık"
        return [{"provider": provider, "name": name, "left": self.left.get(provider, 50), "resets": RENEWS, "noted": None}]

    def run_task(self, task, workspace, prompt, session):
        self.calls.append({**task, "prompt": prompt, "resumed": session.id})
        session.id = session.id or f"{task['provider']}-{len(self.calls)}"
        queue = self.script.get(task["provider"])
        answer = queue.pop(0) if queue else f"from {task['provider']}"
        if callable(answer):
            answer = answer()
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def give(self, message="Do it", role="reasoning", selection=MAIN, workspace=None, **options):
        workspace = workspace or self.workspace
        try:
            return agents.assign(self.chat, role, selection, workspace, message, **options)
        except agents.SentBack as error:
            if "bir kez daha gönder" not in str(error):
                raise
            # The first message with --new or from another folder only asks whether the open session may end.
            return agents.assign(self.chat, role, selection, workspace, message, **{**options, "arrived": None})

    def records(self):
        path = self.chat / "reasoning.missed"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

    def spend(self, provider="claude"):
        self.left[provider] = 0
        self.script[provider] = [limit()]

    def used(self, since=0):
        return sorted(call["provider"] for call in self.calls[since:])

    def prompt(self, provider):
        return [call for call in self.calls if call["provider"] == provider][-1]["prompt"]


class Both(Case):
    def test_both_models_work_at_the_same_time_and_both_answers_return(self):
        meeting = threading.Barrier(2)

        def meet(answer):
            meeting.wait(20)  # Breaks if the models run one after the other.
            return answer

        self.script = {"claude": [lambda: meet("A")], "antigravity": [lambda: meet("B")]}
        self.assertEqual(self.give(), "[orchestra] claude sonnet modelinin yanıtı:\nA\n\n"
                                      "[orchestra] Eş antigravity gemini-4-neon, efor xhigh modelinin yanıtı:\nB")
        self.assertTrue((self.chat / "reasoning.json").exists() and (self.chat / "reasoning.partner.json").exists())
        self.give("More")
        self.assertEqual({call["resumed"] is not None for call in self.calls[2:]}, {True})

    def test_added_lines_stay_under_their_own_answer(self):
        with patch.object(agents, "_growth", lambda role, saved: f"\n\n[orchestra] grew {saved['agent']['provider']}"):
            answer = self.give()
        first, second = answer.split("\n\n[orchestra] Eş ")
        self.assertIn("grew claude", first)
        self.assertIn("grew antigravity", second)

    def test_one_failure_returns_the_other_answer_with_the_reason(self):
        for failing, label in (("claude", "reasoning asıl modeli"), ("antigravity", "reasoning eşi antigravity")):
            with self.subTest(failing=failing):
                self.script[failing] = [RuntimeError("broken\npipe")]
                answer = self.give(new=True)
                self.assertEqual(answer.count("modelinin yanıtı:"), 1)
                self.assertIn(f"[orchestra] {label}", answer)
                self.assertIn("broken pipe", answer.splitlines()[-1])

    def test_two_failures_are_one_error_with_both_reasons(self):
        self.script = {"claude": [RuntimeError("first")], "antigravity": [RuntimeError("second")]}
        with self.assertRaisesRegex(RuntimeError, r"(?s)iki model de yanıt veremedi.*first.*second"):
            self.give()
        self.assertFalse((self.chat / "reasoning.missed").exists())  # Nobody got it alone.

    def test_codex_says_that_the_partner_did_not_get_the_message(self):
        # Its panel does not tell the Chief about partners.
        self.chat = self.folder / "home" / "chats" / "codex" / "chat-1"
        self.chat.mkdir(parents=True)
        fallback.save("codex", {"reasoning": PARTNER}, fallback.PARTNERS)
        self.assertRegex(self.give("Change it", write=True), r"^from claude\n\n\[orchestra\] Eş .* bu mesajı almadı")

    def test_write_goes_to_the_model_of_the_role_alone(self):
        self.assertEqual(self.give("Change it", write=True), "from claude")
        self.assertEqual(self.used(), ["claude"])
        self.assertTrue(self.calls[0]["write"])
        # The partner gets it with its next message, also without a session so far, and only once.
        self.give("Look")
        self.assertRegex(self.prompt("antigravity"), r"(?s)rolündesin.*yalnız diğer modele.*1\. Change it.*Look$")
        self.assertTrue(self.prompt("claude").endswith("Look") and "Change it" not in self.prompt("claude"))
        self.give("Again")
        self.assertNotIn("Change it", self.prompt("antigravity"))

    def test_failed_message_waits_for_the_next_one_until_it_is_delivered(self):
        self.script["antigravity"] = [RuntimeError("down"), RuntimeError("down")]
        self.give("one")
        self.give("two")
        self.give("three")
        self.assertRegex(self.prompt("antigravity"), r"(?s)1\. one\n\n2\. two\n\nŞimdiki mesaj:\nthree$")
        self.assertFalse((self.chat / "reasoning.missed").exists())

    def test_only_the_last_missed_messages_are_kept(self):
        for number in range(agents.MISSED_KEPT + 2):
            self.give(f"m{number}", write=True)
        kept = [record["text"] for record in self.records()]
        self.assertEqual((len(kept), kept[0], kept[-1]), (10, "m2", "m11"))

    def test_new_drops_both_sessions_and_what_was_missed(self):
        self.give("one")
        self.give("secret", write=True)
        self.spend()
        self.give("noted")
        self.give("two", new=True)  # The model of the role is not started, its session goes all the same.
        self.assertFalse((self.chat / "reasoning.json").exists())
        self.assertNotIn("secret", self.prompt("antigravity"))
        self.assertIsNone([call for call in self.calls if call["provider"] == "antigravity"][-1]["resumed"])
        self.left["claude"] = 80
        self.give("three")
        self.assertIsNone([call for call in self.calls if call["provider"] == "claude"][-1]["resumed"])
        self.assertNotIn("secret", self.prompt("claude"))

    def test_partner_with_the_model_of_the_role_is_dropped(self):
        fallback.save("claude", {"reasoning": {**MAIN, "effort": "low"}}, fallback.PARTNERS)
        self.assertEqual(self.give(), "from claude")
        self.assertEqual(fallback.load(fallback.PARTNERS), {})

    def test_chief_blocks_use_the_same_path_one_after_the_other(self):
        orders = [("reasoning", {}, "a"), ("reasoning", {}, "b")]
        results = agents._delegate(self.chat, {"reasoning": MAIN}, self.workspace, orders, False)
        self.assertEqual(results.count("modelinin yanıtı:"), 4)
        self.assertEqual([call["prompt"].splitlines()[-1] for call in self.calls], ["a", "a", "b", "b"])

    def test_without_a_partner_nothing_changes(self):
        fallback.save("claude", {}, fallback.PARTNERS)
        self.assertEqual(self.give(), "from claude")
        self.assertEqual(self.give(write=True), "from claude")
        self.assertEqual(self.used(), ["claude", "claude"])
        self.assertEqual(sorted(path.name for path in self.chat.iterdir()), ["reasoning.json", "reasoning.route"])

    def test_damaged_file_stops_the_agent_with_a_clear_error(self):
        for content in ("{", "[]", '{"claude": {"computer_use": {"provider": "codex", "model": "m"}}}'):
            with self.subTest(content=content):
                fallback.path(fallback.PARTNERS).write_text(content)
                with self.assertRaisesRegex(ValueError, "Eş model kaydı bozuk"):
                    self.give()
        self.assertEqual(self.calls, [])


class Quota(Case):
    def test_spent_partner_is_not_started_and_the_line_says_when_it_returns(self):
        self.spend("antigravity")
        first = self.give("one")
        self.assertIn(f"kotası {WHEN} yenilenir", first.splitlines()[-1])
        answer = self.give("two")
        self.assertEqual(self.used(2), ["claude"])
        self.assertIn(f"antigravity gemini-4-neon kotası {WHEN} yenilenir, model başlatılmadı.", answer)
        self.left["antigravity"] = 80
        self.give("three")
        self.assertRegex(self.prompt("antigravity"), r"(?s)1\. one\n\n2\. two\n\n.*three$")

    def test_spent_model_of_the_role_leaves_the_partner_alone(self):
        self.spend()
        self.assertIn(f"claude sonnet kotası {WHEN} yenilenir", self.give("one"))
        self.assertIn("model başlatılmadı", self.give("two"))
        self.assertEqual(self.used(2), ["antigravity"])

    def test_fallback_that_is_the_partner_is_not_called_twice(self):
        fallback.save("claude", {"reasoning": {**PARTNER, "effort": "low"}})
        self.give("zero")  # The model of the role has history, which would otherwise send the work back.
        self.spend()
        answer = self.give("one")
        self.assertEqual(self.used(2), ["antigravity", "claude"])
        self.assertNotIn("yeniden gönder", answer)
        self.assertNotIn("yedek yaptı", answer)
        self.give("two")
        self.assertEqual(self.used(4), ["antigravity"])
        self.left["claude"] = 80
        answer = self.give("three")
        self.assertNotIn("yeniden gönder", answer)
        self.assertEqual(self.used(5), ["antigravity", "claude"])
        self.assertRegex(self.prompt("claude"), r"(?s)1\. one\n\n2\. two\n\n.*three$")
        self.assertFalse((self.chat / "reasoning.fallback.json").exists())

    def test_fallback_still_does_the_writing(self):
        fallback.save("claude", {"reasoning": PARTNER})
        self.spend()
        answer = self.give("Change it", write=True)
        self.assertIn("Bu işi yedek yaptı", answer)
        self.assertEqual(self.used(), ["antigravity", "claude"])
        self.assertTrue((self.chat / "reasoning.fallback.json").exists())

    def test_another_fallback_works_beside_the_partner_as_before(self):
        fallback.save("claude", {"reasoning": OTHER})
        self.spend()
        answer = self.give("one")
        self.assertIn("[orchestra] codex gpt-a modelinin yanıtı:\nfrom codex", answer)
        self.assertIn("Bu işi yedek yaptı: codex gpt-a", answer)
        self.assertEqual(self.used(), ["antigravity", "claude", "codex"])
        # Back to the model of the role: it is sent back as before, the partner answers meanwhile.
        self.left["claude"] = 80
        answer = self.give("two")
        self.assertIn("asıl modele gidecek", answer)
        self.assertIn("from antigravity", answer)
        self.assertFalse((self.chat / "reasoning.missed").exists())  # The Chief sends it again.
        # A message that was on its way then is not sent to anyone.
        before = len(self.calls)
        with self.assertRaisesRegex(RuntimeError, "asıl modele gidecek"):
            self.give("late", arrived=time.time() - 60)
        self.assertEqual(len(self.calls), before)


class Missed(Case):
    def test_messages_go_only_to_the_model_that_missed_them(self):
        self.give("for the old pair", write=True)
        fallback.save("claude", {"reasoning": OTHER}, fallback.PARTNERS)
        self.give("look")
        self.assertNotIn("for the old pair", self.prompt("codex"))
        self.script["claude"] = [RuntimeError("down")]
        self.give("for sonnet")
        self.give("look", selection={"provider": "claude", "model": "opus"})
        self.assertNotIn("for sonnet", self.prompt("claude"))
        self.give("look")
        self.assertIn("for sonnet", self.prompt("claude"))

    def test_messages_stay_with_their_project(self):
        other, inside = self.folder / "other", self.workspace / "inside"
        other.mkdir()
        inside.mkdir()
        self.give("about this project", write=True)
        self.give("elsewhere", workspace=other)
        self.assertNotIn("about this project", self.prompt("antigravity"))
        self.give("back", workspace=inside)
        self.assertIn("about this project", self.prompt("antigravity"))
        self.assertEqual(self.records(), [])

    def test_fallback_gets_what_it_missed(self):
        fallback.save("claude", {"reasoning": OTHER})
        self.spend()
        self.script["codex"] = [RuntimeError("down")]
        self.give("one")
        self.give("two")
        self.assertRegex(self.prompt("codex"), r"(?s)yalnız diğer modele.*1\. one.*two$")
        # The fallback has its own now. The model of the role keeps what nobody on its side got.
        self.assertEqual([record["model"] for record in self.records()], ["claude sonnet"])

    def test_fallback_with_the_model_of_the_partner_leaves_the_record_to_the_partner(self):
        fallback.save("claude", {"reasoning": PARTNER})
        self.spend()
        self.give("first change", write=True)
        self.give("second change", write=True)
        self.assertNotIn("first change", self.prompt("antigravity"))
        self.give("look")
        self.assertRegex(self.prompt("antigravity"), r"(?s)1\. first change.*2\. second change.*look$")

    def test_only_an_answered_message_is_kept(self):
        for failure in (RuntimeError("down"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                self.script["claude"] = [failure]
                with self.assertRaises(type(failure)):
                    self.give("never done", write=True)
                self.give("look")
                self.assertNotIn("never done", self.prompt("antigravity"))

    def test_record_that_cannot_be_written_leaves_the_answer(self):
        (self.chat / "reasoning.missed").mkdir()
        answer = self.give("Change it", write=True)
        self.assertTrue(answer.startswith("from claude"))
        self.assertIn("kaçırılan mesaj kaydı yazılamadı", answer.splitlines()[-1])

    def test_texts_are_limited_and_the_newest_stay(self):
        for letter in "ab":
            self.give(letter * 5000, write=True)
        self.give("look")
        prompt = self.prompt("antigravity")
        self.assertIn("b" * 5000, prompt)
        self.assertNotIn("a" * 100, prompt)
        self.assertIn("1 mesaj sığmadı", prompt)
        self.assertEqual(self.records(), [])
        self.give("c" * 20000, write=True)
        self.give("look")
        prompt = self.prompt("antigravity")
        self.assertIn("kısaltıldı", prompt)
        self.assertLessEqual(prompt.count("c"), agents.MISSED_CHARS + 100)

    def test_handover_drops_what_the_target_missed(self):
        fallback.save("claude", {"reasoning": OTHER})
        self.give("zero")
        self.script["claude"] = [RuntimeError("down")]
        self.give("lost")
        self.spend()
        self.give("to the fallback")  # Sent back: the fallback does not know the history.
        self.give("all of it")
        self.left["claude"] = 80
        self.assertIn("asıl modele gidecek", self.give("back"))
        self.assertEqual(self.records(), [])
        self.give("everything anew")
        self.assertNotIn("lost", self.prompt("claude"))

    def test_message_sent_while_the_partner_still_works_is_sent_back_too(self):
        fallback.save("claude", {"reasoning": OTHER})
        self.give("zero")
        self.spend()
        sent = []

        def slow():
            deadline = time.monotonic() + 20
            while "handed\": [" not in (self.chat / "reasoning.route").read_text() and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(0.05)  # A coarse clock must still see the order.
            sent.append(time.time())
            time.sleep(0.05)
            return "slow"

        self.script["antigravity"] = [slow]
        self.assertIn("yedeğe gidecek", self.give("one"))
        before = len(self.calls)
        with self.assertRaisesRegex(RuntimeError, "yedeğe gidecek"):
            self.give("two", arrived=sent[0])
        self.assertEqual(len(self.calls), before)

    def test_failure_line_names_the_fallback_that_failed(self):
        fallback.save("claude", {"reasoning": OTHER})
        self.spend()
        self.script["codex"] = [RuntimeError("down")]
        self.assertIn("[orchestra] reasoning yedeği codex gpt-a yanıt vermedi:", self.give())

    def test_write_with_a_spent_model_and_no_fallback_starts_nothing(self):
        self.spend()
        self.give("noted")
        before = len(self.calls)
        with self.assertRaises(RuntimeError) as caught:
            self.give("Change it", write=True)
        for words in (f"kotası {WHEN} yenilenir", "model başlatılmadı", "--fallback --host claude"):
            self.assertIn(words, str(caught.exception))
        self.assertEqual(len(self.calls), before)

    def test_two_roles_drop_their_partners_at_once(self):
        roles = ("reasoning", "testing")
        fallback.save("claude", {role: PARTNER for role in roles}, fallback.PARTNERS)
        write = fallback.write_json

        def slow(path, data):
            time.sleep(0.2)
            write(path, data)

        with patch.object(fallback, "write_json", slow):
            threads = [threading.Thread(target=fallback.drop_same, args=("claude", role, PARTNER, fallback.PARTNERS))
                       for role in roles]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(20)
        self.assertEqual(fallback.load(fallback.PARTNERS), {})


class Cancel(Case):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, providers, "_cancelled", False)

    def test_cancelled_assignment_calls_no_model(self):
        providers._cancelled = True
        with self.assertRaisesRegex(RuntimeError, "iptal"):
            self.give()
        self.assertEqual(self.calls, [])

    def test_interrupt_stops_both_models(self):
        meeting, stopped = threading.Barrier(2), threading.Event()

        def work():
            if meeting.wait(20) == 0:
                agents.system.interrupt()  # Like a stopped turn, once both models are at work.
            stopped.wait(20)
            return RuntimeError("stopped")

        def cancel():
            providers.cancel()
            stopped.set()

        self.script = {"claude": [work], "antigravity": [work]}
        previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGTERM, previous)
        with patch.object(agents, "cancel", cancel), self.assertRaises(KeyboardInterrupt):
            self.give()
        self.assertTrue(stopped.is_set() and providers.cancelled())
        self.assertFalse((self.chat / "reasoning.missed").exists())


class Instructions(unittest.TestCase):
    ROLES = {"chief": OTHER, "reasoning": MAIN, "testing": OTHER}

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        environment = patch.dict(os.environ, ORCHESTRA_HOME=str(self.folder))
        environment.start()
        self.addCleanup(environment.stop)

    def test_roster_names_both_models_and_adds_one_rule(self):
        plain = "- reasoning: claude sonnet\n- testing: codex gpt-a"
        self.assertEqual(agy_hook.roster(self.ROLES), plain)
        self.assertEqual(agy_hook.roster(self.ROLES, {"reasoning": MAIN}), plain)  # Stale, the same model.
        lines = agy_hook.roster(self.ROLES, {"reasoning": PARTNER}).splitlines()
        self.assertEqual(len(lines), 3)
        for words in ("claude sonnet", "antigravity gemini-4-neon, efor xhigh", "iki yanıt"):
            self.assertIn(words, lines[0])
        self.assertEqual(lines[2], agy_hook.PARTNER_RULE)

    def test_damaged_file_leaves_the_hooks_without_partners(self):
        for content in ("{", "[]", '{"claude": 1}'):
            (self.folder / "partners.json").write_text(content)
            self.assertEqual(agy_hook.partners("claude"), {})
        (self.folder / "partners.json").write_bytes(b"\xff")
        self.assertEqual(agy_hook.partners("claude"), {})

    def test_open_chats_get_the_new_text_when_the_partner_changes(self):
        event = {"transcript_path": str(self.folder / "none"), "conversationId": "c"}
        state, transcript = {"model": "gpt-a"}, b""
        roles = {"reasoning": MAIN}

        def claude():
            return claude_hook.lead(roles, event, state, self.folder)

        def agy():
            nonlocal transcript
            note = agy_hook.lead(roles, event, transcript, "Go")
            transcript += (note or "").encode()
            return note

        for lead, host in ((claude, "claude"), (agy, "antigravity")):
            with self.subTest(host=host):
                first = lead()
                self.assertNotIn("Eşi olan", first)
                self.assertFalse(lead())
                for partner in (PARTNER, OTHER):
                    fallback.save(host, {"reasoning": partner}, fallback.PARTNERS)
                    self.assertIn(agy_hook.agent_name(partner), lead())
                    self.assertFalse(lead())
                fallback.save(host, {}, fallback.PARTNERS)
                self.assertNotIn("Eşi olan", lead())

    def test_chief_session_is_told(self):
        chat = self.folder / "chats" / "claude" / "c"
        chat.mkdir(parents=True)
        (chat / "messages.jsonl").write_text('"Go"\n')
        fallback.save("claude", {"reasoning": PARTNER}, fallback.PARTNERS)
        with patch.object(agents, "send", return_value="Done") as send:
            agents.ask_chief(chat, self.ROLES, self.folder)
        self.assertIn("ve eşi antigravity", send.call_args.kwargs["facts"]["agents"])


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
                                timeout=60)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout if code == 0 else result.stderr

    def test_partner_is_saved_shown_and_removed(self):
        self.orchestra("set", "reasoning", "codex", "gpt-a")
        self.assertNotIn("Eş", self.orchestra("show"))
        self.assertNotIn("partners", self.orchestra("show", "--json"))
        text = self.orchestra("set", "reasoning", "antigravity", "neon", "--effort", "high", "--partner")
        self.assertIn("| Efor | Eş |", text)
        self.assertIn("| varsayılan | antigravity neon, efor high |", text)
        self.assertEqual(json.loads(self.orchestra("show", "--json"))["partners"]["reasoning"]["model"], "neon")
        text = self.orchestra("set", "reasoning", "codex", "gpt-b", "--fallback")
        self.assertIn("| Efor | Yedek | Eş |", text)
        self.assertNotIn("Eş", self.orchestra("unset", "reasoning", "--partner"))
        self.orchestra("set", "testing", "codex", "gpt-a", "--partner")
        self.orchestra("clear")
        self.assertEqual(json.loads((self.folder / "partners.json").read_text()), {})

    def test_codex_takes_partners_here(self):
        self.orchestra("set", "testing", "claude", "sonnet", "--partner", "--host", "codex")
        self.assertEqual(fallback.load(fallback.PARTNERS), {"codex": {"testing": MAIN}})
        with patch.dict(os.environ, CODEX_THREAD_ID="t1"):
            self.orchestra("unset", "testing", "--partner")
        self.assertEqual(fallback.load(fallback.PARTNERS), {})

    def test_wrong_partners_are_refused(self):
        self.orchestra("set", "testing", "codex", "gpt-a")
        for message, args in (
            ("chief için eş atanamaz", ("set", "chief", "codex", "m", "--partner")),
            ("computer_use için eş atanamaz", ("set", "computer_use", "codex", "m", "--partner")),
            ("asıl seçimle aynı", ("set", "testing", "codex", "gpt-a", "--effort", "high", "--partner")),
            ("birlikte kullanılamaz", ("set", "testing", "codex", "m", "--partner", "--fallback")),
        ):
            with self.subTest(message=message):
                self.assertIn(message, self.orchestra(*args, code=2))
        self.assertFalse((self.folder / "partners.json").exists())
        (self.folder / "partners.json").write_text("{")
        self.assertIn("Eş model kaydı bozuk", self.orchestra("show", code=2))

    def test_nothing_is_saved_while_the_other_file_is_damaged(self):
        for flag, other in (("--fallback", "partners.json"), ("--partner", "fallbacks.json")):
            with self.subTest(flag=flag):
                (self.folder / other).write_text("{")
                self.assertIn("kaydı bozuk", self.orchestra("set", "testing", "codex", "m", flag, code=2))
                self.assertEqual([path.name for path in self.folder.glob("*s.json")], [other])
                (self.folder / other).unlink()

    def test_model_of_the_role_removes_the_same_partner_and_says_so(self):
        self.orchestra("set", "testing", "codex", "gpt-a")
        self.orchestra("set", "testing", "codex", "gpt-b", "--partner")
        result = subprocess.run([sys.executable, ROOT / "orchestra", "roles", "set", "testing", "codex", "gpt-b"],
                                capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual((result.returncode, result.stderr.count("eşi silindi")), (0, 1), result.stderr)
        self.assertEqual(fallback.load(fallback.PARTNERS), {})

    def test_doctor_looks_at_the_partners(self):
        partners = {"codex": {"reasoning": {"provider": "antigravity", "model": "gemini-old"}}}
        with patch.object(doctor, "list_models", return_value="gemini-a  Gemini A"), \
                patch.object(doctor, "_executable", side_effect=RuntimeError("agy komutu bulunamadı.")), \
                patch.object(doctor, "check_panel", return_value=[]), \
                patch.dict(usage.QUOTAS, {"antigravity": lambda: []}):
            text, works = doctor.report({}, {}, partners)
            self.assertFalse(works)
            self.assertIn("codex reasoning eşi:", text)
            self.assertIn("--partner ile başka eş seç", text)
            text, _ = doctor.report({}, {}, ValueError("Eş model kaydı bozuk: x"))
        self.assertIn("✗ Eş model kaydı bozuk", text)


if __name__ == "__main__":
    unittest.main()
