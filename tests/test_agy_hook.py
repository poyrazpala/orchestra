import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from hooks import agy_hook


ROOT = Path(__file__).resolve().parents[1]
COMMAND = agy_hook.orchestra_command() if tests.WINDOWS else str(ROOT / "orchestra")
ROLES = {"testing": {"provider": "codex", "model": "m"}}
CHANGE = ("\n<USER_SETTINGS_CHANGE>\nThe user changed setting `Model Selection` from {} to {}. "
          "No need to comment on this change if the user doesn't ask about it.\n</USER_SETTINGS_CHANGE>")


ANSWER = {"type": "PLANNER_RESPONSE", "source": "MODEL", "content": "ok"}


def message(text, change=None):
    content = f"<USER_REQUEST>\n{text}\n</USER_REQUEST>"
    return {"type": "USER_INPUT", "content": content + (CHANGE.format(*change) if change else "")}


class HookCase(unittest.TestCase):
    """Runs the hook the way Antigravity does: one process per model call, JSON in and out."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.settings = self.home / ".gemini" / "antigravity-cli" / "settings.json"
        self.settings.parent.mkdir(parents=True)
        self.profile = self.home / ".orchestra" / "agy-orchestra.json"
        self.transcript = self.home / "transcript_full.jsonl"
        self.env = {**os.environ, **tests.home(self.home)}
        self.env.pop("ORCHESTRA_HOME")
        self.choose("Gemini 4 Neon (High)")

    def choose(self, model):
        """What /model leaves in the settings of Antigravity."""
        self.settings.write_text(json.dumps({"model": model}))

    def orchestra(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "orchestra"), *args], env=self.env, text=True,
                              capture_output=True, timeout=20)

    def activate(self):
        result = self.orchestra("roles", "set", "testing", "codex", "m")
        self.assertEqual(result.returncode, 0, result.stderr)

    def state(self):
        result = self.orchestra("roles", "show", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def call(self, *rows, raw=None, **event):
        """Run the hook for one model call and return its answer."""
        if rows:
            self.transcript.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        event = {"conversationId": "c", "rootConversationId": "c", "transcriptPath": str(self.transcript),
                 "invocationNum": 0, "hookEventName": "PreInvocation", **event}
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "hooks/agy_hook.py")], env=self.env, text=True,
                                input=json.dumps(event) if raw is None else raw, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return json.loads(result.stdout)

    def assertPaused(self, answer):
        # Antigravity rejects the whole answer if it has any other key.
        self.assertEqual(set(answer), {"injectSteps"})
        step, = answer["injectSteps"]
        self.assertEqual((set(step), set(step["systemMessage"])), ({"systemMessage"}, {"systemMessage"}))
        self.assertIn("artık geçerli değil", step["systemMessage"]["systemMessage"])
        self.assertIn("tekrar açmak için /orchestra", step["systemMessage"]["systemMessage"])
        self.assertEqual(self.state(), {"active": False, "paused_by": "model", "roles": ROLES})

    def text(self, answer):
        """What the hook tells the model, or nothing."""
        self.assertLessEqual(set(answer), {"injectSteps"})
        return "".join(step["systemMessage"]["systemMessage"] for step in answer.get("injectSteps", []))

    def assertActive(self, answer):
        self.assertNotIn("ORCHESTRA_PAUSED", self.text(answer))
        self.assertTrue(self.state()["active"])


class ModelChoice(HookCase):
    def setUp(self):
        super().setUp()
        self.activate()

    def test_switching_models_pauses_orchestra_and_tells_the_model(self):
        self.assertPaused(self.call(message("Devam et", ("Gemini 4 Neon (High)", "Claude Opus 5.5 (Medium)"))))

    def test_first_message_of_a_new_chat_is_not_a_switch(self):
        self.assertActive(self.call(message("Merhaba", ("None", "Gemini 4 Neon (High)"))))

    def test_text_typed_by_the_user_is_not_a_switch(self):
        self.assertActive(self.call(message("Bu ne demek?" + CHANGE.format("A", "B"))))

    def test_only_the_newest_message_counts(self):
        old = message("Eski", ("A", "B"))
        self.assertActive(self.call(old, {"type": "PLANNER_RESPONSE", "content": "ok"}, message("Yeni")))

    def test_other_rows_and_broken_lines_after_the_message_do_not_hide_it(self):
        self.call(message("Devam", ("A", "B")), {"type": "TOOL", "content": "USER_INPUT"})
        with self.transcript.open("a") as handle:
            handle.write('{"type": "USER_INPUT", "conte')
        self.assertFalse(self.state()["active"])
        self.assertEqual(self.orchestra("roles", "resume").returncode, 0)
        self.assertPaused(self.call())

    def test_choice_made_before_the_first_message_pauses_too(self):
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertPaused(self.call(message("Merhaba", ("None", "Claude Opus 5.5 (Medium)"))))

    def test_choice_made_during_a_turn_stops_orchestra_at_the_next_call(self):
        self.assertActive(self.call(message("Çalış"), invocationNum=3))
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertPaused(self.call(message("Çalış"), invocationNum=4))

    def test_typing_model_or_effort_pauses_even_without_a_change(self):
        def type_in(text):
            time.sleep(0.01)
            with (self.settings.parent / "history.jsonl").open("a") as handle:
                handle.write(json.dumps({"display": text, "timestamp": time.time_ns() // 1_000_000}) + "\n")

        profile = json.loads(self.profile.read_text())
        del profile["activated_at"]  # As an earlier version has saved it.
        self.profile.write_text(json.dumps(profile))
        type_in("/model")
        time.sleep(0.01)
        self.assertActive(self.call(message("Merhaba")))
        for command in ("/model", "/effort"):
            with self.subTest(command=command):
                type_in("/models")
                self.assertActive(self.call(message("Merhaba")))
                type_in(command)
                self.assertPaused(self.call(message("Devam")))
                time.sleep(0.01)
                self.assertEqual(self.orchestra("roles", "resume").returncode, 0)

    def test_the_name_alone_opens_orchestra_again(self):
        for word in ("orchestra", "/orchestra"):
            with self.subTest(word=word):
                self.assertEqual(self.orchestra("roles", "pause").returncode, 0)
                self.call(message("orchestra nedir?"))
                self.assertFalse(self.state()["active"])
                text = self.text(self.call(message(word, ("A", "B"))))
                self.assertEqual("roles show --host antigravity" in text, word != "/orchestra")
                self.assertTrue(self.state()["active"])
                self.assertActive(self.call(message("Devam")))

    def test_resuming_accepts_the_new_model(self):
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertPaused(self.call(message("Merhaba")))
        self.assertEqual(self.orchestra("roles", "resume").returncode, 0)
        self.assertActive(self.call(message("Orchestra ile devam")))

    def test_profile_from_before_the_hook_is_not_paused_without_a_known_model(self):
        self.profile.write_text(json.dumps({"active": True, "paused_by": None, "roles": {"chef": ROLES["testing"]}}))
        self.assertActive(self.call(message("Merhaba")))
        self.assertEqual(self.state()["roles"], {"chief": ROLES["testing"]})

    def test_missing_or_broken_antigravity_settings_do_not_pause(self):
        for content in ("{", "[]", '{"model": null}', None):
            with self.subTest(content=content):
                self.settings.unlink(missing_ok=True)
                if content is not None:
                    self.settings.write_text(content)
                self.assertActive(self.call(message("Merhaba")))

    def test_subagents_and_delegated_tasks_do_not_pause(self):
        switch = message("Görev", ("A", "B"))
        self.assertActive(self.call(switch, conversationId="sub"))
        self.env["ORCHESTRA_TASK"] = "1"
        self.assertActive(self.call(switch))


class ChiefInTheChat(HookCase):
    """While Orchestra is active, the chat is the Chief or passes every message on to it."""

    HERE = ("antigravity", "gemini-4-neon-high")

    def chief(self, provider, model, *extra):
        result = self.orchestra("roles", "set", "chief", provider, model, *extra)
        self.assertEqual(result.returncode, 0, result.stderr)

    def note(self, answer):
        return {"type": "SYSTEM_MESSAGE", "content": self.text(answer)}

    def waiting(self):
        path = self.home / ".orchestra" / "chats" / "antigravity" / "c" / "messages.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def setUp(self):
        super().setUp()
        self.activate()

    def test_chat_learns_once_that_it_is_the_chief(self):
        self.chief(*self.HERE)
        answer = self.call(message("Merhaba"))
        text = self.text(answer)
        for part in ("Chief'i sensin", "- testing: codex m", "Alt ajan bu sohbeti görmez", f"{COMMAND} agent ROL",
                     "BypassSandbox true"):
            self.assertIn(part, text)
        self.assertNotIn("- chief", text)
        self.assertEqual(self.call(message("Merhaba"), self.note(answer), message("Devam")), {})
        self.assertEqual(self.waiting(), [])

    def test_chat_without_a_chief_leads_itself(self):
        self.assertIn("Chief'i sensin", self.text(self.call(message("Merhaba"))))

    def test_text_is_repeated_after_a_role_change_a_pause_and_a_long_while(self):
        self.chief(*self.HERE)
        note = self.note(self.call(message("Merhaba")))
        filler = {"type": "TOOL", "content": "x" * 300_000}
        self.assertIn("sensin", self.text(self.call(note, filler, message("Devam"))))
        self.assertEqual(self.call(filler, note, message("Devam")), {})
        self.assertEqual(self.orchestra("roles", "pause").returncode, 0)
        paused = self.note(self.call(note, message("Tek modelle")))
        self.assertIn("artık geçerli değil", paused["content"])
        self.assertEqual(self.orchestra("roles", "resume").returncode, 0)
        self.assertIn("sensin", self.text(self.call(note, paused, message("Orchestra ile"))))
        self.assertEqual(self.orchestra("roles", "set", "testing", "codex", "other").returncode, 0)
        self.assertIn("- testing: codex other", self.text(self.call(note, message("Devam"))))

    def test_chat_passes_messages_on_to_a_chief_on_another_tool(self):
        self.chief("codex", "gpt-x", "--effort", "high")
        first = self.call(message("Hatayı\ndüzelt", ("None", "Gemini 4 Neon (High)")))
        for part in ("codex gpt-x, efor high", "Sen yalnızca aracısın", f"{COMMAND} chief", "--write", "olduğu gibi göster",
                     "BypassSandbox true"):
            self.assertIn(part, self.text(first))
        self.assertEqual(self.waiting(), ["Hatayı\ndüzelt"])
        second = self.text(self.call(message("Hatayı düzelt"), self.note(first), message("Test et")))
        self.assertEqual(self.waiting(), ["Hatayı\ndüzelt", "Test et"])
        self.assertIn(f"{COMMAND} chief", second)
        self.assertLess(len(second), 260)

    def test_every_message_is_passed_on_once_whatever_starts_the_model(self):
        self.chief("codex", "gpt-x")
        first = [message("Uzun iş"), self.note(self.call(message("Uzun iş")))]
        # Antigravity runs a long command in the background and starts the model again when it ends.
        self.assertEqual(self.call(*first, ANSWER, {"type": "SYSTEM_MESSAGE", "content": "Task finished"}), {})
        self.assertEqual(self.waiting(), ["Uzun iş"])
        # A message that is typed during a turn joins it.
        self.assertIn("da kaydedildi", self.text(self.call(*first, ANSWER, message("Bunu da ekle"), invocationNum=2)))
        self.assertEqual(self.waiting(), ["Uzun iş", "Bunu da ekle"])

    def test_chat_on_another_model_than_the_chief_passes_messages_on(self):
        cases = [("gemini-4-neon-high", "Gemini Neon (High)", True), ("gemini-4-neon-xhigh", "Gemini Neon (High)", False),
                 ("claude-opus-5-5-medium", "Claude Opus 5.5 (Medium)", True), ("claude-opus-5-6-medium", "Claude Opus 5.5 (Medium)", False),
                 ("gemini-4-neon-high", "Orchestrator (Neon)", False), ("gemini-4-neon-xhigh", "Orchestrator (Neon)", True),
                 ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)", True), ("gemini-pro-orchestrator", "Orchestrator (Neon)", False),
                 ("gemini-4-neon-high", None, False)]
        for model, label, here in cases:
            with self.subTest(model=model, label=label):
                self.settings.write_text(json.dumps({"model": label, "orchestrator": {"planner": "Gemini Neon (XHigh)"}}))
                self.chief("antigravity", model)
                self.assertEqual("sensin" in self.text(self.call(message("Merhaba"))), here)

    def test_orchestra_command_tool_calls_and_agents_get_no_text(self):
        self.chief("codex", "gpt-x")
        self.assertEqual(self.call(message("/orchestra")), {})
        self.assertEqual(self.call(message("Merhaba"), ANSWER, invocationNum=1), {})
        self.assertEqual(self.call(message("Merhaba"), conversationId="sub"), {})
        self.assertEqual(self.call(message("")), {})
        self.env["ORCHESTRA_TASK"] = "1"
        self.assertEqual(self.call(message("Merhaba")), {})
        self.assertEqual(self.waiting(), [])

    def test_message_is_kept_private_and_inside_its_folder(self):
        self.chief("codex", "gpt-x")
        self.call(message("gizli"))
        folder = self.home / ".orchestra" / "chats" / "antigravity" / "c"
        if not tests.WINDOWS:  # There the home folder is private as a whole.
            self.assertEqual(folder.stat().st_mode & 0o077, 0)
        self.assertEqual(self.call(message("Merhaba"), conversationId="../../x", rootConversationId="../../x"), {})
        self.assertEqual(list((self.home / ".orchestra" / "chats").glob("**/*.jsonl")), [folder / "messages.jsonl"])


class PausedChats(HookCase):
    """A pause applies to every chat, also to those whose history still carries the roles."""

    USED = {"type": "TOOL", "content": "$ orchestra roles show --json\n{...}"}

    def setUp(self):
        super().setUp()
        self.activate()
        self.assertEqual(self.orchestra("roles", "pause").returncode, 0)

    def test_chat_that_used_orchestra_is_told_once(self):
        answer = self.call(message("/orchestra"), self.USED, message("Devam"))
        self.assertPaused(answer)
        note = {"type": "SYSTEM_MESSAGE", "content": answer["injectSteps"][0]["systemMessage"]["systemMessage"]}
        self.assertEqual(self.call(message("/orchestra"), self.USED, message("Devam"), note, message("Sonra")), {})
        # Roles that were shown again after the note need a new one.
        self.assertPaused(self.call(note, self.USED, message("Tekrar")))

    def test_note_is_not_repeated_within_a_turn(self):
        self.assertEqual(self.call(self.USED, message("Devam"), invocationNum=2), {})

    def test_chat_without_orchestra_is_left_alone(self):
        self.assertEqual(self.call(message("Merhaba")), {})

    def test_request_for_orchestra_is_not_answered_with_a_pause(self):
        self.assertEqual(self.call(self.USED, message("/orchestra")), {})

    def test_pause_for_another_reason_and_cleared_roles_stay_silent(self):
        self.assertEqual(self.orchestra("roles", "pause", "--reason", "user").returncode, 0)
        self.assertEqual(self.call(self.USED, message("Devam")), {})
        self.assertEqual(self.orchestra("roles", "clear").returncode, 0)
        self.assertEqual(self.call(self.USED, message("Devam")), {})


class NeverInTheWay(HookCase):
    """Whatever goes wrong, the user's message must still reach the model."""

    def test_no_profile(self):
        self.assertEqual(self.call(message("Merhaba", ("A", "B"))), {})
        self.assertFalse(self.profile.exists())

    def test_broken_input_profile_or_transcript(self):
        self.activate()
        for raw in ("", "{", "[]", "null", '{"invocationNum": 0}', '{"invocationNum": 0, "transcriptPath": 5}'):
            with self.subTest(raw=raw):
                self.assertActive(self.call(raw=raw))
        self.transcript.unlink(missing_ok=True)
        self.assertActive(self.call())
        for content in ("", "{", "[]", '{"active": true, "roles": []}', '{"active": true, "roles": "x"}'):
            with self.subTest(content=content):
                self.profile.write_text(content)
                self.assertEqual(self.call(message("Merhaba", ("A", "B"))), {})

    def test_profile_that_cannot_be_written_does_not_claim_a_pause(self):
        self.activate()
        locked = self.profile if tests.WINDOWS else self.profile.parent
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        self.assertEqual(self.call(message("Devam", ("A", "B"))), {})


class Registration(HookCase):
    def setUp(self):
        super().setUp()
        self.hooks = self.home / ".gemini" / "config" / "hooks.json"

    def test_install_keeps_other_hooks_and_remove_leaves_only_them(self):
        other = {"lint": {"Stop": [{"type": "command", "command": "true"}]}}
        self.hooks.parent.mkdir()
        self.hooks.write_text(json.dumps(other))
        for _ in range(2):  # Installing twice changes nothing.
            result = self.orchestra("hook", "install")
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = json.loads(self.hooks.read_text())
            self.assertEqual(installed.pop("orchestra-model-pause")["PreInvocation"][0]["type"], "command")
            self.assertEqual(installed, other)
        self.assertEqual(self.orchestra("hook", "remove").returncode, 0)
        self.assertEqual(json.loads(self.hooks.read_text()), other)

    def test_installing_covers_a_profile_saved_before_the_hook(self):
        self.profile.parent.mkdir()
        self.profile.write_text(json.dumps({"active": True, "paused_by": None, "roles": {"chef": ROLES["testing"]}}))
        self.assertEqual(self.orchestra("hook", "install").returncode, 0)
        self.assertActive(self.call(message("Merhaba")))
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertEqual(set(self.call(message("Merhaba", ("None", "Claude Opus 5.5 (Medium)")))), {"injectSteps"})
        paused = {"active": False, "paused_by": "model", "roles": {"chief": ROLES["testing"]}}
        self.assertEqual(self.state(), paused)
        self.assertEqual(self.orchestra("hook", "install").returncode, 0)
        self.assertEqual(self.state(), paused)

    def test_linked_hooks_file_stays_a_link(self):
        target = self.home / "dotfiles" / "hooks.json"
        target.parent.mkdir()
        target.write_text("{}")
        self.hooks.parent.mkdir()
        self.hooks.symlink_to(target)
        self.assertEqual(self.orchestra("hook", "install").returncode, 0)
        self.assertTrue(self.hooks.is_symlink())
        self.assertEqual(list(json.loads(target.read_text())), ["orchestra-model-pause"])

    def test_remove_deletes_a_file_that_only_held_this_hook(self):
        self.assertEqual(self.orchestra("hook", "install").returncode, 0)
        self.assertTrue(self.hooks.exists())
        for _ in range(2):
            self.assertEqual(self.orchestra("hook", "remove").returncode, 0)
            self.assertFalse(self.hooks.exists())

    def test_broken_hooks_file_is_not_overwritten(self):
        self.hooks.parent.mkdir()
        for content in ("{ // comment", "[]"):
            self.hooks.write_text(content)
            for action in ("install", "remove"):
                with self.subTest(content=content, action=action):
                    self.assertEqual(self.orchestra("hook", action).returncode, 2)
                    self.assertEqual(self.hooks.read_text(), content)

    def test_empty_hooks_file_is_accepted(self):
        self.hooks.parent.mkdir()
        self.hooks.write_text("\n")
        self.assertEqual(self.orchestra("hook", "install").returncode, 0)
        self.assertEqual(list(json.loads(self.hooks.read_text())), ["orchestra-model-pause"])

    def test_registered_command_works_from_any_folder_and_an_unusual_path(self):
        copy = self.home / ("it's a copy & %PATH%" if tests.WINDOWS else "it's a \"copy\" $HOME")
        copy.mkdir()
        shutil.copy2(ROOT / "orchestra", copy / "orchestra")
        for name in ("core", "hooks", "native"):
            shutil.copytree(ROOT / name, copy / name)
        self.activate()
        result = subprocess.run([sys.executable, str(copy / "orchestra"), "hook", "install"], env=self.env,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        # A module with a standard name in the current folder must not be loaded.
        (self.hooks.parent / "json.py").write_text("raise SystemExit('planted module was loaded')")
        command = json.loads(self.hooks.read_text())["orchestra-model-pause"]["PreInvocation"][0]["command"]
        self.transcript.write_text(json.dumps(message("Devam", ("A", "B"))) + "\n")
        event = {"invocationNum": 0, "transcriptPath": str(self.transcript)}
        result = subprocess.run(command, shell=True, cwd=self.hooks.parent, env=self.env, text=True,
                                input=json.dumps(event), capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertPaused(json.loads(result.stdout))
        # A checkout that was moved or deleted takes its hook with it.
        self.assertEqual(self.orchestra("roles", "resume").stderr, "")
        shutil.rmtree(copy)
        self.assertIn("hook install", self.orchestra("roles", "show").stderr)

    def test_missing_hook_is_pointed_out_without_changing_the_output(self):
        self.activate()
        before = self.orchestra("roles", "show")
        self.assertIn("hook install", before.stderr)
        self.assertEqual(self.orchestra("hook", "install").returncode, 0)
        after = self.orchestra("roles", "show")
        self.assertEqual((after.stderr, after.stdout), ("", before.stdout))


class Listeners(HookCase):
    def test_their_rules_reach_the_chief_only_when_one_has_a_model(self):
        rules = agy_hook.media_rules()
        self.assertIn("sound_engineer sesi dinler", rules)
        self.activate()
        step, = self.call(message("Go"))["injectSteps"]
        self.assertNotIn(rules, step["systemMessage"]["systemMessage"])
        for role in ("sound_engineer", "video_engineer"):
            with self.subTest(role=role):
                self.assertEqual(self.orchestra("roles", "set", role, "antigravity", "gemini-a").returncode, 0)
                step, = self.call(message("Go"))["injectSteps"]
                self.assertIn(rules, step["systemMessage"]["systemMessage"])
                self.orchestra("roles", "unset", role)

    def test_a_missing_rules_file_does_not_break_the_roster(self):
        roles = {"sound_engineer": {"provider": "antigravity", "model": "gemini-a"}}
        with patch.object(agy_hook, "ROOT", self.home):
            self.assertEqual(agy_hook.roster(roles), "- sound_engineer: antigravity gemini-a")


if __name__ == "__main__":
    unittest.main()
