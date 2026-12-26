"""Check the installation and the connections of Orchestra. Nothing here calls a model or changes a file."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil

from core import panel, usage
from core.providers import (_antigravity_model_entries, _executable, _invoke, _resolve_antigravity_model, list_models,
                            model_options)
from hooks import agy_hook, claude_hook


ROOT = Path(__file__).resolve().parents[1]
PANEL = panel.BINARY
OK, WARNING, PROBLEM = "✓", "!", "✗"
LOW_QUOTA = 10
RESUME = {"codex": "Codex'te /orchestra yaz ve Kaydet'i seç.", "antigravity": "orchestra roles resume --host antigravity",
          "claude": "orchestra roles resume --host claude"}


def check_tool(provider, used):
    """Is the command there and does it start?"""
    try:
        path = _executable(provider)
    except RuntimeError as error:
        return [(PROBLEM, str(error), "Rollerin bu aracı kullanıyor. Kur veya rollere başka model ata.")] if used else []
    result = _invoke([path, "--version"], timeout=20)
    if result.returncode:
        return [(PROBLEM, f"{provider} başlamıyor: {(result.stderr or result.stdout).strip()[-200:]}", path)]
    return [(OK, f"{provider}: {result.stdout.strip().splitlines()[-1]}", "")]


def _version(program):
    """The version that a Codex program reports, as text and as numbers. None if it does not start."""
    try:
        found = re.search(r"(\d+)\.(\d+)\.(\d+)", _invoke([str(program), "--version"], timeout=20).stdout)
    except RuntimeError:
        return None
    return found and (found[0], tuple(map(int, found.groups())))


def check_panel():
    """The Codex build with the panel, and the program that it needs next to itself."""
    log = PANEL.with_name("update.log")
    installed = _version(PANEL)
    if not installed:
        return [(PROBLEM, "Panelli Codex kurulu değil veya başlamıyor.", "orchestra build")]
    rows = [(OK, f"Panelli Codex {installed[0]}", "")]
    for name in panel.HELPERS:
        if not os.access(PANEL.with_name(name + PANEL.suffix), os.X_OK):
            rows.append((PROBLEM, f"{name} eksik. Codex bazı modellerde komut çalıştıramaz.", "orchestra build"))
    official = shutil.which("codex")
    newer = official and _version(official)
    if newer and newer[1] > installed[1]:
        rows.append((WARNING, f"Resmî Codex daha yeni: {newer[0]}", "orchestra update"))
    if log.is_file() and log.stat().st_mtime > PANEL.stat().st_mtime:
        last = (log.read_text(encoding="utf-8", errors="replace").strip().splitlines() or [""])[-1]
        if last.startswith("Hata"):
            rows.append((WARNING, "Son arka plan güncellemesi başarısız oldu.", str(log)))
    return rows


def check_profile(tool, state):
    if isinstance(state, Exception):
        return [(PROBLEM, f"{tool} rol kaydı okunamadı: {state}", "")]
    if tool == "claude" and not state["roles"]:
        return []  # Orchestra is an extra in Claude Code and stays off until the user wants it.
    if not state["roles"]:
        return [(WARNING, f"{tool} rolleri atanmamış.", "/orchestra")]
    if not state["active"]:
        return [(WARNING, f"{tool} rolleri duraklatılmış ({len(state['roles'])} rol kayıtlı).", RESUME[tool])]
    rows = [(OK, f"{tool} rolleri etkin ({len(state['roles'])} rol)", "")]
    hook = {"antigravity": agy_hook, "claude": claude_hook}.get(tool)
    if hook and not hook.is_installed():
        rows.append((PROBLEM, f"{tool} kancası kurulu değil. Sohbet Chief'e bağlanmaz.", f"orchestra hook install --host {tool}"))
    if tool == "claude" and (claude_hook.config_folder() / "skills/orchestra").resolve() != ROOT / ".agents/skills/orchestra":
        rows.append((WARNING, "claude /orchestra skill'i bağlı değil.",
                     f"Beklenen bağlantı: {claude_hook.config_folder() / 'skills/orchestra'} -> {ROOT / '.agents/skills/orchestra'}"))
    return rows


def check_fallbacks(spares):
    """Only reached when the file of the fallbacks or of the partners cannot be read."""
    return [(PROBLEM, str(spares), "")]


def check_models(provider, choices):
    """Does the provider still offer every model that a role uses?"""
    entries = _antigravity_model_entries(list_models(provider)) if provider == "antigravity" else None
    efforts = {} if entries else {option["model"]: option["efforts"] for option in model_options(provider)}
    rows = []
    for tool, role, model, effort in choices:
        problem = ""
        if entries:
            try:
                _resolve_antigravity_model(model, effort, entries)
            except RuntimeError as error:
                problem = str(error)
        elif provider == "claude" and model.startswith("claude-"):
            pass  # A full id. The catalogue only has the aliases.
        elif model not in efforts:
            problem = f"{model} artık {provider} kataloğunda yok."
        elif effort and efforts[model] and effort not in efforts[model]:
            problem = f"{model} {effort} eforunu desteklemiyor."
        if problem:
            hint = "/orchestra ile başka model seç."
            for suffix, flag, name in ((" yedeği", "--fallback", "yedek"), (" eşi", "--partner", "eş")):
                if role.endswith(suffix):
                    hint = f"orchestra roles set ROL SAĞLAYICI MODEL {flag} ile başka {name} seç."
            rows.append((PROBLEM, f"{tool} {role}: {problem}", hint))
    return rows or [(OK, f"{provider}: rollerin modelleri katalogda", "")]


def check_skills():
    rows = []
    for skill in sorted(path.parent for path in (ROOT / ".agents/skills").glob("*/SKILL.md")):
        link = Path.home() / ".agents/skills" / skill.name
        if link.resolve() != skill:
            state = "başka bir klasöre bağlı" if link.exists() else "bağlı değil"
            rows.append((WARNING, f"{skill.name} skill'i {state}.", f"Beklenen bağlantı: {link} -> {skill}"))
    return rows or [(OK, "Skill bağlantıları tamam", "")]


def check_storage():
    folder = agy_hook.orchestra_home()
    while not folder.exists():
        folder = folder.parent
    return [] if os.access(folder, os.W_OK | os.X_OK) else [(PROBLEM, f"{folder} yazılamıyor. Oturumlar saklanamaz.", "")]


def check_quota(provider):
    return [(WARNING if row["left"] < LOW_QUOTA else OK, usage.quota_line(row), "") for row in usage.QUOTAS[provider]()]


def report(profiles, spares, partners=None):
    """Run every check and return the text and whether Orchestra can work.

    `profiles` holds for each tool its saved roles, or the error that came up while reading them.
    `spares` holds the fallback models by tool and role, or such an error; `partners` the partner models.
    """
    choices = [(tool, role, selection["provider"], selection["model"], selection.get("effort"))
               for tool, state in profiles.items() if not isinstance(state, Exception)
               for role, selection in state["roles"].items()]
    broken = []
    for title, suffix, found in (("Yedekler", "yedeği", spares), ("Eşler", "eşi", partners or {})):
        if isinstance(found, Exception):
            broken.append((title, check_fallbacks, found))
            continue
        choices += [(tool, f"{role} {suffix}", selection["provider"], selection["model"], selection.get("effort"))
                    for tool, roles in found.items() for role, selection in roles.items()]
    used = {provider for _, _, provider, _, _ in choices}
    checks = [*(("Araç", check_tool, provider, provider in used) for provider in ("codex", "antigravity", "opencode", "claude")),
              ("Panel", check_panel),
              *(("Roller", check_profile, tool, state) for tool, state in profiles.items()),
              *(("Modeller", check_models, provider, [(tool, role, model, effort) for tool, role, its, model, effort in choices
                                                      if its == provider]) for provider in sorted(used)),
              *broken,
              ("Skill'ler", check_skills), ("Kayıt", check_storage),
              *(("Kota", check_quota, provider) for provider in sorted(used & set(usage.QUOTAS)))]

    def run(check):
        title, function, *arguments = check
        try:
            return function(*arguments)
        except Exception as error:  # One broken check must not hide the others.
            return [(WARNING, f"{title} denetlenemedi ({' '.join(map(str, arguments[:1]))}): {error}".replace(" ()", ""), "")]

    with ThreadPoolExecutor(len(checks)) as pool:
        rows = [row for found in pool.map(run, checks) for row in found]
    count = {state: sum(row[0] == state for row in rows) for state in (PROBLEM, WARNING)}
    lines = [f"{state} {text}" + (f"\n    → {hint}" if hint else "") for state, text, hint in rows]
    lines += ["", f"{count[PROBLEM]} sorun, {count[WARNING]} uyarı" if any(count.values()) else "Her şey yolunda"]
    return "\n".join(lines), not count[PROBLEM]
