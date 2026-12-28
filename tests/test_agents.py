import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import agents, system
from hooks import agy_hook


ROOT = Path(__file__).resolve().parents[1]
CODEX = {"provider": "codex", "model": "gpt-a", "effort": "high"}
AGY = {"provider": "antigravity", "model": "gemini-a"}
ROLES = {"chief": AGY, "testing": CODEX, "research": AGY, "execution": {"provider": "opencode", "model": "oc/free"},
         "computer_use": CODEX}


class ChatCase(unittest.TestCase):
    """One chat whose agents are played by `answer`, a function or a list of answers."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.workspace = self.folder / "project"
        (self.workspace / "src").mkdir(parents=True)
        self.chat = self.folder / "chat"
        self.chat.mkdir()
        self.calls = []
        self.answer = lambda call: "ok"
        self.named = True  # Does the provider say which session it has opened?
        for target in (patch.object(agents, "run_task", self.run_task), patch.object(agents, "_note", lambda text: None)):
            target.start()
            self.addCleanup(target.stop)

    def run_task(self, task, workspace, prompt, session):
        call = {**task, "folder": workspace, "prompt": prompt, "resumed": session.id, "start": time.monotonic()}
        self.calls.append(call)
        call["session"] = session.id or f"{task['role']}-{len(self.calls)}"
        session.id = call["session"] if self.named else None
        try:
            answer = self.answer(call) if callable(self.answer) else self.answer.pop(0)
        finally:
            call["end"] = time.monotonic()
        if isinstance(answer, Exception):
            raise answer
        return answer

    def send(self, message="Do it", role="testing", chat=None, workspace=None, **options):
        selection = options.pop("selection", ROLES[role])
        agents.send(chat or self.chat, role, selection, workspace or self.workspace, message, **options)
        return self.calls[-1]

    def ask(self, message="Fix the bug", roles=ROLES, **options):
        if message:
            with (self.chat / "messages.jsonl").open("a") as handle:
                handle.write(json.dumps(message, ensure_ascii=False) + "\n")
        return agents.ask_chief(self.chat, roles, self.workspace, **options)

    def prompts(self, role):
        return [call["prompt"] for call in self.calls if call["role"] == role]


class Listeners(ChatCase):
    def test_first_message_says_what_the_role_needs(self):
        for role, words in (("sound_engineer", "read_file ile aç ve gerçekten dinle"),
                            ("video_engineer", "önce yalnız frames katmanıyla")):
            with self.subTest(role=role):
                agents.send(self.chat, role, AGY, self.workspace, "Listen")
                agents.send(self.chat, role, AGY, self.workspace, "Again")
                first, again = self.prompts(role)
                self.assertIn(agents.ROLE_NEEDS[role], first)
                self.assertIn(words, first)
                self.assertNotIn(words, again)

    def test_roles_that_read_code_are_asked_once_to_read_little(self):
        for role in ("reasoning", "execution", "debugging", "testing", "research"):
            with self.subTest(role=role):
                agents.send(self.chat, role, AGY, self.workspace, "Look")
                agents.send(self.chat, role, AGY, self.workspace, "Again")
                self.assertEqual([agents.READ_LITTLE in prompt for prompt in self.prompts(role)], [role != "research", False])

    def test_a_message_that_may_write_is_refused(self):
        for role in ("sound_engineer", "video_engineer"):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "dosya değiştirmez"):
                agents.assign(self.chat, role, AGY, self.workspace, "Make it", write=True)
        self.assertEqual(self.calls, [])

    def test_chief_on_another_tool_gets_the_rules_only_with_a_listener(self):
        rules = agy_hook.media_rules()
        self.ask()
        self.assertNotIn(rules, self.prompts("chief")[0])
        self.ask(roles={**ROLES, "sound_engineer": AGY})
        self.assertIn(rules, self.prompts("chief")[1])


class KeepingASession(ChatCase):
    """A message that would end an open session comes back once, so that one work stays in one session."""

    def give(self, message="Do it", workspace=None, selection=CODEX, **options):
        try:
            return agents.assign(self.chat, "testing", selection, workspace or self.workspace, message, **options)
        except agents.SentBack as error:
            return str(error)

    def test_new_has_to_be_asked_for_twice(self):
        self.assertEqual(self.give("Listen to\nthe album", new=True), "ok")  # Nothing is open yet.
        answer = self.give("Round two", new=True)
        self.assertIn("Son mesajı: “Listen to the album”", answer)
        self.assertIn("oturum büyümüş olsa bile", answer)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.give("Round two"), "ok")
        self.assertEqual(self.calls[-1]["resumed"], "testing-1")
        # The question does not outlive the next message, and the answer to it opens the session.
        self.assertIn("“Round two”", self.give("Taxes", new=True))
        self.assertEqual(self.give("Taxes in full", new=True), "ok")
        self.assertIsNone(self.calls[-1]["resumed"])
        self.assertIn("“Taxes in full”", self.give("More", new=True))

    def test_message_that_was_already_on_its_way_is_no_second_request(self):
        self.give("One")
        arrived = time.time()
        time.sleep(0.02)  # A coarse clock must still see the question as later.
        for _ in range(2):
            self.assertIn("açık bir oturumu var", self.give("Two", new=True, arrived=arrived))
        self.assertEqual(len(self.calls), 1)

    def test_another_folder_asks_and_a_folder_inside_does_not(self):
        self.give("One")
        self.assertEqual(self.give("Two", workspace=self.workspace / "src"), "ok")
        self.assertIn(f"oturumu {self.workspace} klasöründe açık, {self.folder} onun dışında", self.give("x", self.folder))
        # Having asked about the folder is no leave for --new.
        self.assertIn("açık bir oturumu var", self.give("x", new=True))
        self.give("x", self.folder)
        self.assertEqual(self.give("All of it", self.folder), "ok")
        self.assertEqual((self.calls[-1]["resumed"], self.calls[-1]["folder"]), (None, self.folder))

    def test_failed_session_and_another_model_do_not_ask(self):
        self.answer = ["ok", RuntimeError("no such session"), "ok", "ok"]
        self.give("One")
        with self.assertRaisesRegex(RuntimeError, "--new"):
            self.give("Two")
        self.assertEqual(self.give("Two", new=True), "ok")
        self.assertEqual(self.give("Three", selection=AGY, new=True), "ok")

    def test_chief_in_its_own_session_is_asked_too(self):
        self.give("One")
        orders = [("testing", {"new": "true"}, "Two")]
        for status in ('status="error"', "ok"):
            self.assertIn(status, agents._delegate(self.chat, {"testing": CODEX}, self.workspace, orders, False))
            time.sleep(0.02)


class Sessions(ChatCase):
    def test_progress_is_written_for_a_person_only(self):
        for person in (True, False):
            with patch.object(agents.sys, "stderr") as stderr, patch.object(agents, "_note") as note:
                stderr.isatty.return_value = person
                self.send(new=True)
            self.assertEqual(note.call_count, 2 if person else 0)

    def test_follow_up_continues_the_session_and_repeats_nothing(self):
        first, second = self.send("Run the tests"), self.send("Now the slow ones")
        self.assertIn("testing rolündesin", first["prompt"])
        self.assertTrue(first["prompt"].endswith("\n\nRun the tests"))
        self.assertEqual((second["prompt"], second["resumed"]), ("Now the slow ones", first["session"]))

    def test_role_chat_model_project_and_new_start_their_own_session(self):
        first = self.send()
        other_chat, other_project = self.folder / "chat2", self.folder / "project2"
        other_chat.mkdir()
        other_project.mkdir()
        for options in ({"role": "research"}, {"chat": other_chat}, {"workspace": other_project}, {"new": True},
                        {"selection": {**CODEX, "model": "gpt-b"}}, {"selection": {**AGY, "model": "gpt-a"}}):
            with self.subTest(options=options):
                call = self.send(**options)
                self.assertIsNone(call["resumed"])
                self.assertIn("rolündesin", call["prompt"])
        self.assertEqual(len({call["session"] for call in self.calls}), len(self.calls))
        self.assertEqual(first["folder"], self.workspace)

    def test_effort_and_a_subfolder_keep_the_session(self):
        first = self.send()
        call = self.send(selection={**CODEX, "effort": "low"}, workspace=self.workspace / "src")
        self.assertEqual((call["resumed"], call["effort"], call["folder"]), (first["session"], "low", self.workspace))

    def test_changed_permission_is_announced_once(self):
        self.assertIn("salt okunur", self.send()["prompt"])
        first, second, back = self.send("Edit", write=True), self.send("More", write=True), self.send("Look")
        self.assertRegex(first["prompt"], r"^Bu işte .*dosya değiştirebilir.*\n\nEdit$")
        self.assertEqual(second["prompt"], "More")
        self.assertRegex(back["prompt"], r"^Bu iş salt okunur.*\n\nLook$")

    def test_message_that_failed_can_be_sent_again_in_the_same_session(self):
        self.answer = [RuntimeError("quota"), "ok", RuntimeError("quota"), "ok"]
        with self.assertRaisesRegex(RuntimeError, r"^testing: quota$"):
            self.send("First")
        # Nobody knows whether the agent has seen its opening, so it goes out again.
        self.assertIn("rolündesin", self.send("First")["prompt"])
        with self.assertRaisesRegex(RuntimeError, r"quota Oturum artık açılmıyorsa --new"):
            self.send("Second")
        self.assertEqual(self.send("Second")["prompt"], "Second")
        self.assertEqual({call["session"] for call in self.calls}, {"testing-1"})

    def test_sum_that_the_provider_reported_is_kept_for_the_next_message(self):
        seen = []

        def run_task(task, workspace, prompt, session):
            seen.append((session.id, session.counted))
            session.id, session.counted, session.tokens = "s", {"input": len(seen)}, {"input": 5, "cached": 6, "output": 7}
            if len(seen) == 2:
                raise RuntimeError("quota")
            return "ok"

        with patch.object(agents, "run_task", run_task), patch.object(agents.usage, "record") as record:
            self.send_only()
            with self.assertRaises(RuntimeError):
                self.send_only()
            self.send_only()
            self.send_only(new=True)
        self.assertEqual(seen, [(None, None), ("s", {"input": 1}), ("s", {"input": 2}), (None, None)])
        host, role, selection, _, tokens, _ = record.call_args.args
        self.assertEqual((host, role, selection, tokens), (self.folder.name, "testing", CODEX, {"input": 5, "cached": 6, "output": 7}))
        self.assertEqual([call.args[-1] for call in record.call_args_list], [True, False, True, True])

    def send_only(self, **options):
        return agents.send(self.chat, "testing", CODEX, self.workspace, "Do it", **options)

    def test_opening_is_repeated_when_the_provider_names_no_session(self):
        self.named = False
        for _ in range(2):
            self.assertIn("rolündesin", self.send()["prompt"])

    def test_file_cut_off_by_a_crash_starts_a_new_session(self):
        self.send()
        for content in ("", "{", "[]", '{"session": "x"}'):
            with self.subTest(content=content):
                (self.chat / "testing.json").write_text(content)
                self.assertIsNone(self.send()["resumed"])

    def test_messages_to_one_agent_wait_for_each_other_and_other_agents_do_not(self):
        self.answer = lambda call: time.sleep(0.3) or "ok"
        threads = [threading.Thread(target=self.send, kwargs={"role": role}) for role in ("testing", "testing", "research")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        one, two = sorted((call for call in self.calls if call["role"] == "testing"), key=lambda call: call["start"])
        other, = (call for call in self.calls if call["role"] == "research")
        self.assertGreaterEqual(two["start"], one["end"])
        self.assertEqual(two["resumed"], one["session"])
        self.assertLess(other["start"], one["end"])


class LargeSessions(ChatCase):
    """The Chief is told when a session has become expensive to continue."""

    def setUp(self):
        super().setUp()
        self.size = 0

    def run_task(self, task, workspace, prompt, session):
        answer = super().run_task(task, workspace, prompt, session)
        session.seen({"type": "assistant", "message": {"usage": {"input_tokens": self.size}}})
        return answer

    def reply(self, size, role="execution", **options):
        self.size = size
        return agents.send(self.chat, role, ROLES[role], self.workspace, "Do it", **options)

    def saved(self, role="execution"):
        return json.loads((self.chat / f"{role}.json").read_text(encoding="utf-8"))

    def test_line_comes_above_the_limit_and_again_only_after_more_growth(self):
        self.assertEqual(self.reply(100_000), "ok")
        self.assertEqual(self.reply(138_200), "ok\n\n[orchestra] execution oturumu büyüdü: her adımda yaklaşık 138 bin "
                         "token okuyor (2 mesaj). Aynı işi yine burada sürdür; --new yalnız bununla hiç ilgisi olmayan "
                         "iş için.")
        self.assertEqual(self.reply(188_199), "ok")
        self.assertIn("188 bin token okuyor (4 mesaj)", self.reply(188_200))
        self.assertEqual((self.saved()["context"], self.saved()["messages"]), (188_200, 4))

    def test_new_session_starts_over(self):
        self.reply(200_000)
        self.assertEqual(self.reply(10, new=True), "ok")
        self.assertEqual((self.saved()["context"], self.saved()["messages"]), (10, 1))
        self.assertIn("(2 mesaj)", self.reply(120_000))

    def test_message_without_a_size_keeps_the_last_one(self):
        self.reply(90_000)
        self.reply(0)
        self.assertEqual((self.saved()["context"], self.saved()["messages"]), (90_000, 2))

    def test_chief_and_a_provider_without_a_session_get_no_line(self):
        self.assertEqual(self.reply(500_000, role="chief"), "ok")
        self.named = False
        self.assertEqual(self.reply(500_000), "ok")
        self.assertNotIn("messages", self.saved())

    def test_file_from_before_the_counting_still_opens(self):
        self.reply(10)
        old = {key: value for key, value in self.saved().items() if key not in ("context", "messages")}
        (self.chat / "execution.json").write_text(json.dumps(old))
        self.assertIn("(1 mesaj)", self.reply(120_000))
        self.assertEqual(self.calls[-1]["resumed"], self.calls[0]["session"])

    def test_codex_tells_the_size_in_its_session_record(self):
        sessions = self.folder / "codex" / "sessions" / "2026"
        sessions.mkdir(parents=True)
        count = lambda info: json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": info}})
        (sessions / "rollout-x-testing-1.jsonl").write_text("\n".join([
            count({"last_token_usage": {"input_tokens": 5}}), count({"last_token_usage": {"input_tokens": 150_000}}),
            count(None), count({"last_token_usage": None}), "{"]))
        with patch.dict(os.environ, CODEX_HOME=str(self.folder / "codex")):
            self.assertIn("150 bin", self.reply(999_000, role="testing"))
            self.assertIsNone(agents.usage.codex_context("another"))


class Evidence(ChatCase):
    """What an agent says about its changes is compared with what git sees."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        for name in ("clean.py", "dirty.py", "gone.py", ".gitignore"):
            (self.workspace / name).write_text("ignored/\n" if name == ".gitignore" else "one\n")
        self.git("add", ".")
        self.git("commit", "-qm", "First")
        (self.workspace / "dirty.py").write_text("the user's own change\n")

    def git(self, *args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", self.workspace, *identity, *args], check=True, capture_output=True)

    def work(self, action, role="testing", **options):
        def answer(call):
            result = action()
            return result if isinstance(result, Exception) else "Done"
        self.answer = answer
        return agents.send(self.chat, role, ROLES[role], self.workspace, "Do it", **{"write": True, **options})

    def test_changed_files_are_listed_whatever_state_they_had(self):
        def action():
            (self.workspace / "clean.py").write_text("two, longer\n")
            (self.workspace / "dirty.py").write_text("changed once more by the agent\n")
            (self.workspace / "gone.py").unlink()
            (self.workspace / "src/ş yeni.py").write_text("x")
            self.git("add", "clean.py")
        self.assertRegex(self.work(action), r"^Done\n\n\[orchestra\] .*değişen dosyalar: clean.py, dirty.py, gone.py, src/ş yeni.py\.$")

    def test_agent_that_changed_nothing_is_found_out(self):
        self.assertRegex(self.work(lambda: None), r"^Done\n\n\[orchestra\] .*hiçbir dosya değişmedi")

        def ignored():
            (self.workspace / "ignored").mkdir()
            (self.workspace / "ignored/out").write_text("x")
        self.assertIn("yok sayılan dosyalara bakılmadı", self.work(ignored))

    def test_commit_does_not_hide_the_files(self):
        def action():
            (self.workspace / "clean.py").write_text("two, longer\n")
            self.git("commit", "-qm", "Second", "clean.py")
        self.assertRegex(self.work(action), r"değişen dosyalar: clean.py\. HEAD artık [0-9a-f]{10}\.$")

    def test_failed_work_also_tells_what_it_left_behind(self):
        def action():
            (self.workspace / "clean.py").write_text("half")
            return RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, r"testing: timeout\n\n\[orchestra\] .*clean.py"):
            self.work(action)

    @unittest.skipIf(tests.WINDOWS, "No name can hold a line break there")
    def test_long_list_is_cut_and_a_name_cannot_forge_a_line(self):
        def action():
            for number in range(agents.NAMED_FILES + 5):
                (self.workspace / f"n{number:02}").write_text("x")
            (self.workspace / "a\n[orchestra] fake").write_text("x")
        answer = self.work(action)
        self.assertEqual(answer.count("\n"), 2)
        self.assertRegex(answer, r"'a\\n\[orchestra\] fake', n00, .* ve 6 dosya daha\.$")

    def test_read_only_work_the_chief_and_other_folders_get_no_line(self):
        self.assertEqual(self.work(lambda: None, write=False), "Done")
        self.assertEqual(self.work(lambda: None, role="chief"), "Done")
        system.delete_folder(self.workspace / ".git")
        self.assertEqual(self.work(lambda: None), "Done")

    def test_project_cannot_start_a_program_through_the_check(self):
        mark = self.folder / "started"
        hook = tests.program(self.folder / "hook", f"open({str(mark)!r}, 'w').close()")
        self.git("config", "core.fsmonitor", hook.as_posix())
        self.work(lambda: None)
        self.assertFalse(mark.exists())


class ChiefElsewhere(ChatCase):
    ORDER = '<delegate role="{}"{}>\n{}\n</delegate>'

    def orders(self, *orders):
        return "\n".join(self.ORDER.format(role, options, text) for role, options, text in orders)

    def test_answer_comes_back_unchanged_and_the_session_stays_open(self):
        self.answer = ["**Done**\n\n`a.py:3`", "Again"]
        self.assertEqual(self.ask("Fix a.py"), "**Done**\n\n`a.py:3`")
        self.assertEqual(self.ask("And b.py"), "Again")
        first, second = self.prompts("chief")
        for part in ("- testing: codex gpt-a, efor high", "- execution: opencode oc/free", "<delegate role=", "Alt ajan bu sohbeti görmez"):
            self.assertIn(part, first)
        self.assertNotIn("chief:", first)
        self.assertEqual(second, "And b.py")
        self.assertEqual(self.calls[1]["resumed"], self.calls[0]["session"])

    def test_chief_directs_agents_until_it_is_satisfied(self):
        self.answer = [
            "Let me check.\n" + self.orders(("testing", "", "Run the tests"), ("research", "", "Read the docs")),
            "2 failed", "docs say x",
            self.orders(("testing", "", "Which two?")),
            "a and b",
            "a and b fail because of x.",
        ]
        self.assertEqual(self.ask(), "a and b fail because of x.")
        chief = self.prompts("chief")
        self.assertRegex(chief[1], r'<result role="testing">\n.+\n</result>\n<result role="research">\n.+\n</result>')
        self.assertEqual(chief[2], '<result role="testing">\na and b\n</result>')
        # The correction reaches the agent that did the work, without its opening.
        self.assertEqual(self.prompts("testing")[1], "Which two?")
        self.assertEqual(len({call["session"] for call in self.calls}), 3)

    def test_agents_that_read_run_together_and_one_that_writes_runs_alone(self):
        rounds = [self.orders(("testing", "", "t"), ("research", "", "r"), ("execution", ' write="true"', "e"),
                              ("research", "", "again"), ("computer_use", "", "c")), "Done"]
        self.answer = lambda call: rounds.pop(0) if call["role"] == "chief" else time.sleep(0.2) or "ok"
        self.ask(write=True)
        testing, research, execution, again, screen = sorted(self.calls[1:-1], key=lambda call: (call["start"], call["role"] != "testing"))
        self.assertLess(max(testing["start"], research["start"]), min(testing["end"], research["end"]))
        self.assertGreaterEqual(execution["start"], max(testing["end"], research["end"]))
        self.assertGreaterEqual(again["start"], execution["end"])
        self.assertGreaterEqual(screen["start"], again["end"])
        self.assertEqual([call["write"] for call in self.calls], [True, False, False, True, False, False, True])

    def test_agent_cannot_write_when_the_message_was_read_only(self):
        self.answer = [self.orders(("execution", ' write="true"', "Edit")), "May I?"]
        self.assertEqual(self.ask(), "May I?")
        self.assertEqual(self.prompts("execution"), [])
        self.assertIn("izin iste", self.prompts("chief")[1])

    def test_problem_with_an_agent_goes_to_the_chief(self):
        self.answer = [self.orders(("debugging", "", "a"), ("chief", "", "b"), ("testing", "", "c")), RuntimeError("quota"), "Sorry"]
        self.assertEqual(self.ask(), "Sorry")
        results = self.prompts("chief")[1]
        self.assertEqual(results.count('status="error"'), 3)
        self.assertEqual(results.count("atanmamış"), 2)
        self.assertIn("testing: quota", results)

    def test_order_is_read_however_the_chief_lays_it_out(self):
        for text in ('<delegate role="testing">Run</delegate>', '  <delegate role="testing" write="false">\n\nRun\n</delegate>  ',
                     '```xml\n<delegate new="true" role="testing">\nRun\n</delegate>\n```'):
            with self.subTest(text=text):
                (self.chat / "testing.json").unlink(missing_ok=True)  # An open session would stop the block with new="true".
                self.answer = [text, "ok", "Done"]
                self.assertEqual(self.ask(), "Done")
                self.assertTrue(self.prompts("testing")[-1].endswith("Run"))
        self.answer = ["Write `<delegate role=\"testing\">` to give work."]
        self.assertIn("<delegate", self.ask("How does it work?"))

    def test_endless_delegation_ends(self):
        order = self.orders(("testing", "", "Again"))
        self.answer = lambda call: order if call["role"] == "chief" else "ok"
        self.assertIn("sınırına", self.ask())
        self.assertEqual(len(self.prompts("testing")), agents.MAX_ROUNDS)
        self.assertIn("artık iş veremezsin", self.prompts("chief")[-1])

    def test_message_is_delivered_once_and_kept_after_a_failure(self):
        self.answer = [RuntimeError("quota"), "Done", "Note"]
        with self.assertRaises(RuntimeError):
            self.ask("Fix the bug")
        self.assertEqual(self.ask(None), "Done")
        self.assertTrue(self.prompts("chief")[1].endswith("Fix the bug"))
        with self.assertRaisesRegex(ValueError, "zaten iletildi"):
            self.ask(None)
        self.assertEqual(self.ask(None, note="The picture shows a cat"), "Note")
        self.assertEqual(self.prompts("chief")[-1], "Aracı sohbetin notu: The picture shows a cat")

    def test_no_message_is_lost_when_an_earlier_one_did_not_arrive(self):
        self.answer = [RuntimeError("quota"), "Done", "Next"]
        with self.assertRaises(RuntimeError):
            self.ask("Fix\u2028a.py")
        self.assertEqual(self.ask("Try again", note="picture"), "Done")
        self.assertRegex(self.prompts("chief")[1], r"(?s)ulaşmamış önceki mesajları.*:\n\nFix\u2028a.py\n\n"
                         r"Kullanıcının son mesajı:\n\nTry again\n\nAracı sohbetin notu: picture$")
        with (self.chat / "messages.jsonl").open("a") as handle:
            handle.write('"Thanks"\n')  # Codex sends a message again after a stopped turn.
        self.ask("Thanks")
        self.assertEqual(self.prompts("chief")[2], "Thanks")

    def test_chief_learns_about_changed_roles(self):
        self.ask("One")
        changed = {**ROLES, "testing": {**CODEX, "model": "gpt-b"}}
        self.ask("Two", roles=changed)
        self.ask("Three", roles=changed)
        _, second, third = self.prompts("chief")
        self.assertRegex(second, r"(?s)^Alt ajanların.*- testing: codex gpt-b, efor high.*\n\nTwo$")
        self.assertEqual(third, "Three")


FAKE = '''import json, os, sys, time
from pathlib import Path
tool, args = Path(sys.argv[0]).stem, sys.argv[1:]
value = lambda name: args[args.index(name) + 1] if name in args else None
if args == ["app-server"]:
    questions = [json.loads(sys.stdin.readline()) for _ in range(3)]
    limit = {"usedPercent": 30, "windowDurationMins": 10080, "resetsAt": None}
    print(json.dumps({"id": questions[-1]["id"], "result": {"rateLimits": {"primary": None, "secondary": limit}}}))
    sys.exit()
prompt = sys.stdin.read() if tool in ("codex", "claude") and args[-1] != "/usage" else args[-1]
old = {"codex": "resume", "agy": "--conversation", "opencode": "--session", "claude": "--resume"}[tool]
session = value(old) or f"{tool}-{os.getpid()}"
here = Path(sys.argv[0]).parent
with open(here / "log", "a") as log:
    log.write(json.dumps({"tool": tool, "args": args, "prompt": prompt, "cwd": os.getcwd(), "old": value(old),
                          "session": session, "task": os.environ.get("ORCHESTRA_TASK")}) + "\\n")
answer = f"{tool} answer"
if args[-1:] == ["/usage"]:
    print("Current session: 4% used · 16m of 5h · resets Dec 25 at 4:50am (Europe/Istanbul)")
    sys.exit()
if args[:1] == ["usage"]:
    print("Gemini Models\\tWeekly Limit Remaining\\t6%\\t2026-12-27T17:58:49Z")
    sys.exit()
if tool == "agy" and "bekle" in prompt:
    answer = '<delegate role="testing">sleep</delegate>'
if tool == "codex":
    print(json.dumps({"type": "thread.started", "thread_id": session}), flush=True)
    if prompt.endswith("sleep"):
        (here / "agent").write_text(str(os.getpid()))
        time.sleep(12)
    Path(value("--output-last-message")).write_text(answer)
elif tool == "agy":
    print(json.dumps({"event": "init", "conversation_id": session}))
    used = {"input_tokens": 1200, "cache_read_tokens": 30, "output_tokens": 4}
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": answer, "usage": used}}))
elif tool == "claude":
    print(json.dumps({"type": "system", "subtype": "init", "session_id": session}))
    print(json.dumps({"type": "result", "is_error": False, "result": answer}))
else:
    print(json.dumps({"type": "text", "sessionID": session, "part": {"text": answer}}))
'''


class CommandLine(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.home, self.codex_home = self.folder / "orchestra", self.folder / "codex-home"
        for folder in (self.home, self.codex_home, self.folder / "bin", self.folder / "project"):
            folder.mkdir()
        for tool in ("codex", "agy", "opencode", "claude"):
            tests.program(self.folder / "bin" / tool, FAKE)
        self.env = dict(os.environ)
        self.env.update(ORCHESTRA_HOME=str(self.home), CODEX_HOME=str(self.codex_home), CODEX_THREAD_ID="chat-1",
                        PATH=f"{self.folder / 'bin'}{os.pathsep}{os.environ['PATH']}")
        self.save({**ROLES, "debugging": {"provider": "claude", "model": "opus"}})

    def save(self, roles, name="orchestra-role-models.json"):
        (self.codex_home / name).write_text(json.dumps(roles))

    def start(self, *args, **env):
        return subprocess.Popen([sys.executable, str(ROOT / "orchestra"), *args], cwd=self.folder / "project", text=True,
                                env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def orchestra(self, *args, code=0, **env):
        process = self.start(*args, **env)
        stdout, stderr = process.communicate(timeout=20)
        self.assertEqual(process.returncode, code, stderr)
        return stdout if code == 0 else stderr

    def log(self):
        log = self.folder / "bin" / "log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_every_provider_continues_its_session(self):
        for role, tool in (("testing", "codex"), ("research", "agy"), ("execution", "opencode"), ("debugging", "claude")):
            with self.subTest(role=role):
                self.assertEqual(self.orchestra("agent", role, "It's ’first’"), f"{tool} answer\n")
                # Claude Code has no sandbox on Windows, so its roles only read there.
                write = () if tests.WINDOWS and tool == "claude" else ("--write",)
                self.assertEqual(self.orchestra("agent", role, *write, "second"), f"{tool} answer\n")
                first, second = self.log()[-2:]
                self.assertEqual((first["tool"], first["old"], second["old"]), (tool, None, first["session"]))
                self.assertIn("It's ’first’", first["prompt"])
                self.assertEqual((first["cwd"], first["task"]), (str(self.folder / "project"), "1"))

    @unittest.skipUnless(tests.WINDOWS, "Claude Code has a sandbox here")
    def test_claude_role_does_not_write_without_a_sandbox(self):
        self.assertIn("WSL2", self.orchestra("agent", "debugging", "--write", "x", code=2))
        self.assertEqual(self.log(), [])

    def test_stored_message_reaches_the_chief_and_only_the_answer_is_printed(self):
        waiting = self.home / "chats" / "codex" / "chat-1" / "messages.jsonl"
        waiting.parent.mkdir(parents=True)
        waiting.write_text('"Merhaba"\n')
        self.assertEqual(self.orchestra("chief"), "agy answer\n")
        self.assertTrue(self.log()[0]["prompt"].split("\n\nBu modda")[0].endswith("Merhaba"))
        self.assertIn("zaten iletildi", self.orchestra("chief", code=2))

    def test_use_of_the_agents_is_shown_without_what_was_said(self):
        self.orchestra("agent", "research", "secret question")
        text = self.orchestra("usage")
        self.assertIn("| `research` | antigravity `gemini-a` | 1 | 1.200 | 30 | 4 |", text)
        self.assertIn("antigravity Gemini Models, haftalık kota: %6 kaldı", text)
        self.assertIn("codex haftalık kota: %70 kaldı\n", text)
        (row,) = json.loads(self.orchestra("usage", "--days", "1", "--json"))
        self.assertEqual((row["role"], row["input"]), ("research", 1200))
        self.assertNotIn("secret", (self.home / "usage.jsonl").read_text())
        self.assertIn("pozitif", self.orchestra("usage", "--days", "0", code=2))

    def test_agents_are_refused_where_they_must_not_or_cannot_run(self):
        both = {"ANTIGRAVITY_ROOT_CONVERSATION_ID": "chat-2"}
        for message, env, args in (
            ("Alt ajan başka ajan", {"ORCHESTRA_TASK": "1"}, ()), ("sandbox dışında", {"CODEX_SANDBOX": "seatbelt"}, ()),
            ("sohbetinin içinden", {"CODEX_THREAD_ID": ""}, ()), ("--host", both, ()),
            ("kapalı veya duraklatılmış", both, ("--host", "antigravity")), ("geçersiz", {"CODEX_THREAD_ID": "../x"}, ()),
            ("sandbox dışında", {"ORCHESTRA_HOME": tests.UNWRITABLE}, ()),
        ):
            with self.subTest(message=message, env=env):
                self.assertIn(message, self.orchestra("agent", "testing", "hi", *args, code=2, **env))
        self.assertIn("atanmamış", self.orchestra("agent", "reasoning", "hi", code=2))
        self.assertIn("boş olamaz", self.orchestra("agent", "testing", " ", code=2))
        (self.codex_home / "orchestra-paused").write_text("model\n")
        self.assertIn("duraklatılmış", self.orchestra("agent", "testing", "hi", code=2))
        self.assertEqual(self.log(), [])

    def test_chosen_model_set_covers_the_manual_profile(self):
        chosen = {"version": 1, "set": "quality", "run_id": "r", "created_at": "c",
                  "roles": {"chef": AGY, "testing": {"provider": "codex", "model": "from-set"}}}
        for content, model in ((json.dumps(chosen), "from-set"), (json.dumps({**chosen, "version": 2}), "gpt-a"), ("{", "gpt-a")):
            with self.subTest(content=content):
                (self.codex_home / "orchestra-active-set.json").write_text(content)
                self.orchestra("agent", "testing", "hi")
                args = self.log()[-1]["args"]
                self.assertEqual(args[args.index("--model") + 1], model)

    def test_antigravity_chat_uses_its_own_profile(self):
        self.orchestra("roles", "set", "testing", "opencode", "x/y", code=2)
        self.orchestra("roles", "set", "testing", "codex", "own-model")
        self.orchestra("agent", "testing", "hi", CODEX_THREAD_ID="", ANTIGRAVITY_ROOT_CONVERSATION_ID="chat-1")
        self.assertIn("own-model", self.log()[-1]["args"])
        self.assertTrue((self.home / "chats" / "antigravity" / "chat-1" / "testing.json").exists())

    def test_claude_chat_uses_its_own_profile(self):
        claude = {"CODEX_THREAD_ID": "", "CLAUDE_CODE_SESSION_ID": "chat-1"}
        self.assertIn("Claude Code Orchestra: Etkin", self.orchestra("roles", "set", "testing", "codex", "own-model", **claude))
        self.assertIn("Antigravity Orchestra: Kapalı", self.orchestra("roles", "show"))
        self.assertIn("own-model", self.orchestra("roles", "--host", "claude", "show"))
        self.assertIn("own-model", self.orchestra("roles", "show", "--host", "claude"))
        self.orchestra("agent", "testing", "hi", **claude)
        self.assertIn("own-model", self.log()[-1]["args"])
        self.assertTrue((self.home / "chats" / "claude" / "chat-1" / "testing.json").exists())
        # Codex may have been started from a Claude Code chat and then carries both ids.
        both = {"CLAUDE_CODE_SESSION_ID": "chat-1"}
        self.assertIn("codex, claude", self.orchestra("agent", "testing", "hi", code=2, **both))
        self.orchestra("agent", "testing", "hi", "--host", "codex", **both)
        self.assertNotIn("own-model", self.log()[-1]["args"])

    def test_stopping_the_chief_stops_the_agent_it_started(self):
        chat = self.home / "chats" / "codex" / "chat-1"
        chat.mkdir(parents=True)
        (chat / "stop").write_text("an earlier turn")
        mark = self.folder / "bin" / "agent"
        for name, stop in (("command", lambda: process.send_signal(signal.SIGTERM)),
                           ("turn", lambda: (chat / "stop").write_text("this turn"))):
            with self.subTest(name):
                mark.unlink(missing_ok=True)
                process = self.start("chief", "--note", "bekle")
                self.addCleanup(process.communicate)
                self.addCleanup(process.kill)
                deadline = time.monotonic() + 8
                while not (mark.exists() and mark.read_text()) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertIsNone(process.poll())
                stop()
                killed = tests.WINDOWS and name == "command"  # It gets no chance to end by itself there.
                self.assertEqual(process.wait(timeout=8), 1 if killed else 130)
                self.assertFalse(tests.is_running(int(mark.read_text())))
                if killed:
                    continue
                # The agent's session survives, so the work can go on in it.
                saved = json.loads((chat / "testing.json").read_text())
                self.assertEqual(saved["session"], self.log()[-1]["session"])

    def test_chats_left_alone_for_a_month_are_forgotten(self):
        for name, days in (("old", 31), ("recent", 29)):
            folder = self.home / "chats" / "antigravity" / name
            folder.mkdir(parents=True)
            (folder / "testing.json").write_text("{}")
            os.utime(folder, (time.time() - days * 86400,) * 2)
        self.orchestra("agent", "testing", "hi")
        self.assertEqual({path.name for path in (self.home / "chats").glob("*/*")}, {"recent", "chat-1"})


if __name__ == "__main__":
    unittest.main()
