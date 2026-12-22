import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ROLES = {"testing": {"provider": "codex", "model": "m"}}
CHANGE = ("\n<USER_SETTINGS_CHANGE>\nThe user changed setting `Model Selection` from {} to {}. "
          "No need to comment on this change if the user doesn't ask about it.\n</USER_SETTINGS_CHANGE>")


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
        self.profile = self.home / ".orkestra" / "agy-orchestra.json"
        self.transcript = self.home / "transcript_full.jsonl"
        self.env = {**os.environ, "HOME": str(self.home)}
        self.env.pop("ORKESTRA_HOME")
        self.choose("Gemini 4 Neon (High)")

    def choose(self, model):
        """What /model leaves in the settings of Antigravity."""
        self.settings.write_text(json.dumps({"model": model}))

    def orkestra(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "orkestra"), *args], env=self.env, text=True,
                              capture_output=True, timeout=20)

    def activate(self):
        result = self.orkestra("roles", "set", "testing", "codex", "m")
        self.assertEqual(result.returncode, 0, result.stderr)

    def state(self):
        result = self.orkestra("roles", "show", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def call(self, *rows, raw=None, **event):
        """Run the hook for one model call and return its answer."""
        if rows:
            self.transcript.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        event = {"conversationId": "c", "rootConversationId": "c", "transcriptPath": str(self.transcript),
                 "invocationNum": 0, "hookEventName": "PreInvocation", **event}
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "agy_hook.py")], env=self.env, text=True,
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

    def assertActive(self, answer):
        self.assertEqual(answer, {})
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
        self.assertEqual(self.orkestra("roles", "resume").returncode, 0)
        self.assertPaused(self.call())

    def test_choice_made_before_the_first_message_pauses_too(self):
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertPaused(self.call(message("Merhaba", ("None", "Claude Opus 5.5 (Medium)"))))

    def test_choice_made_during_a_turn_stops_orchestra_at_the_next_call(self):
        self.assertActive(self.call(message("Çalış"), invocationNum=3))
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertPaused(self.call(message("Çalış"), invocationNum=4))

    def test_resuming_accepts_the_new_model(self):
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertPaused(self.call(message("Merhaba")))
        self.assertEqual(self.orkestra("roles", "resume").returncode, 0)
        self.assertActive(self.call(message("Orkestra ile devam")))

    def test_profile_from_before_the_hook_is_not_paused_without_a_known_model(self):
        self.profile.write_text(json.dumps({"active": True, "paused_by": None, "roles": {"chef": ROLES["testing"]}}))
        self.assertEqual(self.call(message("Merhaba")), {})
        self.assertEqual(self.state()["roles"], {"chief": ROLES["testing"]})
        self.assertTrue(self.state()["active"])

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
        self.env["ORKESTRA_TASK"] = "1"
        self.assertActive(self.call(switch))


class PausedChats(HookCase):
    """A pause applies to every chat, also to those whose history still carries the roles."""

    USED = {"type": "TOOL", "content": "$ orkestra roles show --json\n{...}"}

    def setUp(self):
        super().setUp()
        self.activate()
        self.assertEqual(self.orkestra("roles", "pause").returncode, 0)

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
        self.assertEqual(self.orkestra("roles", "pause", "--reason", "user").returncode, 0)
        self.assertEqual(self.call(self.USED, message("Devam")), {})
        self.assertEqual(self.orkestra("roles", "clear").returncode, 0)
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
        self.profile.parent.chmod(0o500)
        self.addCleanup(self.profile.parent.chmod, 0o700)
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
            result = self.orkestra("hook", "install")
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = json.loads(self.hooks.read_text())
            self.assertEqual(installed.pop("orkestra-model-pause")["PreInvocation"][0]["type"], "command")
            self.assertEqual(installed, other)
        self.assertEqual(self.orkestra("hook", "remove").returncode, 0)
        self.assertEqual(json.loads(self.hooks.read_text()), other)

    def test_installing_covers_a_profile_saved_before_the_hook(self):
        self.profile.parent.mkdir()
        self.profile.write_text(json.dumps({"active": True, "paused_by": None, "roles": {"chef": ROLES["testing"]}}))
        self.assertEqual(self.orkestra("hook", "install").returncode, 0)
        self.assertEqual(self.call(message("Merhaba")), {})
        self.choose("Claude Opus 5.5 (Medium)")
        self.assertEqual(set(self.call(message("Merhaba", ("None", "Claude Opus 5.5 (Medium)")))), {"injectSteps"})
        paused = {"active": False, "paused_by": "model", "roles": {"chief": ROLES["testing"]}}
        self.assertEqual(self.state(), paused)
        self.assertEqual(self.orkestra("hook", "install").returncode, 0)
        self.assertEqual(self.state(), paused)

    def test_linked_hooks_file_stays_a_link(self):
        target = self.home / "dotfiles" / "hooks.json"
        target.parent.mkdir()
        target.write_text("{}")
        self.hooks.parent.mkdir()
        self.hooks.symlink_to(target)
        self.assertEqual(self.orkestra("hook", "install").returncode, 0)
        self.assertTrue(self.hooks.is_symlink())
        self.assertEqual(list(json.loads(target.read_text())), ["orkestra-model-pause"])

    def test_remove_deletes_a_file_that_only_held_this_hook(self):
        self.assertEqual(self.orkestra("hook", "install").returncode, 0)
        self.assertTrue(self.hooks.exists())
        for _ in range(2):
            self.assertEqual(self.orkestra("hook", "remove").returncode, 0)
            self.assertFalse(self.hooks.exists())

    def test_broken_hooks_file_is_not_overwritten(self):
        self.hooks.parent.mkdir()
        for content in ("{ // comment", "[]"):
            self.hooks.write_text(content)
            for action in ("install", "remove"):
                with self.subTest(content=content, action=action):
                    self.assertEqual(self.orkestra("hook", action).returncode, 2)
                    self.assertEqual(self.hooks.read_text(), content)

    def test_empty_hooks_file_is_accepted(self):
        self.hooks.parent.mkdir()
        self.hooks.write_text("\n")
        self.assertEqual(self.orkestra("hook", "install").returncode, 0)
        self.assertEqual(list(json.loads(self.hooks.read_text())), ["orkestra-model-pause"])

    def test_registered_command_works_from_any_folder_and_an_unusual_path(self):
        copy = self.home / "it's a \"copy\" $HOME"
        copy.mkdir()
        for name in ("orkestra", "providers.py", "agy_hook.py"):
            shutil.copy2(ROOT / name, copy / name)
        self.activate()
        result = subprocess.run([sys.executable, str(copy / "orkestra"), "hook", "install"], env=self.env,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        # A module with a standard name in the current folder must not be loaded.
        (self.hooks.parent / "json.py").write_text("raise SystemExit('planted module was loaded')")
        command = json.loads(self.hooks.read_text())["orkestra-model-pause"]["PreInvocation"][0]["command"]
        self.transcript.write_text(json.dumps(message("Devam", ("A", "B"))) + "\n")
        event = {"invocationNum": 0, "transcriptPath": str(self.transcript)}
        result = subprocess.run(["sh", "-c", command], cwd=self.hooks.parent, env=self.env, text=True,
                                input=json.dumps(event), capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertPaused(json.loads(result.stdout))
        # A checkout that was moved or deleted takes its hook with it.
        self.assertEqual(self.orkestra("roles", "resume").stderr, "")
        shutil.rmtree(copy)
        self.assertIn("hook install", self.orkestra("roles", "show").stderr)

    def test_missing_hook_is_pointed_out_without_changing_the_output(self):
        self.activate()
        before = self.orkestra("roles", "show")
        self.assertIn("hook install", before.stderr)
        self.assertEqual(self.orkestra("hook", "install").returncode, 0)
        after = self.orkestra("roles", "show")
        self.assertEqual((after.stderr, after.stdout), ("", before.stdout))


if __name__ == "__main__":
    unittest.main()
