"""The hook that ties a Claude Code chat to the Chief, run the way Claude Code runs it."""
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

from hooks import agy_hook


ROOT = Path(__file__).resolve().parents[1]
COMMAND = agy_hook.orchestra_command() if tests.WINDOWS else str(ROOT / "orchestra")
OPUS = {"provider": "claude", "model": "opus"}
GEMINI = {"provider": "antigravity", "model": "gemini-a"}
OTHER = {"type": "command", "command": "true"}


class HookCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.settings = self.home / ".claude" / "settings.json"
        self.settings.parent.mkdir()
        self.transcript = self.home / "transcript.jsonl"
        self.profile = self.home / ".orchestra" / "claude-orchestra.json"
        self.chat = self.home / ".orchestra" / "chats" / "claude" / "chat-1"
        self.env = {**os.environ, **tests.home(self.home), "CLAUDE_CODE_ENTRYPOINT": "cli"}
        self.env.pop("ORCHESTRA_HOME")
        (self.home / "bin").mkdir()
        tests.program(self.home / "bin" / "claude", tests.CLAUDE)
        self.env["PATH"] = f"{self.home / 'bin'}{os.pathsep}{self.env['PATH']}"

    def orchestra(self, *args, code=0):
        result = subprocess.run([sys.executable, str(ROOT / "orchestra"), *args, "--host", "claude"], env=self.env, text=True,
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout if code == 0 else result.stderr

    def assign(self, **roles):
        for role, selection in roles.items():
            self.orchestra("roles", "set", role, selection["provider"], selection["model"])

    def call(self, event, raw=None, **more):
        """Run the hook for one event. Returns the text for the model and the whole answer."""
        data = {"session_id": "chat-1", "transcript_path": str(self.transcript), "hook_event_name": event, **more}
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "hooks/claude_hook.py")], env=self.env, text=True,
                                input=json.dumps(data) if raw is None else raw, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        answer = json.loads(result.stdout)
        output = answer.get("hookSpecificOutput", {})
        if output:
            self.assertEqual((set(output), output["hookEventName"]), ({"hookEventName", "additionalContext"}, event))
        return output.get("additionalContext", ""), answer

    def open(self, model="claude-opus-5-6", source="startup"):
        return self.call("SessionStart", source=source, **({"model": model} if model else {}))[0]

    def say(self, prompt="Merhaba"):
        return self.call("UserPromptSubmit", prompt=prompt)[0]

    def switch(self, model, source="command"):
        return self.call("PostModelSwitch", from_model="claude-opus-5-6", to_model=model, source=source)[1]

    def waiting(self):
        path = self.chat / "messages.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def state(self):
        return json.loads(self.orchestra("roles", "show", "--json"))


class Chief(HookCase):
    def test_chat_on_the_chiefs_model_leads_and_is_told_once(self):
        self.assign(chief=OPUS, testing=GEMINI)
        self.assertEqual(self.open(), "")
        text = self.say()
        self.assertIn("bu sohbetin Chief'i sensin", text)
        self.assertIn("- testing: antigravity gemini-a", text)
        self.assertIn(f"{COMMAND} agent ROL 'mesaj' --host claude", text)
        self.assertEqual((self.say("Devam"), self.say("<task-notification>"), self.waiting()), ("", "", []))

    def test_rules_for_listeners_are_told_only_when_one_has_a_model(self):
        rules = agy_hook.media_rules()
        self.assign(testing=GEMINI)
        self.open()
        self.assertNotIn(rules, self.say())
        self.assign(video_engineer=GEMINI)
        self.assertIn(rules, self.say())

    def test_codex_listener_is_read_without_starting_codex(self):
        catalogue = self.home / "models_cache.json"
        catalogue.write_text(json.dumps({"models": [{"slug": "hears", "visibility": "list", "input_modalities": ["audio"]}]}))
        self.env["CODEX_HOME"] = str(self.home)
        self.assign(sound_engineer={"provider": "codex", "model": "hears"})
        catalogue.unlink()  # A hook that asked now would start the stand-in of codex, which fails the run.
        self.open()
        self.assertIn("- sound_engineer: codex hears", self.say())

    def test_chat_without_a_chief_leads_with_its_own_model(self):
        self.assign(testing=GEMINI)
        self.open("claude-haiku-5-5")
        self.assertIn("Chief'i sensin", self.say())

    def test_every_message_goes_to_a_chief_elsewhere(self):
        for chief, model in ((GEMINI, "claude-opus-5-6"), (OPUS, "claude-haiku-5-5")):
            with self.subTest(chief=chief):
                shutil.rmtree(self.chat, ignore_errors=True)
                self.assign(chief=chief)
                self.open(model)
                self.assertIn("Sen yalnızca aracısın", self.say("Bir"))
                self.assertRegex(self.say("İki"), r"^Bu mesaj da kaydedildi\. .*orchestra chief --host claude$")
                self.assertEqual(self.waiting(), ["Bir", "İki"])

    def test_texts_that_the_user_did_not_write_are_not_passed_on(self):
        self.assign(chief=GEMINI)
        self.open()
        self.say("Bir")
        self.assertIn("kelimesi kelimesine", self.say("<task-notification>\n<task-id>x</task-id>"))
        for text in ("<cross-session-message from=x>hi", "/orchestra"):
            self.assertEqual(self.say(text), "")
        self.assertEqual(self.waiting(), ["Bir"])
        self.say("<b> etiketi ne demek?")
        self.assertEqual(len(self.waiting()), 2)

    def test_model_of_a_chat_that_was_open_before_is_taken_from_its_answers(self):
        self.assign(chief=OPUS)
        rows = [{"type": "assistant", "message": {"model": "claude-haiku-5-5"}},
                {"type": "assistant", "message": {"model": "claude-opus-5-6"}, "isSidechain": True},
                {"type": "assistant", "message": {"model": "<synthetic>"}}, {"type": "user", "message": "text"}]
        self.transcript.write_text("".join(json.dumps(row) + "\n" for row in rows) + '{"type": "assist')
        self.assertIn("yalnızca aracısın", self.say())

    def test_settings_name_the_model_of_a_new_chat(self):
        self.assign(chief=OPUS)
        for model, text in (("opus", "sensin"), ("claude-opus-5-5[1m]", "sensin"), ("sonnet", "aracısın"), (None, "sensin")):
            with self.subTest(model=model):
                shutil.rmtree(self.chat, ignore_errors=True)
                self.settings.write_text(json.dumps({"model": model} if model else {}))
                self.open(None)
                self.assertIn(text, self.say())

    def test_changed_roles_and_a_summary_bring_the_text_again(self):
        self.assign(chief=OPUS)
        self.open()
        self.assertNotIn("önceki Orchestra", self.say())
        self.assign(testing=GEMINI)
        self.assertRegex(self.say(), r"^Bu sohbetteki önceki Orchestra talimatlarının yerine.*\n.*Chief'i sensin")
        self.assertEqual(self.open(source="resume"), "")
        self.assertEqual(self.say(), "")
        # A long turn goes on after the summary, so the text cannot wait for the next message.
        self.assertIn("Chief'i sensin", self.open(source="compact"))
        self.assertEqual(self.say(), "")
        self.say("/orchestra")
        self.assertIn("Chief'i sensin", self.say())


class Pause(HookCase):
    def test_choosing_a_model_pauses_and_every_chat_is_told_once(self):
        self.assign(chief=OPUS)
        self.open()
        self.say()
        self.assertIn("/orchestra", self.switch("claude-sonnet-5-6")["systemMessage"])
        self.assertEqual({key: self.state()[key] for key in ("active", "paused_by")}, {"active": False, "paused_by": "model"})
        self.assertIn("artık açık değil", self.say())
        self.assertEqual(self.say(), "")
        self.orchestra("roles", "resume")
        self.assertIn("yalnızca aracısın", self.say())  # The chat stays on the model that the user has chosen.

    def choose_effort(self, effort):
        settings = json.loads(self.settings.read_text()) if self.settings.exists() else {}
        self.settings.write_text(json.dumps({**settings, "modelSettings": {"claude-opus-5-6": {"effortLevel": effort}}}))

    def test_choosing_another_effort_for_the_same_model_pauses(self):
        self.choose_effort("xhigh")
        self.assign(chief=OPUS)
        self.open()
        self.assertIn("Chief'i sensin", self.say())
        self.choose_effort("low")
        text, answer = self.call("UserPromptSubmit", prompt="Merhaba")
        self.assertIn("artık açık değil", text)
        self.assertIn("/orchestra", answer["systemMessage"])
        self.assertEqual({key: self.state()[key] for key in ("active", "paused_by")}, {"active": False, "paused_by": "model"})
        self.orchestra("roles", "resume")
        self.assertIn("Chief'i sensin", self.say())  # The chosen effort counts from now on.
        self.assertEqual(self.say(), "")

    def test_profile_of_an_earlier_version_learns_the_effort_first(self):
        self.choose_effort("high")
        self.assign(chief=OPUS)
        profile = json.loads(self.profile.read_text())
        del profile["efforts_when_activated"], profile["activated_at"]
        self.profile.write_text(json.dumps(profile))
        self.open()
        self.assertIn("Chief'i sensin", self.say())
        self.choose_effort("low")
        self.assertIn("artık açık değil", self.say())

    def type(self, text):
        with (self.settings.parent / "history.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"display": text, "timestamp": time.time_ns() // 1_000_000}) + "\n")

    def test_typing_model_or_effort_pauses_even_without_a_change(self):
        self.type("/model")  # Before the roles were assigned.
        time.sleep(0.01)
        self.assign(chief=OPUS)
        self.open()
        for text in ("/models", "./model yazdım", "/usage"):
            self.type(text)
        self.assertIn("Chief'i sensin", self.say())
        for command in ("/model", "/effort", "/effort high"):
            with self.subTest(command=command):
                time.sleep(0.01)
                self.type(command)
                self.type("Merhaba")
                self.assertIn("artık açık değil", self.say())
                self.assertFalse(self.state()["active"])
                time.sleep(0.01)
                self.orchestra("roles", "resume")
                self.assertIn("Chief'i sensin", self.say())

    def test_the_name_alone_opens_orchestra_again(self):
        self.assign(chief=OPUS)
        self.open()
        for word in ("orchestra", "Orchestra", "/orchestra"):
            with self.subTest(word=word):
                self.orchestra("roles", "pause")
                for other in ("orchestra nedir?", "/orchestra pause"):
                    self.say(other)
                    self.assertFalse(self.state()["active"])
                text, answer = self.call("UserPromptSubmit", prompt=word)
                self.assertEqual("roles show --host claude" in text, word != "/orchestra")
                self.assertIn("yeniden açıldı", answer["systemMessage"])
                self.assertTrue(self.state()["active"])
                self.assertNotIn("systemMessage", self.call("UserPromptSubmit", prompt=word)[1])  # It is open already.
                self.assertIn("Chief'i sensin", self.say())
        self.assertEqual(self.waiting(), [])

    def test_name_alone_without_roles_does_nothing(self):
        self.assign(chief=OPUS)
        self.orchestra("roles", "clear")
        self.assertEqual(self.call("UserPromptSubmit", prompt="orchestra"), ("", {}))
        self.assertFalse(self.state()["active"])

    def test_change_by_claude_code_itself_does_not_pause(self):
        self.assign(chief=OPUS)
        self.open()
        self.say()
        for source in ("auto", "resume"):
            self.assertEqual(self.switch("claude-haiku-5-5", source), {})
        self.assertTrue(self.state()["active"])
        self.assertIn("yalnızca aracısın", self.say())

    def test_other_ways_to_end_are_told_too(self):
        for action in ("pause", "clear"):
            with self.subTest(action=action):
                self.assign(chief=OPUS)
                self.open()
                self.say()
                self.orchestra("roles", action)
                self.assertIn("artık açık değil", self.say())
                self.assertEqual(self.say(), "")

    def test_chat_without_orchestra_leaves_no_trace(self):
        self.assign(chief=OPUS)
        self.orchestra("roles", "pause")
        self.assertEqual((self.open(), self.say(), self.switch("claude-haiku-5-5")), ("", "", {}))
        self.assertFalse(self.chat.exists())


class NeverInTheWay(HookCase):
    def test_programs_agents_and_subagents_are_left_alone(self):
        self.assign(chief=GEMINI)
        for env in ({"ORCHESTRA_TASK": "1"}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}):
            with self.subTest(env=env):
                self.env.update(env)
                self.assertEqual(self.say(), "")
                self.env.pop("ORCHESTRA_TASK", None)
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        self.assertEqual(self.call("UserPromptSubmit", prompt="x", agent_id="a")[1], {})
        self.assertEqual(self.waiting(), [])

    def test_missing_or_broken_input_and_profile(self):
        self.assertEqual(self.say(), "")
        self.assertFalse(self.profile.exists())
        self.assign(chief=OPUS)
        for raw in ("", "{", "[]", "null", "{}", '{"hook_event_name": "UserPromptSubmit"}'):
            self.assertEqual(self.call("", raw=raw)[1], {})
        self.assertEqual(self.call("UserPromptSubmit", prompt="x", session_id="../x")[1], {})
        for content in ("", "[]", '{"active": true}', '{"active": true, "roles": "x"}'):
            self.profile.write_text(content)
            self.assertEqual(self.say(), "")


class Registration(HookCase):
    def installed(self):
        return json.loads(self.settings.read_text())

    def test_install_keeps_the_settings_and_remove_restores_them(self):
        own = {"model": "opus", "hooks": {"Stop": [{"hooks": [OTHER]}], "UserPromptSubmit": [{"hooks": [OTHER]}]}}
        self.settings.write_text(json.dumps(own))
        for _ in range(2):  # Installing twice changes nothing.
            self.assertEqual(self.orchestra("hook", "install").strip(), str(self.settings))
            hooks = self.installed()["hooks"]
            self.assertEqual({event: len(groups) for event, groups in hooks.items()},
                             {"Stop": 1, "UserPromptSubmit": 2, "SessionStart": 1, "PostModelSwitch": 1})
            self.assertEqual(hooks["UserPromptSubmit"][0], {"hooks": [OTHER]})
        for _ in range(2):
            self.orchestra("hook", "remove")
            self.assertEqual(self.installed(), own)

    def test_settings_without_hooks_come_back_as_they_were(self):
        self.settings.write_text('{"theme": "auto"}')
        self.orchestra("hook", "install")
        self.orchestra("hook", "remove")
        self.assertEqual(self.installed(), {"theme": "auto"})

    def test_hook_of_an_older_checkout_is_replaced_and_its_neighbour_stays(self):
        old = {"type": "command", "command": "python3 -I -S '/old place/hooks/claude_hook.py' || true"}
        self.settings.write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"matcher": "", "hooks": [old, OTHER]}]}}))
        self.orchestra("hook", "install")
        self.assertNotIn("old place", self.settings.read_text())
        self.assertEqual(self.installed()["hooks"]["UserPromptSubmit"][0], {"matcher": "", "hooks": [OTHER]})

    def test_broken_settings_are_not_overwritten(self):
        for content in ("{ // comment", "[]", '{"hooks": []}', '{"hooks": {"Stop": {}}}'):
            for action in ("install", "remove"):
                with self.subTest(content=content, action=action):
                    self.settings.write_text(content)
                    self.orchestra("hook", action, code=2)
                    self.assertEqual(self.settings.read_text(), content)

    def test_registered_command_works_from_any_folder_and_never_blocks_a_message(self):
        copy = self.home / ("it's a copy & %PATH%" if tests.WINDOWS else "it's a \"copy\" $HOME")
        for name in ("core", "hooks", "native"):
            shutil.copytree(ROOT / name, copy / name)
        shutil.copy2(ROOT / "orchestra", copy / "orchestra")
        self.assign(chief=OPUS)
        subprocess.run([sys.executable, str(copy / "orchestra"), "hook", "install", "--host", "claude"], env=self.env, check=True,
                       capture_output=True, timeout=20)
        # A module with a standard name in the current folder must not be loaded.
        (self.settings.parent / "json.py").write_text("raise SystemExit('planted module was loaded')")
        hook = self.installed()["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        # With `args` Claude Code starts the program itself, else a shell does.
        command = [hook["command"], *hook["args"]] if "args" in hook else ["sh", "-c", hook["command"]]
        event = {"session_id": "chat-1", "transcript_path": "", "hook_event_name": "UserPromptSubmit", "prompt": "Merhaba"}

        def start():
            return subprocess.run(command, cwd=self.settings.parent, env=self.env, text=True,
                                  input=json.dumps(event), capture_output=True, timeout=20)

        result = start()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("Chief'i sensin", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("hook install", self.warning())
        # Code 2 would hold the message back, and Python ends with it when its file is gone.
        shutil.rmtree(copy)
        result = start()
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertIn("hook install --host claude", self.warning())

    def warning(self):
        return subprocess.run([sys.executable, str(ROOT / "orchestra"), "roles", "--host", "claude", "show"], env=self.env,
                              text=True, capture_output=True, timeout=20).stderr


if __name__ == "__main__":
    unittest.main()
