"""The documents, the skills and the programs have to fit together after every change."""
import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from core import panel


ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))
DOCUMENTS = [ROOT / "README.md", ROOT / "AGENTS.md", *SKILLS, *sorted((ROOT / "benchmark" / "results").glob("*.md"))]
PROGRAMS = ("orchestra", "benchmark/orchestra-benchmark", "benchmark/orchestra-hard", "benchmark/orchestra-matrix", "benchmark/orchestra-v3")


class PackageLayout(unittest.TestCase):
    def test_links_and_paths_in_the_documents_exist(self):
        missing = []
        for document in DOCUMENTS:
            text = document.read_text(encoding="utf-8")
            targets = [document.parent / link for link in re.findall(r"\]\((?!https?:|#)([^)#\s]+)", text)]
            targets += [ROOT / path for path in re.findall(r"`((?:\.agents|core|hooks|native|benchmark|tests)/[\w./-]+)`", text)]
            missing += [f"{document.relative_to(ROOT)}: {target}" for target in targets if not target.exists()]
        self.assertEqual(missing, [])

    def test_programs_start_from_any_folder_and_through_a_link(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            # A module with a standard name in the current folder must not be loaded.
            (folder / "json.py").write_text("raise SystemExit('planted module was loaded')")
            for name in PROGRAMS:
                link = folder / Path(name).name
                link.symlink_to(ROOT / name)
                # Windows starts Python for them, or the .cmd file. Python does not follow a link there.
                commands = [[sys.executable, ROOT / name]] if tests.WINDOWS else [[ROOT / name], [link]]
                if tests.WINDOWS and name == "orchestra":
                    commands.append([ROOT / "orchestra.cmd", "usage"])
                for command in commands:
                    with self.subTest(command=command):
                        result = subprocess.run([*command, "--help"], cwd=folder, capture_output=True, text=True, timeout=30)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertTrue(result.stdout.strip())

    def test_documented_commands_exist(self):
        commands = {tuple(match.split()) for document in DOCUMENTS
                    for match in re.findall(r"(?:`|\./)orchestra ((?:roles|hook) [a-z]+|[a-z]+)\b", document.read_text())}
        self.assertGreater(len(commands), 6)
        for command in sorted(commands - {("codex",)}):  # Its --help is that of Codex.
            with self.subTest(command=command):
                parts = command[:1] if command[0] == "hook" else command
                result = subprocess.run([sys.executable, ROOT / "orchestra", *parts, "--help"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(command[-1], result.stdout)

    def test_skills_are_complete(self):
        self.assertEqual([path.parent.name for path in SKILLS],
                         ["antigravity-delegation", "claude-delegation", "codex-delegation", "opencode-delegation", "orchestra"])
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                header = path.read_text(encoding="utf-8").split("---")[1]
                self.assertIn(f"name: {path.parent.name}\n", header)
                self.assertRegex(header, r"\ndescription: Use when .+\n")

    def test_every_panel_source_reaches_the_build(self):
        sources = {path.name for path in panel.NEW_FILES.values()}
        self.assertEqual(sources, {path.name for path in (ROOT / "native").iterdir() if path.suffix in (".rs", ".md")})

    def test_role_names_are_the_same_in_every_part(self):
        profile = subprocess.run([sys.executable, ROOT / "orchestra", "roles", "show"], capture_output=True, text=True).stdout
        roles = re.findall(r"^\| \d+ \| `(\w+)`", profile, re.M)
        self.assertEqual(roles[0], "chief")
        self.assertEqual(len(roles), 10)
        skill = (ROOT / ".agents/skills/orchestra/SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\| `(\w+)`", skill, re.M), roles)
        panel = (ROOT / "native/orchestra_panel.rs").read_text(encoding="utf-8")
        variants = re.search(r"enum Role \{(.+?)\n\}", panel, re.S)[1]
        renamed = dict(re.findall(r'rename = "(\w+)"\)\]\s+(\w+)', variants))
        names = {name: key for key, name in renamed.items()}
        self.assertEqual([names.get(name, name.lower()) for name in re.findall(r"^    (\w+),", variants, re.M)], roles)

    def test_old_profile_and_new_profile_print_the_same(self):
        lead = {"provider": "codex", "model": "m"}
        with tempfile.TemporaryDirectory() as directory:
            answers = []
            for key in ("chef", "chief"):
                path = Path(directory) / f"{key}.json"
                path.write_text(json.dumps({"active": True, "paused_by": None, "roles": {key: lead}}))
                answers.append(subprocess.run([sys.executable, ROOT / "orchestra", "roles", "--file", path, "show"],
                                              capture_output=True, text=True, env=dict(os.environ)).stdout)
        self.assertEqual(*answers)
        self.assertIn("`chief`", answers[0])


if __name__ == "__main__":
    unittest.main()
