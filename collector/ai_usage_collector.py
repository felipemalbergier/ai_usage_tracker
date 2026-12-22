#!/usr/bin/env python3
"""Collect Claude Code, Codex and Grok plan usage and OpenRouter spending, and upload it to a secret GitHub Gist.

The Android tiles read that Gist. Only usage numbers are uploaded, never keys, cookies or prompts.

  ai-usage-tiles --setup   # find a GitHub login, create the secret Gist, show the phone pairing code
  ai-usage-tiles --pair    # show the phone pairing code again
  ai-usage-tiles --print   # show what would be uploaded, upload nothing
  ai-usage-tiles --doctor  # check every requirement, with a fix for each problem
  ai-usage-tiles --openrouter         # add or change your OpenRouter key and monthly budget (hidden typing)
  ai-usage-tiles --remove-openrouter  # forget the OpenRouter key and budget
  ai-usage-tiles --install-claude-mod <folder>  # add the Claude Code mod that saves real Claude usage
  ai-usage-tiles           # collect + upload (run every 5 min by the installer's timer)

GitHub login, first match wins: config "github_token", env AI_USAGE_GITHUB_TOKEN,
`gh auth token` (GitHub CLI), or a token typed at --setup.

Output format (schema version 2) - see HANDOFF.md, "Data contract":
  {"version": 2, "updated": <epoch s>,
   "services": [{"id": "claude", "name": "Claude", "source": "api",
                 "windows": [{"id": "5h", "seconds": 18000, "used_percent": 42.0,
                              "resets_at": <epoch s or null>, "estimate": false}]}],
   "errors": {"grok": "..."}}
A service may have one window (e.g. only 7d) or several; the tiles handle any mix.
OpenRouter windows also hold "spent_usd" and "limit_usd"; without a limit, "used_percent" is null.
"""
import datetime as dt
import getpass
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

SCHEMA_VERSION = 2
HOME = os.path.expanduser("~")
# Fixed locations, so every install, update and AI assistant finds the same copy (AGENTS.md, "Where it lives").
# Windows keeps everything in one folder, next to the script; macOS/Linux use ~/.config.
LEGACY_CONFIG_PATH = os.path.join(HOME, ".config", "ai-usage-tiles", "config.json")
if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
    CONFIG_PATH = os.path.join(os.environ["LOCALAPPDATA"], "ai-usage-tiles", "config.json")
else:
    CONFIG_PATH = LEGACY_CONFIG_PATH
LOCK_STALE_SECONDS = 600
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR", os.path.join(HOME, ".claude"))
CODEX_DIR = os.environ.get("CODEX_HOME", os.path.join(HOME, ".codex"))
GIST_FILE = "usage.json"
# Pairing page (docs/pair.html served by GitHub Pages). install.sh fills in the real repo.
PAIR_PAGE = os.environ.get("AI_USAGE_PAIR_PAGE", "https://felipemalbergier.github.io/ai_usage_tracker/pair.html")
HOUR = 3600
DAY = 24 * HOUR
# On Windows the scheduled task runs us with pythonw (no console). A console program we start
# (gh, schtasks) would still open its own console window, which flashes every 5 min. This flag stops that.
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if sys.platform == "win32" else {}


def run_hidden(cmd, timeout):
    """subprocess.run for helper tools: captured output, no stdin, never a visible window."""
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, **NO_WINDOW)


# ------------------------------------------------------------------ helpers

def private_app_copy(path):
    """True if path really lives in a Windows app's private storage.

    Programs started by a packaged app (e.g. an agent inside the Claude desktop app) get their
    %LOCALAPPDATA% writes redirected to ...\\Packages\\<app>\\LocalCache. Task Scheduler can't see those files.
    """
    real = os.path.realpath(path).replace("\\", "/").lower()
    return "/appdata/local/packages/" in real and "/localcache/" in real


def link_missing(url):
    """True only if the server says the page doesn't exist. Being offline is not "missing"."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "ai-usage-tiles"})
        with urllib.request.urlopen(req, timeout=10):
            return False
    except urllib.error.HTTPError as e:
        return e.code in (404, 410)
    except (OSError, ValueError):
        return False


def apk_url():
    """The APK link docs/pair.html offers: https://<owner>.github.io/<repo>/pair.html -> GitHub release."""
    parts = PAIR_PAGE.split("/")
    if len(parts) < 5 or not parts[2].endswith(".github.io"):
        return None
    owner, repo = parts[2][:-len(".github.io")], parts[3]
    return f"https://github.com/{owner}/{repo}/releases/latest/download/ai-usage-tiles.apk"


def parse_ts(value):
    """ISO-8601 string or epoch number (s or ms) -> epoch seconds, else None."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e12 else 1)
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def window_id(seconds):
    """18000 -> '5h', 604800 -> '7d', 7200 -> '2h'."""
    s = int(seconds)
    if s % DAY == 0:
        return f"{s // DAY}d"
    if s % HOUR == 0:
        return f"{s // HOUR}h"
    return f"{max(1, s // 60)}m"


def make_window(seconds, used_percent, resets_at, estimate=False, now=None):
    """The one place every window is built, so all services look the same downstream."""
    now = now or time.time()
    used = max(0.0, min(100.0, float(used_percent)))
    if resets_at is not None and resets_at <= now:
        used, resets_at = 0.0, None  # window already rolled over: nothing used in the new one
    return {
        "id": window_id(seconds),
        "seconds": int(seconds),
        "used_percent": round(used, 1),
        "resets_at": round(resets_at) if resets_at else None,
        "estimate": bool(estimate),
    }


def make_service(sid, name, source, windows):
    return {"id": sid, "name": name, "source": source,
            "windows": sorted(windows, key=lambda w: w["seconds"])}


def http_json(url, method="GET", headers=None, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


# --------------------------------------------------------------- Claude Code

CLAUDE_WINDOWS = (("five_hour", 5 * HOUR), ("seven_day", 7 * DAY))


def windows_credential_blobs(pattern="*Claude*"):
    """Secrets of the user's own Windows Credential Manager entries whose name matches pattern.

    Newer Claude Code versions on Windows keep their login there instead of .credentials.json.
    """
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                    ("UserName", wintypes.LPWSTR)]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    count, creds = wintypes.DWORD(), ctypes.POINTER(ctypes.POINTER(CREDENTIAL))()
    if not advapi.CredEnumerateW(pattern, 0, ctypes.byref(count), ctypes.byref(creds)):
        return []
    blobs = []
    try:
        for i in range(count.value):
            c = creds[i].contents
            raw = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize) if c.CredentialBlobSize else b""
            for enc in ("utf-8", "utf-16-le"):
                try:
                    blobs.append(raw.decode(enc))
                    break
                except UnicodeDecodeError:
                    continue
    finally:
        advapi.CredFree(creds)
    return blobs


def claude_credentials():
    """Claude Code's saved login: a file, the Windows Credential Manager, or the macOS Keychain."""
    try:
        with open(os.path.join(CLAUDE_DIR, ".credentials.json")) as f:
            return json.load(f)["claudeAiOauth"]
    except (OSError, KeyError, ValueError):
        pass
    try:
        for blob in windows_credential_blobs():
            try:
                oauth = json.loads(blob).get("claudeAiOauth")
            except (ValueError, AttributeError):
                continue
            if isinstance(oauth, dict) and oauth.get("accessToken"):
                return oauth
    except (OSError, AttributeError, ValueError):
        pass
    if sys.platform == "darwin" and shutil.which("security"):
        try:
            out = subprocess.run(
                ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                capture_output=True, text=True, timeout=10)
            return json.loads(out.stdout)["claudeAiOauth"] if out.returncode == 0 else None
        except (subprocess.SubprocessError, KeyError, ValueError):
            return None
    return None


def claude_from_api():
    """Exact plan usage from the (undocumented) endpoint behind Claude Code's /usage.

    Returns None when it can't be used, so the caller falls back to the logs.
    """
    oauth = claude_credentials()
    if not oauth or not oauth.get("accessToken"):
        return None
    expires = parse_ts(oauth.get("expiresAt"))
    if expires and expires < time.time():
        return None  # Claude Code refreshes the token next time you use it
    try:
        data = http_json(
            "https://api.anthropic.com/api/oauth/usage",
            headers={
                "Authorization": f"Bearer {oauth['accessToken']}",
                "anthropic-beta": "oauth-2025-04-20",
                "User-Agent": "ai-usage-tiles/1.0",
            },
        )
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as e:
        print(f"claude: usage API unavailable ({e}); using local logs", file=sys.stderr)
        return None
    windows = []
    for key, seconds in CLAUDE_WINDOWS:  # either one may be missing or null
        w = data.get(key)
        if isinstance(w, dict) and w.get("utilization") is not None:
            windows.append(make_window(seconds, w["utilization"], parse_ts(w.get("resets_at"))))
    return make_service("claude", "Claude", "api", windows) if windows else None


def claude_from_logs(cfg):
    """Estimate the 5-hour window from local session logs (same idea as ccusage)."""
    if not os.path.isdir(CLAUDE_DIR):
        return None  # Claude Code isn't used on this computer: no tile data, not a fake 0%
    cutoff = time.time() - 8 * DAY
    seen, events = set(), []
    for path in glob.glob(os.path.join(CLAUDE_DIR, "projects", "**", "*.jsonl"), recursive=True):
        try:
            if os.path.getmtime(path) < cutoff:
                continue
            with open(path, errors="replace") as f:
                for line in f:
                    if '"usage"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    msg = d.get("message") or {}
                    usage = msg.get("usage")
                    ts = parse_ts(d.get("timestamp"))
                    if d.get("type") != "assistant" or not usage or not ts or ts < cutoff:
                        continue
                    key = (msg.get("id"), d.get("requestId"))
                    if key != (None, None):
                        if key in seen:
                            continue
                        seen.add(key)
                    tokens = sum(int(usage.get(k) or 0) for k in
                                 ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
                    events.append((ts, tokens))
        except OSError:
            continue
    events.sort()

    five = 5 * HOUR
    blocks = []  # [start, tokens]; a block starts at the hour of its first message
    for ts, tokens in events:
        if not blocks or ts >= blocks[-1][0] + five:
            blocks.append([ts - ts % HOUR, 0])
        blocks[-1][1] += tokens

    now = time.time()
    current = blocks[-1] if blocks and now < blocks[-1][0] + five else None
    used = current[1] if current else 0
    limit = cfg.get("claude_5h_token_limit") or max(
        (b[1] for b in (blocks[:-1] if current else blocks)), default=0)
    percent = 100.0 * used / limit if limit else 0.0
    window = make_window(five, percent, current[0] + five if current else None, estimate=True)
    return make_service("claude", "Claude", "logs", [window])


SAVED_LIMITS_FILE = "ai-usage-tiles-limits.json"  # in CLAUDE_DIR, written by the Claude Code mod
SAVED_FRESH = 30 * 60  # older numbers are shown as an estimate: usage elsewhere may have added more
MOD_FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/register.ts")
MOD_DIR_NAME = "ai-usage-tiles-mod"


def read_saved_limits():
    """The mod writes the file in place, so a read can catch it half written: try again once."""
    path = os.path.join(CLAUDE_DIR, SAVED_LIMITS_FILE)
    for attempt in range(2):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f).get("windows") or {}
        except FileNotFoundError:
            return None
        except (OSError, ValueError, AttributeError):
            if attempt == 0:
                time.sleep(0.5)
    return None


def claude_from_mod(now=None):
    """Real 5h/7d numbers that the AI Usage Tiles mod saved from inside Claude Code.

    The mod (mod/ai-usage-tiles) saves them after each turn in any Claude Code session on
    this computer: the terminal, the desktop app, `claude -p` and Remote Control. Between
    sessions the numbers can lag usage elsewhere (claude.ai, the phone), so a window saved
    over 30 minutes ago is marked as an estimate; one whose reset time has passed starts
    again at 0% (also an estimate). None if no window is still running.
    """
    now = now or time.time()
    saved = read_saved_limits()
    if not isinstance(saved, dict):
        return None
    windows, running = [], False
    for key, seconds in CLAUDE_WINDOWS:
        w = saved.get(key)
        if not isinstance(w, dict) or w.get("used_percentage") is None:
            continue
        resets = parse_ts(w.get("resets_at"))
        running = running or bool(resets and resets > now)
        stale = now - float(w.get("saved_at") or 0) > SAVED_FRESH or not resets or resets <= now
        windows.append(make_window(seconds, w["used_percentage"], resets, estimate=stale, now=now))
    return make_service("claude", "Claude", "logs", windows) if running else None


def install_claude_mod(src):
    """Copy the mod from `src` into ~/.claude and have every Claude Code session load it.

    Claude Code loads the folders named in CLAUDE_CODE_PLUGIN_DIRS, read from the `env`
    block of ~/.claude/settings.json (so desktop app sessions get it too). Other folders
    already named there are kept. Running it again changes nothing but the mod's files.
    """
    dest = os.path.join(CLAUDE_DIR, MOD_DIR_NAME)
    for rel in MOD_FILES:
        target = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(src, *rel.split("/")), target)
    settings_path = os.path.join(CLAUDE_DIR, "settings.json")
    try:
        with open(settings_path, encoding="utf-8") as f:
            settings = json.load(f)
    except FileNotFoundError:
        settings = {}
    env = settings.get("env") if isinstance(settings.get("env"), dict) else {}
    entry = "~/.claude/" + MOD_DIR_NAME if CLAUDE_DIR == os.path.join(HOME, ".claude") else dest
    dirs = [d for d in str(env.get("CLAUDE_CODE_PLUGIN_DIRS") or "").split(os.pathsep) if d]
    if not any(os.path.normcase(os.path.expanduser(d)).rstrip("\\/") == os.path.normcase(dest) for d in dirs):
        if os.path.exists(settings_path):
            shutil.copyfile(settings_path, settings_path + ".before-ai-usage-tiles")
        env["CLAUDE_CODE_PLUGIN_DIRS"] = os.pathsep.join(dirs + [entry])
        settings["env"] = env
        tmp = settings_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        os.replace(tmp, settings_path)
    print(f"Claude Code mod installed in {dest}. Sessions you start from now on save your Claude usage.")


def uninstall_claude_mod():
    """Undo install_claude_mod: drop the mod's folder and its CLAUDE_CODE_PLUGIN_DIRS entry."""
    dest = os.path.join(CLAUDE_DIR, MOD_DIR_NAME)
    settings_path = os.path.join(CLAUDE_DIR, "settings.json")
    try:
        with open(settings_path, encoding="utf-8") as f:
            settings = json.load(f)
        env = settings.get("env") or {}
        dirs = [d for d in str(env.get("CLAUDE_CODE_PLUGIN_DIRS") or "").split(os.pathsep) if d]
        keep = [d for d in dirs
                if os.path.normcase(os.path.expanduser(d)).rstrip("\\/") != os.path.normcase(dest)]
        if keep != dirs:
            if keep:
                env["CLAUDE_CODE_PLUGIN_DIRS"] = os.pathsep.join(keep)
            else:
                env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
            if not env:
                settings.pop("env", None)
            tmp = settings_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(settings, f, indent=2)
            os.replace(tmp, settings_path)
    except (OSError, ValueError, AttributeError):
        pass
    shutil.rmtree(dest, ignore_errors=True)
    try:
        os.remove(os.path.join(CLAUDE_DIR, SAVED_LIMITS_FILE))
    except OSError:
        pass


def claude(cfg):
    return claude_from_api() or claude_from_mod() or claude_from_logs(cfg)


# --------------------------------------------------------------------- Codex

def codex(cfg):
    """Latest rate-limit snapshot Codex wrote to its session logs.

    Codex can write several snapshots per turn, one per limit bucket ("limit_id"). The
    "codex" bucket holds the 5h/weekly plan limits; others such as "premium" are often
    empty (primary/secondary null) and are written a moment later. So only snapshots
    with numbers count, and the "codex" bucket (or one with no limit_id) wins over others.
    """
    cutoff = time.time() - 8 * DAY
    found = {True: (0.0, None), False: (0.0, None)}  # is the plan bucket? -> (ts, limits)

    def has_numbers(limits):
        return any(isinstance(limits.get(k), dict) and limits[k].get("used_percent") is not None
                   for k in ("primary", "secondary"))

    for path in glob.glob(os.path.join(CODEX_DIR, "sessions", "**", "*.jsonl"), recursive=True):
        try:
            if os.path.getmtime(path) < cutoff:
                continue
            with open(path, errors="replace") as f:
                for line in f:
                    if '"rate_limits"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    payload = d.get("payload") or d.get("msg") or d
                    limits = payload.get("rate_limits")
                    ts = parse_ts(d.get("timestamp")) or os.path.getmtime(path)
                    if not isinstance(limits, dict) or not has_numbers(limits):
                        continue
                    plan = limits.get("limit_id") in (None, "codex")
                    if ts >= found[plan][0]:
                        found[plan] = (ts, limits)
        except OSError:
            continue
    best_ts, best = found[True] if found[True][1] else found[False]
    if not best:
        return None

    windows = []
    for key, default_minutes in (("primary", 300), ("secondary", 10080)):  # either may be missing
        w = best.get(key)
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        resets = parse_ts(w.get("resets_at"))
        if resets is None and w.get("resets_in_seconds") is not None:
            resets = best_ts + float(w["resets_in_seconds"])
        minutes = w.get("window_minutes") or default_minutes
        windows.append(make_window(minutes * 60, w["used_percent"], resets))
    return make_service("codex", "Codex", "logs", windows) if windows else None


# ---------------------------------------------------------------------- Grok

def grok(cfg):
    """EXPERIMENTAL. Reads grok.com's undocumented rate-limit endpoint with your browser cookie.

    Off unless config has "grok_cookie". Grok limits are rolling counts, so there is
    usually no fixed reset time (resets_at = null). Cloudflare may block this request.
    """
    cookie = cfg.get("grok_cookie")
    if not cookie:
        return None
    by_seconds = {}
    for model in cfg.get("grok_models", ["grok-4"]):
        data = http_json(
            "https://grok.com/rest/rate-limits", "POST",
            headers={"Cookie": cookie, "Origin": "https://grok.com", "Referer": "https://grok.com/",
                     "User-Agent": cfg.get("grok_user_agent", "Mozilla/5.0")},
            body={"requestKind": "DEFAULT", "modelName": model},
        )
        total = data.get("totalQueries") or data.get("totalTokens")
        remaining = data.get("remainingQueries", data.get("remainingTokens"))
        seconds = data.get("windowSizeSeconds")
        if not total or remaining is None or not seconds:
            raise ValueError(f"unexpected response for {model}: {sorted(data)}")
        wait = data.get("waitTimeSeconds")
        w = make_window(seconds, 100.0 * (total - remaining) / total,
                        time.time() + float(wait) if wait else None)
        # keep the most used model per window length
        if w["id"] not in by_seconds or w["used_percent"] > by_seconds[w["id"]]["used_percent"]:
            by_seconds[w["id"]] = w
    return make_service("grok", "Grok", "web", list(by_seconds.values())) if by_seconds else None


# ---------------------------------------------------------------- OpenRouter

OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"


def openrouter_key_info(key):
    """What OpenRouter says about this key: spending per UTC day/week/month and its own limit."""
    if not re.fullmatch(r"[!-~]+", key):  # checked here because urllib's own error would print the key
        raise ValueError("the saved OpenRouter key holds spaces or odd characters")
    return http_json(OPENROUTER_KEY_URL, headers={"Authorization": f"Bearer {key}",
                                                  "User-Agent": "ai-usage-tiles"})["data"]


def openrouter_window(label, seconds, spent, limit, resets_at):
    """A spending window. used_percent is null when there's no limit to compare with."""
    w = make_window(seconds, 100.0 * spent / limit if limit else (100 if limit == 0 else 0), resets_at)
    w["id"] = label
    if limit is None:
        w["used_percent"] = None
    w["spent_usd"] = round(spent, 4)
    w["limit_usd"] = round(limit, 4) if limit is not None else None
    return w


def openrouter(cfg):
    """OpenRouter spending of one API key: today and this month, in US dollars.

    Off unless config has "openrouter_key" (set by --openrouter). The bars need a limit:
      1. "openrouter_monthly_budget" from the config, else the key's own monthly limit. The day bar
         then compares today with an even share of it (budget / days in the month).
      2. A key limit that resets daily or weekly, or never, fills the bar of that period instead.
      3. No limit at all: only dollar amounts.
    OpenRouter's days, weeks (from Monday) and months all start at midnight UTC.
    """
    key = cfg.get("openrouter_key")
    if not key:
        return None
    data = openrouter_key_info(key)
    byok = bool(data.get("include_byok_in_limit"))

    def spent(period):
        return float(data[f"usage{period}"]) + (float(data.get(f"byok_usage{period}") or 0) if byok else 0.0)

    today = dt.datetime.fromtimestamp(time.time(), dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    next_month = (month + dt.timedelta(days=32)).replace(day=1)
    days = (next_month - month).days
    tomorrow = (today + dt.timedelta(days=1)).timestamp()
    next_week = (today + dt.timedelta(days=7 - today.weekday())).timestamp()

    limit, period = data.get("limit"), data.get("limit_reset")
    limit = float(limit) if limit is not None else None
    monthly = cfg.get("openrouter_monthly_budget")
    if monthly is None and period == "monthly":
        monthly = limit
    first = openrouter_window("1d", DAY, spent("_daily"), None, tomorrow)
    if monthly is not None:
        first = openrouter_window("1d", DAY, spent("_daily"), float(monthly) / days, tomorrow)
    elif limit is not None and period == "daily":
        first = openrouter_window("1d", DAY, spent("_daily"), limit, tomorrow)
    elif limit is not None and period == "weekly":
        first = openrouter_window("7d", 7 * DAY, spent("_weekly"), limit, next_week)
    elif limit is not None:  # never resets: the key stops for good once it's spent
        first = openrouter_window("all", 0, spent(""), limit, None)
    return make_service("openrouter", "OpenRouter", "api", [
        first, openrouter_window("mo", days * DAY, spent("_monthly"),
                                 float(monthly) if monthly is not None else None, next_month.timestamp())])


def openrouter_summary(service):
    names = {"1d": "today", "7d": "this week", "mo": "this month", "all": "in total"}
    return ", ".join(f"${w['spent_usd']:.2f} {names[w['id']]}"
                     + (f" of ${w['limit_usd']:.2f}" if w["limit_usd"] is not None else "")
                     for w in service["windows"])


def parse_budget(text):
    """'20', '$20' or '12,50' -> dollars. ValueError for anything else, including zero."""
    m = re.fullmatch(r"\$?\s*(\d+)(?:[.,](\d{1,2}))?", text.strip())
    value = float(f"{m[1]}.{m[2] or 0}") if m else 0
    if not value:
        raise ValueError("not an amount")
    return value


def setup_openrouter():
    """Ask for the key (hidden) and a monthly budget, check them with OpenRouter, save them on this computer."""
    if not interactive():
        sys.exit("Run this yourself in a normal terminal window: it asks for your OpenRouter key with hidden typing.")
    cfg = load_config()
    print("Your key stays on this computer. Only the dollar amounts it has spent are uploaded to your secret Gist.")
    print("Keys: https://openrouter.ai/settings/keys\n")
    prompt = "Paste your OpenRouter API key (hidden; right-click pastes on Windows"
    prompt += "; press Enter to keep the saved one): " if cfg.get("openrouter_key") else "): "
    key = getpass.getpass(prompt).strip() or cfg.get("openrouter_key")
    if not key:
        sys.exit("No key entered; nothing changed.")
    try:
        info = openrouter_key_info(key)
    except urllib.error.HTTPError as e:
        sys.exit("OpenRouter doesn't accept that key; nothing changed." if e.code == 401
                 else f"OpenRouter answered HTTP {e.code}; nothing changed. Try again later.")
    except urllib.error.URLError as e:
        sys.exit(f"Couldn't reach OpenRouter ({e.reason}); nothing changed.")
    except ValueError:
        sys.exit("That doesn't look like an OpenRouter key; nothing changed.")
    if info.get("is_management_key"):
        print("Note: this is a management key, which can't run models, so its own spending stays at $0.")

    old = cfg.get("openrouter_monthly_budget")
    print("\nA monthly budget in US dollars gives the tile its bars. It only colours the tile and never blocks the key.")
    keep = f"keep ${old:g}" if old else "no budget of your own"
    while True:
        answer = input(f"Monthly budget, e.g. 20 (Enter = {keep}, 0 = none): ").strip()
        try:
            budget = old if not answer else None if answer == "0" else parse_budget(answer)
            break
        except ValueError:
            print("Type an amount such as 20 or 12.50.")

    cfg = load_config()  # the 5-min task may have saved something while we waited
    cfg["openrouter_key"] = key
    cfg.pop("openrouter_monthly_budget", None)
    if budget:
        cfg["openrouter_monthly_budget"] = budget
    save_config(cfg)
    print(f"\nSaved. OpenRouter: {openrouter_summary(openrouter(cfg))}.")
    print("The tile gets it with the next upload, within 5 minutes.")


def remove_openrouter():
    cfg = load_config()
    had = cfg.pop("openrouter_key", None)
    cfg.pop("openrouter_monthly_budget", None)
    if had:
        save_config(cfg)
    print("OpenRouter key removed from this computer." if had else "No OpenRouter key was saved.")


COLLECTORS = (("claude", claude), ("codex", codex), ("grok", grok), ("openrouter", openrouter))


# ---------------------------------------------------------------------- Gist

def migrate_config():
    """Windows: move the config from its old place (~/.config) next to the script, once."""
    if CONFIG_PATH == LEGACY_CONFIG_PATH or os.path.exists(CONFIG_PATH) or not os.path.exists(LEGACY_CONFIG_PATH):
        return
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        os.replace(LEGACY_CONFIG_PATH, CONFIG_PATH)
        os.rmdir(os.path.dirname(LEGACY_CONFIG_PATH))  # only if now empty
    except OSError:
        pass


def run_lock():
    """At most one collector run at a time, however many schedulers start it. Returns the lock path,
    or None if another run holds it. A lock older than 10 min is from a crashed run and is taken over."""
    path = os.path.join(os.path.dirname(CONFIG_PATH), "run.lock")
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    for _ in range(2):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            return path
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) < LOCK_STALE_SECONDS:
                    return None
                os.remove(path)
            except OSError:
                return None
    return None


def load_config():
    migrate_config()
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    """Write the config readable only by you, from the first byte (it can hold a token)."""
    os.makedirs(os.path.dirname(CONFIG_PATH), mode=0o700, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)


def github_token(cfg):
    token = cfg.get("github_token") or os.environ.get("AI_USAGE_GITHUB_TOKEN")
    if token:
        return token
    if shutil.which("gh"):
        try:
            out = run_hidden(["gh", "auth", "token"], timeout=15)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def upload(cfg, token, content):
    headers = {"Authorization": f"Bearer {token}",
               "Accept": "application/vnd.github+json", "User-Agent": "ai-usage-tiles"}
    files = {GIST_FILE: {"content": content}}
    if cfg.get("gist_id"):
        try:
            http_json(f"https://api.github.com/gists/{cfg['gist_id']}", "PATCH", headers, {"files": files})
            return cfg["gist_id"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            print("Gist not found (deleted?); creating a new one. Pair your phone again.", file=sys.stderr)
    res = http_json("https://api.github.com/gists", "POST", headers,
                    {"public": False, "description": "AI Usage Tiles (usage numbers only)", "files": files})
    cfg["gist_id"] = res["id"]
    save_config(cfg)
    return cfg["gist_id"]


def show_pairing(gist_id):
    link = f"{PAIR_PAGE}#{gist_id}"
    if link_missing(PAIR_PAGE):
        print("\nPair your phone: open the AI Usage Tiles app and paste this Gist ID.")
        print("(The pairing page isn't online yet, so the one-tap link won't work.)\n")
        print(f"    Gist ID: {gist_id}\n")
        return
    print("\nPair your phone: scan this code with the phone camera (it also offers the app download),")
    print("or open the link on the phone, or paste the Gist ID into the app.\n")
    if shutil.which("qrencode"):
        subprocess.run(["qrencode", "-t", "ANSIUTF8", link])
    else:
        print("    (install 'qrencode' to see a scannable QR code here)")
    print(f"    Gist ID: {gist_id}")
    print(f"    Link:    {link}\n")


def interactive():
    """True only when a person can type here. On Windows, os.isatty() is also True for NUL
    (e.g. when an AI agent or the scheduler runs us), so ask the console API instead."""
    try:
        fd = sys.stdin.fileno()
        if not os.isatty(fd):
            return False
        if os.name == "nt":
            import ctypes
            import msvcrt
            mode = ctypes.c_uint32()
            return bool(ctypes.windll.kernel32.GetConsoleMode(msvcrt.get_osfhandle(fd), ctypes.byref(mode)))
        return True
    except (OSError, ValueError, AttributeError):
        return False


def error_code(e):
    """Short, fixed error label for the Gist. Full text (which can hold local paths) stays on stderr."""
    if isinstance(e, urllib.error.HTTPError):
        return f"http_{e.code}"
    if isinstance(e, (urllib.error.URLError, TimeoutError)):
        return "network"
    if isinstance(e, (ValueError, KeyError)):
        return "parse"
    if isinstance(e, OSError):
        return "file"
    return type(e).__name__


def collect(cfg):
    services, errors = [], {}
    for sid, fn in COLLECTORS:
        try:
            s = fn(cfg)
            if s:
                services.append(s)
        except Exception as e:  # one broken source must not hide the others
            errors[sid] = error_code(e)
            print(f"{sid}: {type(e).__name__}: {e}", file=sys.stderr)
    return {"version": SCHEMA_VERSION, "updated": round(time.time()),
            "services": services, "errors": errors}


# -------------------------------------------------------------------- doctor

def doctor(cfg):
    """Checks every requirement and prints one line each with a fix. Exit code 1 if anything blocks.

    Meant for people and for AI assistants following AGENTS.md.
    """
    results = []  # (level, name, detail, fix)  level: ok | warn | fail

    def add(level, name, detail, fix=""):
        results.append((level, name, detail, fix))

    now = time.time()
    claude_estimate = False

    # 1. Python
    v = sys.version_info
    add("ok" if v >= (3, 8) else "fail", "Python", f"{v.major}.{v.minor}.{v.micro}",
        "" if v >= (3, 8) else "Install Python 3.8 or newer")

    if private_app_copy(__file__):
        add("fail", "Install location", "this copy is in an app's private folder, which Task Scheduler can't see",
            "Run the installer and --doctor from a normal PowerShell window (Start menu), not from inside the app")

    # 2. Claude Code
    if not os.path.isdir(CLAUDE_DIR):
        add("warn", "Claude Code", f"not found ({CLAUDE_DIR})",
            "Skip if you don't use Claude Code. Otherwise install it and run `claude` once")
    else:
        api = None
        try:
            api = claude_from_api()
        except Exception:
            pass
        sl = claude_from_mod()
        if api:
            add("ok", "Claude Code", "exact usage via your Claude Code login: "
                + ", ".join(w["id"] for w in api["windows"]))
        elif sl:
            fresh = not any(w["estimate"] for w in sl["windows"])
            add("ok" if fresh else "warn", "Claude Code",
                "real usage saved by the Claude Code mod: " + ", ".join(w["id"] for w in sl["windows"])
                + ("" if fresh else " (last saved over 30 min ago, may be behind)"),
                "" if fresh else "It refreshes the next time you use Claude Code on this computer")
            claude_estimate = not fresh
        else:
            claude_estimate = True
            oauth = claude_credentials()
            expires = parse_ts(oauth.get("expiresAt")) if oauth else None
            if not oauth:
                add("warn", "Claude Code", "no saved login; using log estimate (5h only, approximate)",
                    "Run `claude auth login` in a normal terminal and sign in with your Claude Pro/Max account. "
                    "Being signed in to the Claude desktop app is not enough")
            elif expires and expires < now:
                add("warn", "Claude Code", "saved login expired; using log estimate (5h only, approximate)",
                    "Run `claude` in a normal terminal and send one message to refresh it. "
                    "If that doesn't help, run `claude auth login`")
            else:
                add("warn", "Claude Code", "login found but the usage API failed; using log estimate",
                    "Try again in a few minutes. If it keeps failing, run `claude auth login`")

        if not os.path.isfile(os.path.join(CLAUDE_DIR, MOD_DIR_NAME, "hooks", "register.ts")):
            add("warn", "Claude Code mod", "not installed: Claude's numbers stop when the saved login expires",
                "Re-run the installer, which adds it (see README)")
        else:
            add("ok", "Claude Code mod", "installed; saves your Claude usage after each Claude Code turn")

    # 3. Codex
    if not os.path.isdir(os.path.join(CODEX_DIR, "sessions")):
        add("warn", "Codex", f"no sessions found ({CODEX_DIR})",
            "Skip if you don't use Codex. Otherwise run one Codex task so it writes its first log")
    else:
        try:
            cx = codex(cfg)
        except Exception as e:
            cx = None
            add("fail", "Codex", f"couldn't read logs: {e}", "Report this as a bug with your Codex version")
        if cx:
            add("ok", "Codex", "rate limits found: " + ", ".join(w["id"] for w in cx["windows"]))
        elif not any(r[1] == "Codex" for r in results):
            add("warn", "Codex", "logs found but no rate-limit info in the last 8 days",
                "Use Codex once (signed in with ChatGPT), then run --doctor again")

    # 4. Grok (optional)
    if not cfg.get("grok_cookie"):
        add("ok", "Grok", "not configured (optional, experimental)")
    else:
        try:
            g = grok(cfg)
            add("ok" if g else "warn", "Grok", "rate limits found" if g else "no data returned")
        except Exception as e:
            add("warn", "Grok", f"failed: {type(e).__name__}: {e}"[:160],
                "Copy a fresh Cookie header and User-Agent from grok.com in your browser, or remove grok_cookie")

    # 5. OpenRouter (optional)
    if not cfg.get("openrouter_key"):
        add("ok", "OpenRouter", "not configured (optional; add a key with --openrouter)")
    else:
        try:
            add("ok", "OpenRouter", openrouter_summary(openrouter(cfg)))
        except Exception as e:
            add("warn", "OpenRouter", f"failed: {type(e).__name__}: {e}"[:160],
                "If the key was deleted or replaced, run --openrouter again in your own terminal")

    # 6. GitHub login
    token = github_token(cfg)
    if not token:
        add("fail", "GitHub login", "none found",
            "Run `gh auth login` (GitHub CLI), or set AI_USAGE_GITHUB_TOKEN to a token with the 'gist' scope")
    else:
        source = ("config file" if cfg.get("github_token") else
                  "AI_USAGE_GITHUB_TOKEN" if os.environ.get("AI_USAGE_GITHUB_TOKEN") else "GitHub CLI (gh)")
        try:
            req = urllib.request.Request("https://api.github.com/user", headers={
                "Authorization": f"Bearer {token}", "User-Agent": "ai-usage-tiles"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                login = json.loads(resp.read().decode()).get("login", "?")
                scopes = resp.headers.get("X-OAuth-Scopes")
            if scopes is None:
                # Fine-grained tokens (github_pat_...) don't report scopes; only an upload can tell.
                add("ok" if cfg.get("gist_id") else "warn", "GitHub login",
                    f"@{login} via {source}: fine-grained token, "
                    + ("see the Gist line for upload status" if cfg.get("gist_id")
                       else "can't check Gist access before the first upload"),
                    "" if cfg.get("gist_id") else "If setup fails with HTTP 403, give the token Account permissions > "
                    "Gists > Read and write, or run `gh auth login -s gist`")
            elif "gist" in [x.strip() for x in scopes.split(",")]:
                add("ok", "GitHub login", f"@{login} via {source}")
            else:
                add("fail", "GitHub login", f"@{login} via {source}, but no 'gist' scope (has: {scopes or 'none'})",
                    "Run `gh auth refresh -s gist`, or make a new token with the 'gist' scope")
        except urllib.error.HTTPError as e:
            add("fail", "GitHub login", f"rejected (HTTP {e.code}) via {source}",
                "Run `gh auth login` again, or replace the token")
        except urllib.error.URLError as e:
            add("fail", "GitHub login", f"can't reach GitHub ({e.reason})", "Check your internet connection")

    # 7. Gist (what the phone reads)
    gid = cfg.get("gist_id")
    if not gid:
        add("fail", "Gist", "not created yet", "Run: ai-usage-tiles --setup")
    else:
        try:
            gist = http_json(f"https://api.github.com/gists/{gid}", headers={"User-Agent": "ai-usage-tiles"})
            data = json.loads(gist["files"][GIST_FILE]["content"])
            age = (now - float(data.get("updated", 0))) / 60
            names = ", ".join(x["name"] for x in data.get("services", [])) or "no services"
            if age <= 20:
                add("ok", "Gist", f"{gid} updated {age:.0f} min ago ({names})")
            else:
                add("warn", "Gist", f"{gid} last updated {age:.0f} min ago",
                    "The scheduler isn't uploading; see the Scheduler line")
        except urllib.error.HTTPError as e:
            add("fail", "Gist", f"{gid} not readable (HTTP {e.code})",
                "It was deleted or the ID is wrong. Run --setup to create a new one and pair the phone again")
        except Exception as e:
            add("fail", "Gist", f"{gid} unreadable: {type(e).__name__}", "Run --setup, then --doctor again")

    # 8. Scheduler (exactly one)
    add(*scheduler_status())
    schedules = collector_schedules()
    if len(schedules) > 1:
        add("fail", "Duplicates", f"{len(schedules)} schedules run the collector: {', '.join(schedules)}",
            "Re-run the installer: it keeps one and removes the others")

    # 9. Phone links (the maintainer publishes these; pairing by Gist ID works without them)
    if link_missing(PAIR_PAGE):
        add("warn", "Pairing page", f"not online ({PAIR_PAGE})", "Paste the Gist ID into the app instead")
    apk = apk_url()
    if apk and link_missing(apk):
        add("warn", "App download", "no release published yet",
            "Use a test build from the repo's Actions page (needs a GitHub login)")

    icons = {"ok": "[ok]  ", "warn": "[warn]", "fail": "[FAIL]"}
    print("AI Usage Tiles doctor\n")
    for level, name, detail, fix in results:
        print(f"{icons[level]} {name}: {detail}")
        if fix and level != "ok":
            print(f"         fix: {fix}")
    usable = bool(collect(cfg)["services"])
    if not usable:
        print("\n[FAIL] No AI service is giving usage data yet. Fix at least one of Claude Code / Codex / Grok / OpenRouter.")
    failed = any(r[0] == "fail" for r in results) or not usable
    if failed:
        print("\nResult: needs attention")
    elif claude_estimate:
        print("\nResult: working, but Claude is only an estimate with no weekly number. "
              "Apply the Claude Code fix above for exact numbers")
    else:
        print("\nResult: all good. Pair your phone with: ai-usage-tiles --pair")
    return 1 if failed else 0


def hidden_task_command(task_xml):
    """True if a Task Scheduler task's XML starts a program that opens no window."""
    start = task_xml.find("<Command>")
    end = task_xml.find("</Command>", start)
    if start < 0 or end < 0:
        return False
    exe = os.path.basename(task_xml[start + len("<Command>"):end].strip().strip('"').replace("\\", "/")).lower()
    return exe in ("pythonw.exe", "pythonw", "wscript.exe", "wscript")


def collector_schedules():
    """Names of every OS schedule that runs the collector. More than one means a duplicate install."""
    def out(cmd):
        try:
            r = run_hidden(cmd, timeout=60)
            return r.stdout if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    found = []
    if sys.platform == "win32":
        import csv
        import io
        for row in csv.reader(io.StringIO(out(["schtasks", "/Query", "/FO", "CSV", "/V"]))):
            line = ",".join(row).lower()
            if len(row) > 1 and ("ai_usage_collector" in line or "ai-usage-tiles\\run-hidden" in line):
                name = row[1].lstrip("\\")
                if name not in found:
                    found.append(name)
        return found
    if sys.platform == "darwin" and os.path.exists(os.path.join(HOME, "Library", "LaunchAgents",
                                                                  "com.aiusagetiles.collector.plist")):
        found.append("launchd com.aiusagetiles.collector")
    if shutil.which("systemctl") and out(["systemctl", "--user", "is-enabled", "ai-usage-tiles.timer"]).strip() == "enabled":
        found.append("systemd ai-usage-tiles.timer")
    if shutil.which("crontab"):
        found += ["cron: " + l.strip() for l in out(["crontab", "-l"]).splitlines()
                  if "ai-usage-tiles" in l and not l.lstrip().startswith("#")]
    return found


def scheduler_status():
    def run(cmd):
        try:
            return run_hidden(cmd, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None

    fix = "Re-run the installer (see AGENTS.md)"
    if sys.platform == "win32":
        r = run(["schtasks", "/Query", "/TN", "AI Usage Tiles", "/XML"])
        if not (r and r.returncode == 0):
            return ("fail", "Scheduler", "Task Scheduler task 'AI Usage Tiles' missing", fix)
        if not hidden_task_command(r.stdout):
            return ("warn", "Scheduler", "Task 'AI Usage Tiles' runs in a visible console window (it flashes every 5 min)",
                    "Re-run the Windows installer; it sets the task to run hidden with pythonw")
        return ("ok", "Scheduler", "Task Scheduler task 'AI Usage Tiles' (hidden)", "")
    if sys.platform == "darwin":
        r = run(["launchctl", "list", "com.aiusagetiles.collector"])
        ok = bool(r and r.returncode == 0)
        return ("ok" if ok else "fail", "Scheduler", "launchd job" + ("" if ok else " not loaded"), "" if ok else fix)
    if shutil.which("systemctl"):
        r = run(["systemctl", "--user", "is-active", "ai-usage-tiles.timer"])
        if r and r.stdout.strip() == "active":
            return ("ok", "Scheduler", "systemd user timer active", "")
    if shutil.which("crontab"):
        r = run(["crontab", "-l"])
        if r and "ai-usage-tiles" in r.stdout:
            return ("ok", "Scheduler", "cron entry present", "")
    return ("fail", "Scheduler", "no timer found", fix)


def main():
    cfg = load_config()
    if "--doctor" in sys.argv:
        sys.exit(doctor(cfg))
    if "--install-claude-mod" in sys.argv:
        args = sys.argv[sys.argv.index("--install-claude-mod") + 1:]
        if not args:
            sys.exit("Usage: --install-claude-mod <folder holding the mod's .claude-plugin and hooks>")
        install_claude_mod(args[0])
        return
    if "--uninstall-claude-mod" in sys.argv:
        uninstall_claude_mod()
        return
    if "--openrouter" in sys.argv:
        setup_openrouter()
        return
    if "--remove-openrouter" in sys.argv:
        remove_openrouter()
        return
    if "--pair" in sys.argv:
        if not cfg.get("gist_id"):
            sys.exit("Not set up yet. Run: ai-usage-tiles --setup")
        show_pairing(cfg["gist_id"])
        return
    if "--print" in sys.argv:
        print(json.dumps(collect(cfg), indent=2))
        return
    lock = run_lock()
    if not lock:
        print("Another run is in progress; skipping this one.", file=sys.stderr)
        return
    try:
        upload_and_report(cfg)
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def upload_and_report(cfg):
    payload = json.dumps(collect(cfg), indent=2)

    token = github_token(cfg)
    if not token and "--setup" in sys.argv and interactive():
        print("No GitHub login found. Easiest: install the GitHub CLI and run `gh auth login`, then re-run setup.")
        print("Or create a classic token with only the 'gist' scope:")
        print("  https://github.com/settings/tokens/new?scopes=gist&description=AI+Usage+Tiles")
        token = getpass.getpass("Paste token (hidden; press Enter to stop): ").strip()
        if token:
            cfg["github_token"] = token
            save_config(cfg)
    if not token:
        sys.exit("No GitHub login. Run `gh auth login` (GitHub CLI), or set AI_USAGE_GITHUB_TOKEN, "
                 "then run: ai-usage-tiles --setup")

    try:
        gist_id = upload(cfg, token, payload)
    except urllib.error.HTTPError as e:
        hint = ("the login can't write Gists. GitHub CLI: run `gh auth refresh -s gist` (or "
                "`gh auth login -s gist`). Fine-grained token (github_pat_...): give it "
                "Account permissions > Gists > Read and write at https://github.com/settings/tokens"
                if e.code in (401, 403) else "try again later")
        sys.exit(f"GitHub refused the upload (HTTP {e.code}): {hint}")
    except urllib.error.URLError as e:
        sys.exit(f"Couldn't reach GitHub ({e.reason}). Check your internet connection.")
    if "--setup" in sys.argv:
        found = [s["name"] for s in json.loads(payload)["services"]] or ["nothing yet"]
        print(f"Found usage for: {', '.join(found)}")
        show_pairing(gist_id)


if __name__ == "__main__":
    main()
