import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import agents, fallback, providers, usage
from hooks import agy_hook


ASTRA = {"provider": "codex", "model": "gpt-6.3-astra", "effort": "high"}
GEMINI = {"provider": "antigravity", "model": "gemini-a"}

# `codex app-server` with one thread. The file `mode` beside the log says how the turn goes.
SERVER = '''import json, os, sys, time
from pathlib import Path
log = Path({log!r})
mode = log.with_name("mode").read_text() if log.with_name("mode").exists() else ""
heard = [{{"args": sys.argv[1:], "task": os.environ.get("ORCHESTRA_TASK")}}]
def say(**message):
    print(json.dumps(message), flush=True)
def tell(method, thread="t-1", **params):
    say(method=method, params={{"threadId": thread, **params}})
def turns():
    return len(log.read_text().splitlines()) if log.exists() else 0
for line in sys.stdin:
    request = json.loads(line)
    heard.append(request)
    method = request.get("method")
    if method == "initialize":
        say(id=1, result={{}})
    elif method in ("thread/start", "thread/resume"):
        say(id=2, result={{"thread": {{"id": "t-1"}}}})
    elif method == "turn/start":
        say(id=3, result={{}})
        print("a log line", file=sys.stderr, flush=True)
        if mode == "asks":
            say(id=77, method="item/tool/requestUserInput", params={{"threadId": "t-1"}})
            heard.append(json.loads(sys.stdin.readline()))
        if mode == "hangs":
            time.sleep(60)
        tell("item/completed", "sub", item={{"type": "agentMessage", "text": "a subagent"}})
        tell("turn/completed", "sub", turn={{"status": "completed"}})
        tell("error", error={{"message": "again"}}, willRetry=True)
        if mode == "spent":
            tell("turn/completed", turn={{"status": "failed", "error": {{"message": "You've hit your usage limit."}}}})
        else:
            tell("item/completed", item={{"type": "agentMessage", "text": "At 0:02 a click."}})
            total = 100 * (turns() + 1)
            tell("thread/tokenUsage/updated", tokenUsage={{"total": {{
                "inputTokens": total, "cachedInputTokens": total // 2, "outputTokens": total // 10}}}})
            tell("turn/completed", turn={{"status": "completed"}})
with log.open("a") as handle:
    handle.write(json.dumps(heard) + "\\n")
'''


class ListenerCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.log = self.folder / "log"
        fake = tests.program(self.folder / "codex", SERVER.format(log=str(self.log)))
        self.chat = self.folder / "chat"
        self.chat.mkdir()
        self.workspace = self.folder / "project"
        (self.workspace / "my takes").mkdir(parents=True)
        for name in ("out.wav", "take.mp3", "my takes/new take.wav", "take.wav", "old.flac"):
            (self.workspace / name).write_bytes(b"x")
        self.run_task = agents.run_task
        for target in (patch.object(providers, "_executable", lambda name: str(fake)),
                       patch.object(agents, "_note", lambda text: None),
                       patch.dict(os.environ, ORCHESTRA_HOME=str(self.folder / "home"))):
            target.start()
            self.addCleanup(target.stop)

    def mode(self, mode):
        (self.folder / "mode").write_text(mode)

    def servers(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def requests(self, number=-1):
        return {request.get("method"): request.get("params") for request in self.servers()[number][1:]}

    def attached(self, number=-1):
        return [Path(part["path"]).relative_to(self.workspace).as_posix()
                for part in self.requests(number)["turn/start"]["input"][1:]]

    def send(self, message="Listen to out.wav", **options):
        return agents.send(self.chat, "sound_engineer", ASTRA, self.workspace, message, **options)

    def saved(self):
        return json.loads((self.chat / "sound_engineer.json").read_text(encoding="utf-8"))


class Listening(ListenerCase):
    def test_first_message_sends_the_sound_and_a_follow_up_resumes_the_thread(self):
        with patch.object(usage, "record") as record:
            self.assertEqual(self.send(), "At 0:02 a click.")
            self.assertEqual(self.send("Once more, without the file"), "At 0:02 a click.")
        first, second = self.requests(0), self.requests(1)
        self.assertEqual(self.servers()[0][0], {"task": "1", "args": [
            "app-server", "-c", "analytics.enabled=false", "--disable", "multi_agent", "--disable", "multi_agent_v2"]})
        self.assertEqual(first["thread/start"], {"model": ASTRA["model"], "cwd": str(self.workspace),
                                                 "sandbox": "read-only", "approvalPolicy": "never"})
        turn = first["turn/start"]
        self.assertEqual((turn["threadId"], turn["effort"], self.attached(0)), ("t-1", "high", ["out.wav"]))
        self.assertIn("Ses dosyası mesaja ek olarak gelir", turn["input"][0]["text"])
        self.assertNotIn("read_file", turn["input"][0]["text"])
        self.assertTrue(turn["input"][0]["text"].endswith("\n\nListen to out.wav"))
        self.assertEqual(second["thread/resume"]["threadId"], "t-1")
        self.assertEqual(second["turn/start"]["input"], [{"type": "text", "text": "Once more, without the file"}])
        self.assertEqual([call.args[4] for call in record.call_args_list], [{"input": 50, "cached": 50, "output": 10}] * 2)
        self.assertEqual((self.saved()["session"], self.saved()["counted"]["input"]), ("t-1", 100))

    def test_files_are_found_however_the_message_names_them(self):
        self.send(f"`my takes/new take.wav`, then {self.workspace / 'take.mp3'} and “out.wav”. Not old.flac, *.wav "
                  "or .mp3; out.wav again.")
        self.assertEqual(self.attached(), ["my takes/new take.wav", "take.mp3", "out.wav"])
        self.send("Compare take.wav and my takes/new take.wav")
        self.assertEqual(self.attached(), ["take.wav", "my takes/new take.wav"])
        with patch.dict(os.environ, tests.home(self.workspace)):
            self.send("~/take.mp3")
        self.assertEqual(self.attached(), ["take.mp3"])

    def test_message_without_usable_sound_is_refused_before_codex_starts(self):
        for message, reason in (("Listen", "wav, mp3, m4a, webm veya ogg dosyasının yolunu"),
                                ("Listen to gone.ogg and out.wav", "bulunamadı: gone.ogg"),
                                ('Listen to "no such take.m4a"', "bulunamadı: no such take.m4a"),
                                ("Listen to old.flac", "biçimini açamıyor: .*old.flac")):
            with self.subTest(message=message), self.assertRaisesRegex(RuntimeError, reason):
                self.send(message)
        self.assertEqual(self.servers(), [])

    def test_file_that_would_end_the_thread_is_not_sent(self):
        (self.workspace / "long.wav").write_bytes(b"x" * 20)
        with patch.object(providers, "SOUND_BYTES", 10):
            with self.assertRaisesRegex(RuntimeError, "MB'lık ses alıyor: .*long.wav"):
                self.send("Listen to long.wav and out.wav")
            self.assertEqual(self.servers(), [])
            missed = {**ASTRA, "role": "sound_engineer", "asked": "out.wav"}
            providers.run_task(missed, self.workspace, "long.wav, then out.wav", providers.Session())
        self.assertEqual(self.attached(), ["out.wav"])

    def test_request_of_the_server_is_answered(self):
        self.mode("asks")
        self.send()
        self.assertEqual(self.servers()[0][-1]["id"], 77)
        self.assertIn("error", self.servers()[0][-1])

    def test_timeout_and_cancel_keep_the_thread(self):
        self.mode("hangs")
        with patch.object(providers, "SESSION_TIMEOUT", 2), self.assertRaisesRegex(RuntimeError, "2 saniye içinde"):
            self.send()
        self.assertEqual((self.saved()["session"], providers._running), ("t-1", set()))
        session, errors = providers.Session(), []

        def listen():
            try:
                providers.run_task({**ASTRA, "role": "sound_engineer"}, self.workspace, "out.wav", session)
            except RuntimeError as error:
                errors.append(error)

        with patch.object(providers, "_cancelled", False):
            thread = threading.Thread(target=listen)
            thread.start()
            deadline = time.monotonic() + 10
            while not providers._running and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(1)
            providers.cancel()
            thread.join(10)
        self.assertEqual((thread.is_alive(), len(errors), session.id), (False, 1, "t-1"))

    def test_spent_quota_leads_to_the_fallback(self):
        self.mode("spent")
        with patch.object(usage, "QUOTAS", {"codex": lambda: [{"name": "haftalık", "left": 0, "resets": None}]}), \
                patch.object(agents, "run_task", lambda task, *args: "Gemini heard it" if task["provider"] == "antigravity"
                             else self.run_task(task, *args)):
            fallback.save(self.folder.name, {"sound_engineer": GEMINI})
            answer = agents.assign(self.chat, "sound_engineer", ASTRA, self.workspace, "Listen to out.wav")
        self.assertIn("Gemini heard it", answer)
        self.assertIn("Bu işi yedek yaptı", answer)
        self.assertEqual(self.saved()["session"], "t-1")

    def test_partner_hears_beside_gemini_and_gets_the_file_that_it_missed(self):
        fallback.save(self.folder.name, {"sound_engineer": ASTRA}, fallback.PARTNERS)
        (self.folder / "mode").write_text("spent")
        both = lambda task, *args: "Gemini heard it" if task["provider"] == "antigravity" else self.run_task(task, *args)

        def assign(message):
            return agents.assign(self.chat, "sound_engineer", GEMINI, self.workspace, message)

        with patch.object(agents, "run_task", both), patch.object(fallback, "exhausted", lambda *args: None):
            self.assertIn("eşi codex gpt-6.3-astra, efor high yanıt vermedi", assign("Listen to out.wav"))
            self.mode("")
            answer = assign("And now? gone.wav is not there")  # Only this message counts for what is missing.
            self.assertIn("bulunamadı: gone.wav", answer)
            answer = assign("Again")
        self.assertIn("Gemini heard it", answer)
        self.assertIn("At 0:02 a click.", answer)
        self.assertEqual(self.attached(), ["out.wav"])


if __name__ == "__main__":
    unittest.main()
