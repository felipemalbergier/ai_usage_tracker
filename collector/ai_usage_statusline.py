#!/usr/bin/env python3
"""Claude Code status line that saves your plan usage for AI Usage Tiles.

Claude Code runs this after each assistant message and passes session JSON on stdin,
including rate_limits.five_hour / seven_day (used_percentage 0-100, resets_at epoch s).
It saves only those numbers to ~/.claude/ai-usage-tiles-limits.json, which the collector
reads. It prints a short status line, or the output of your previous status line command
if one was configured ("chain" in the saved file, set by the installer).

Setup (the installer does this): in ~/.claude/settings.json
  "statusLine": {"type": "command", "command": "python ~/.claude/ai_usage_statusline.py"}

It must never break Claude Code: every failure is swallowed and it always exits 0.
"""
import json
import os
import subprocess
import sys
import time

CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".claude"))
LIMITS_PATH = os.path.join(CLAUDE_DIR, "ai-usage-tiles-limits.json")
WINDOWS = ("five_hour", "seven_day")
MAX_LOG = 20  # recent writers kept for --doctor: which kinds of session update the file


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def record(session, now=None, path=LIMITS_PATH):
    """Merge this session's windows into the saved file. Returns the saved data."""
    now = round(now or time.time())
    data = load(path)
    limits = session.get("rate_limits") if isinstance(session.get("rate_limits"), dict) else {}
    windows = data.get("windows") if isinstance(data.get("windows"), dict) else {}
    changed = False
    for key in WINDOWS:
        w = limits.get(key)
        if isinstance(w, dict) and isinstance(w.get("used_percentage"), (int, float)):
            windows[key] = {"used_percentage": float(w["used_percentage"]),
                            "resets_at": w.get("resets_at"), "saved_at": now}
            changed = True
    if not changed and data:
        return data  # nothing new (e.g. before the first API response): leave the file alone
    log = data.get("writers") if isinstance(data.get("writers"), list) else []
    log.append({"at": now, "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
                "version": session.get("version"), "had_limits": changed})
    data.update({"windows": windows, "writers": log[-MAX_LOG:]})
    save(path, data)
    return data


def own_line(session):
    limits = session.get("rate_limits") or {}
    parts = []
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        w = limits.get(key)
        if isinstance(w, dict) and w.get("used_percentage") is not None:
            parts.append(f"{label} {w['used_percentage']:.0f}%")
    model = (session.get("model") or {}).get("display_name") or ""
    return " | ".join(p for p in [model, " ".join(parts)] if p)


def install(settings_path=None, target=None):
    """Copy this script into ~/.claude and point Claude Code's statusLine at it.

    A status line you already had keeps working: its command is saved as "chain" and
    its output is shown instead of ours. Running this again changes nothing.
    """
    import shutil
    settings_path = settings_path or os.path.join(CLAUDE_DIR, "settings.json")
    target = target or os.path.join(CLAUDE_DIR, "ai_usage_statusline.py")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.abspath(__file__) != os.path.abspath(target):
        shutil.copyfile(__file__, target)
    py = sys.executable
    if os.path.basename(py).lower() == "pythonw.exe":  # the status line needs stdout
        py = os.path.join(os.path.dirname(py), "python.exe")
    # Forward slashes and quotes: Claude Code runs this through Git Bash on Windows
    command = f'"{py.replace(os.sep, "/")}" "{target.replace(os.sep, "/")}"'
    try:
        with open(settings_path, encoding="utf-8") as f:
            settings = json.load(f)
    except FileNotFoundError:
        settings = {}
    old = settings.get("statusLine") or {}
    old_cmd = old.get("command") if isinstance(old, dict) else None
    ours = bool(old_cmd) and ("ai_usage_statusline" in old_cmd or os.path.basename(target) in old_cmd)
    if old_cmd and not ours:
        data = load(LIMITS_PATH)
        data["chain"] = old_cmd
        save(LIMITS_PATH, data)
        shutil.copyfile(settings_path, settings_path + ".before-ai-usage-tiles")
    new = dict(old) if isinstance(old, dict) else {}
    new.update({"type": "command", "command": command})
    if settings.get("statusLine") != new:
        settings["statusLine"] = new
        tmp = settings_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        os.replace(tmp, settings_path)
    print(f"Claude Code status line set to: {command}")
    if old_cmd and not ours:
        print(f"Your previous status line still shows: {old_cmd}")


def main():
    if "--install" in sys.argv:
        install()
        return
    raw = sys.stdin.buffer.read().decode("utf-8", "replace")
    try:
        session = json.loads(raw)
    except ValueError:
        session = {}
    data = {}
    try:
        data = record(session if isinstance(session, dict) else {})
    except Exception:
        pass
    chain = data.get("chain")
    if chain:  # keep the status line you had before installing this
        try:
            out = subprocess.run(chain, shell=True, input=raw.encode(), capture_output=True, timeout=10)
            sys.stdout.buffer.write(out.stdout)
            return
        except Exception:
            pass
    try:
        print(own_line(session if isinstance(session, dict) else {}))
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    finally:
        sys.exit(0)
