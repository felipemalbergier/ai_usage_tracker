# AI Usage Tiles: install checklist for AI assistants

You're helping a user install **AI Usage Tiles**: 1×1 Android home-screen tiles that show how much of their Claude, Codex and Grok subscription limits they've used. A small script on this computer uploads the numbers to a secret Gist in the user's own GitHub account; the phone app reads it.

Work through the phases **in order**, tick each item, and tell the user briefly what you're doing. Keep your messages short and friendly, and assume the user may not be a developer.

## Rules (always)
- **Never ask for, show or paste secrets in the chat.** That covers GitHub tokens, cookies and passwords. When a secret is needed, the user types it into their own terminal. In Claude Code they can prefix a command with `!` to run it themselves.
- **Ask before installing anything** that isn't AI Usage Tiles itself (Python, GitHub CLI, qrencode). Use the OS's normal package manager.
- **No sudo or admin rights** for AI Usage Tiles itself. Package installs can need them; ask first.
- **Don't edit Claude Code or Codex settings yourself.** The installer's one Claude Code change (adding its mod, Phase 3) is the only exception.
- **On Windows, nothing may ever pop up.** The scheduled task must run hidden (`pythonw.exe`, or `wscript.exe` with the installer's `run-hidden.vbs`), never `python.exe` or `py.exe`, and never through a visible PowerShell/cmd window. Always use `install.ps1` to create the task; don't create or edit it by hand.
- **On Windows, install from a normal PowerShell window** (Start menu), not from inside a packaged app such as the Claude desktop app. Windows redirects that app's `%LOCALAPPDATA%` files to a private folder the scheduled task can't see. The installer stops with a message if this happens; then give the user the command to run themselves. Run `--doctor` there too.
- If a step fails twice, stop, show the exact error, and run `TILES --doctor` (Phase 4).

---

## Where it lives (always the same, on every computer)
There is exactly **one** install per user account, always at these places. Never copy the script anywhere else, run it from a download folder, or create a scheduled task, timer or cron line yourself: the installer does all of that, and re-running it **updates in place** (same Gist, same phone pairing).

| | Windows | macOS (not tested yet) | Linux (not tested yet) |
|---|---|---|---|
| Collector script | `%LOCALAPPDATA%\ai-usage-tiles\ai_usage_collector.py` | `~/.local/bin/ai-usage-tiles` | `~/.local/bin/ai-usage-tiles` |
| Config (Gist ID, optional token/cookie) | `%LOCALAPPDATA%\ai-usage-tiles\config.json` | `~/.config/ai-usage-tiles/config.json` | `~/.config/ai-usage-tiles/config.json` |
| Schedule (every 5 min) | Task Scheduler task `AI Usage Tiles` | launchd `com.aiusagetiles.collector` | systemd user timer `ai-usage-tiles.timer` (cron line if there's no systemd) |

**`TILES`** in this file means the collector command, always run exactly like this:
- Windows (PowerShell): `py -3 "$env:LOCALAPPDATA\ai-usage-tiles\ai_usage_collector.py"` (use `python` instead of `py -3` only if `py` isn't found)
- macOS / Linux: `~/.local/bin/ai-usage-tiles`

**Before installing, check whether it's already installed:**
- Windows: `Test-Path "$env:LOCALAPPDATA\ai-usage-tiles\ai_usage_collector.py"` and `Get-ScheduledTask -TaskName 'AI Usage Tiles'`
- macOS / Linux: `test -x ~/.local/bin/ai-usage-tiles && echo installed`

If it is, tell the user, run `TILES --doctor`, and update by re-running the installer (Phase 3). Don't uninstall first: that deletes the config with the Gist ID, and the phone would need pairing again.

Only one copy runs at a time: the collector takes a lock, the installer removes any other schedule that runs it, and `--doctor` fails with "Duplicates" if it finds more than one.

**macOS and Linux haven't been tested on a real computer yet** (only Windows 11 has). Tell macOS and Linux users this before installing, and report anything that fails.

---

## Phase 1: explain and get a yes
Tell the user, in 3–4 lines:
- what will be installed: one script, run every 5 min by the OS scheduler, and, if they use Claude Code, a small Claude Code mod that saves their real Claude 5h and weekly usage after each Claude reply (in the terminal, the desktop app, `claude -p` and Remote Control);
- what leaves the computer: **only** usage %, window lengths, reset times, the upload time, how each number was read (`api`, `logs` or `web`) and short error codes, in a secret Gist on *their* GitHub. No prompts, code, tokens or cookies. Anyone with the Gist link can see it, their GitHub username and its update history;
- that it's unofficial, and reads Claude Code's login and Codex's logs on this computer;
- that it can be removed with one command (Phase 8).

Continue only after they agree.

## Phase 2: prerequisites (check each, help fix what's missing)

| # | Check | How to check | If missing |
|---|---|---|---|
| 2.1 | **OS** | `uname -s` (Linux/Darwin) or PowerShell `$PSVersionTable` (Windows) | Only Linux, macOS and Windows are supported |
| 2.2 | **Python 3.8+** | `python3 --version`; Windows: `py -3 --version` | macOS: `xcode-select --install` or `brew install python`. Linux: `sudo apt install python3` (or the distro equivalent). Windows: `winget install Python.Python.3.12`, then open a new terminal. **Ask first.** |
| 2.3 | **At least one AI tool on this computer** | Claude Code: `claude --version` and `~/.claude` exists. Codex: `codex --version` and `~/.codex/sessions` exists. | Tell the user which ones you found. If neither is found, explain that only Claude Code and Codex used *on this computer* are tracked (plus optional Grok). Ask whether to continue. |
| 2.4 | **Claude Code is signed in with a Pro/Max plan** (if used) | `~/.claude/.credentials.json` has a `claudeAiOauth` entry (Linux; older Windows versions), a Windows Credential Manager entry with "Claude" in its name (newer Windows versions; `cmdkey /list`), or Keychain item `Claude Code-credentials` (macOS). `--doctor` reports which one it found. | The user runs `claude auth login` (or `claude`, then `/login`) with their Pro/Max account, in their own terminal. Without it, or with an API key, Claude shows only a rough 5h estimate and no weekly limit. Tell the user this plainly. |
| 2.5 | **Codex is signed in with ChatGPT** (if used) | `codex login status`, if available | Ask the user to run `codex login` |
| 2.6 | **GitHub account** | Ask the user | Free sign-up at https://github.com/signup |
| 2.7 | **GitHub login on this computer, with the `gist` scope** | `gh auth status`. The scopes line must include `gist`. A fine-grained token (`github_pat_…`) shows no scopes; it needs **Gists: read and write**, and the first upload in Phase 3 confirms it. | **Option A (preferred):** install the GitHub CLI (macOS `brew install gh`, Windows `winget install GitHub.cli`, Linux https://cli.github.com), then the user runs `gh auth login`. If `gist` is missing, the user runs `gh auth refresh -s gist`. **Option B:** the user creates a classic token with only the `gist` scope at https://github.com/settings/tokens/new?scopes=gist, then opens a **separate terminal window** (not through you) and runs `TILES --setup`, which asks for the token with hidden input. |
| 2.8 | *(optional)* **qrencode**, to show a QR code | `qrencode --version` | macOS `brew install qrencode`, Linux `sudo apt install qrencode`. Skip on Windows; the link works without it. |

## Phase 3: install
- **macOS / Linux:**
  ```bash
  curl -fsSL https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.sh | bash
  ```
- **Windows (PowerShell):**
  ```powershell
  irm https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.ps1 | iex
  ```

**Expected output:**
- "Installed …"
- "Scheduled with …"
- "Found usage for: …"
- a pairing link and Gist ID.
- if Claude Code is installed: "Claude Code mod installed in …". Tell the user it loads in Claude Code sessions they start from now on (an open session needs a restart), and needs Claude Code 2.1.287+ (2.1.286+ in the desktop app; `claude --version`, or `/status` there).

On Windows, "Scheduled with Task Scheduler (every 5 min, hidden …)" confirms the task runs without a window. Tell the user nothing will flash on screen.

If setup stopped on the GitHub login, fix item 2.7, then run `TILES --setup`.

## Phase 4: verify
Run `TILES --doctor`.

- **Each `[FAIL]` line has a `fix:`.** Apply it, with the user's permission where Rules say so, and re-run until there are no `[FAIL]` lines.
- **`[warn]` lines** are fine if they're about a tool the user doesn't use.
- **Windows:** the Scheduler line must say "(hidden)". If it warns about a visible console window, re-run the installer from Phase 3.
- **"Claude Code mod: not installed"**: re-run the installer (Phase 3). Once the user has sent one message in a new Claude Code session, the Claude line should say "real usage saved by the Claude Code mod".
- **Claude "log estimate" warning** (the result then says "working, but Claude is only an estimate"): the Claude login wasn't found or has expired, so Claude shows only an approximate 5h number and no weekly one. Have the user run `claude auth login` (item 2.4) in a normal terminal, then re-run `--doctor`.
- **"Pairing page" / "App download" warnings:** the maintainer hasn't published them yet. Pairing still works by pasting the Gist ID (Phase 5).

Also run `TILES --print` and show the user a one-line summary per service, e.g. "Claude: 5h 42% used, 7d 18% used".

## Phase 5: phone
1. Run `TILES --pair` and give the user the **link** (and the QR code if shown). If it prints only a Gist ID, the pairing page isn't online yet: the user pastes the Gist ID into the app instead. If `--doctor` warns "App download: no release published yet", the user needs a test build from the repo's Actions page; downloading it needs a GitHub login, the app itself doesn't.
2. Tell them:
   1. On the Android phone, open the link, or scan the QR code with the camera.
   2. Tap **"Don't have the app? Download it"**. Allow "install unknown apps" for the browser when Android asks, then install.
   3. Go back to the link and tap **"Open in the app"**. It pairs automatically. They can also open the app and paste the Gist ID.
   4. Long-press the home screen → **Widgets** → **AI Usage Tiles** → drag Claude, Codex, Grok and/or OpenRouter tiles anywhere.
   5. Tap a tile to flip between usage bars and exact reset times. Each tap also fetches the latest numbers.
3. Explain the tile in 3 lines:
   - the fill is how much they've used;
   - the white line is how much of the time window has passed;
   - green means on track, yellow a bit fast, red means they'll run out before the reset.

## Phase 6: optional Grok (experimental, only if the user asks)
Explain the risks before starting:
- it uses their logged-in grok.com browser cookie;
- grok.com may block it;
- the cookie expires;
- it may be against grok.com's terms.

If they still want it, the **user** does the following (you never see the cookie):
1. In a desktop browser, open grok.com while logged in. Open DevTools → Network, reload, click any `grok.com` request, and copy the **Cookie** request header and the **User-Agent**.
2. Edit the config file (see "Where it lives") and add:
   ```json
   "grok_cookie": "<paste>", "grok_user_agent": "<paste>"
   ```
3. Run `--doctor`. If Grok fails, suggest removing those two keys.

## Phase 6b: optional OpenRouter (only if the user asks)
Tell the user that the dollars this key has spent, and the budget, will also be in the secret Gist. The key itself stays on this computer.

The **user** runs `TILES --openrouter` in their own terminal window (never through you, and never paste the key in the chat). It asks for the key with hidden input, then for an optional monthly budget. Then run `TILES --doctor`; the OpenRouter line shows the spending. `TILES --remove-openrouter` undoes it.

## Phase 7: wrap up
Tell the user:
- the tiles refresh every 15 min, and the PC uploads every 5 min while it's on;
- the tile shows "⚠ PC offline" if the PC hasn't uploaded for 3 h;
- usage from Claude Code on the web or Codex cloud tasks isn't counted;
- per-model limits (e.g. Opus) aren't shown.

## Phase 8: uninstall (only if asked)
- **macOS / Linux:**
  ```bash
  curl -fsSL https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.sh | bash -s -- --uninstall
  ```
- **Windows:**
  ```powershell
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.ps1))) -Uninstall
  ```

Then tell them to delete the Gist at https://gist.github.com and uninstall the phone app.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| "No GitHub login" | Item 2.7 |
| "needs the 'gist' scope" / HTTP 403 | `gh auth refresh -s gist` (user runs it) |
| HTTP 403 with a fine-grained token (`github_pat_…`) | The user edits that token at https://github.com/settings/tokens: Account permissions → Gists → Read and write. Or runs `gh auth login -s gist` (replaces the token gh uses). |
| `[FAIL] Scheduler` | Re-run the installer. On Linux without systemd or cron, tell the user to run `ai-usage-tiles` every 5 min some other way. |
| Windows: a black console window flashes every 5 min | The task was set up by an older installer or by hand with `python.exe`. Update and re-run the Windows installer (Phase 3); it replaces the task with a hidden one. `--doctor` should then show the Scheduler line as "(hidden)". |
| Gist "last updated N min ago" | The computer was asleep or off, or the scheduler isn't running. Check the scheduler. |
| Claude shows `~` numbers | The user should run `claude` once to refresh its login |
| `claude auth status` says signed in, but `--doctor` says "no saved login" | That terminal belongs to the Claude desktop app, which lends it a temporary login the collector can't use. The user runs `claude auth login` in a normal terminal. An API key doesn't help: it can't see Pro/Max limits. |
| Windows: "Not installed: this window runs inside an app…" or `[FAIL] Install location` | Run the installer from a PowerShell window opened from the Start menu. |
| `[FAIL] Duplicates` | More than one schedule runs the collector (an older install, or one made by hand). Re-run the installer: it keeps one and removes the others. |
| Codex missing | Use Codex once (signed in with ChatGPT) on this computer |
| Tile says "Open app to set up" | Pair again (Phase 5) |
| Tile says "⚠ can't read usage" | Run `--doctor` on the PC |
| `ai-usage-tiles: command not found` | `~/.local/bin` isn't on PATH. Use `~/.local/bin/ai-usage-tiles`, or add it to PATH. |

---

## Developing this repo
This repo has two parts: the Android tiles (`android/` app, `collector/` PC script, `install.sh` / `install.ps1`, `docs/pair.html`) and a Windows widget (`windows/`, placeholder). `archive/` holds the old macOS menu-bar app; don't change it.

Read `HANDOFF.md` first. It holds the spec, the data contract and the decisions log. Run the tests with `python3 -m unittest discover -s tests -v`.
