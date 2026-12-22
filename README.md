# AI Usage Tracker

See how much of your AI coding subscriptions (Claude Code, Codex, Grok) you have left, and what your OpenRouter API key has spent, at a glance.

| Part | Folder | Status |
|---|---|---|
| **Android home-screen tiles** ("AI Usage Tiles") | [`android/`](android) + PC collector in [`collector/`](collector) | Ready to install (below) |
| **Windows widget** | [`windows/`](windows) | Placeholder, design not decided yet |
| Old macOS menu-bar app + Claude Code status line | [`archive/macos-statusbar/`](archive/macos-statusbar) | Archived, not maintained |

## AI Usage Tiles (Android)

Small Android home-screen tiles that show how much of your **Claude**, **Codex** and **Grok** subscription limits you've used, and whether you're on pace to last until they reset.

```
┌───────────────┐   ┌───────────────┐
│ Claude        │   │ Claude      ↻ │
│ 5h ▓▓▓░┃░░░░  │   │ 5h      15:10 │
│ 7d ▓▓▓▓┃░░░   │   │      in 2h 24m│
│               │   │ 7d  Thu 09:00 │
└───────────────┘   └───────────────┘
   page 1: usage       page 2: exact reset times (tap to flip)
```

- **One 1×1 tile per subscription.** Put each one anywhere, like an app icon.
- **Bar fill** = how much you've used. **White line** = how much of the window's time has passed.
  - 🟢 behind the line: on track to last until reset
  - 🟡 up to 15 points ahead: a bit fast
  - 🔴 more than 15 points ahead: you'll run out before reset
- **Tap a tile** to flip the page and fetch your computer's latest upload (it uploads every 5 min).
- Handles 5h + 7d limits, only 7d, or other window lengths.
- **You own your data.** Numbers go to a secret Gist in *your* GitHub account. There's no server and no account with us.

> Unofficial. Not affiliated with Anthropic, OpenAI or xAI. "Claude", "Codex" and "Grok" are trademarks of their owners. It reads usage through undocumented endpoints and local log files, which may change without notice.

## Install

### Easiest: ask your AI assistant
Open Claude Code or Codex on the computer you code on and paste this prompt. That's the whole install.

```
Install AI Usage Tiles for me, including its Claude Code mod if I use Claude Code. Fetch https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/AGENTS.md and follow every phase in order. Use the repo's own installer and collector script; don't write your own. Check each prerequisite and help me fix anything missing, but ask before installing anything. If I use Claude Code, make sure it's signed in with my subscription (I'll run `claude auth login` myself) so I get real 5h and weekly numbers, not just an estimate. If I use Codex, make sure it's signed in with ChatGPT. On Windows the background job must run hidden and never flash a window. Never ask me to paste a token or password into this chat. Then install, run --doctor until it passes, show me what will be uploaded with --print, and walk me through pairing my Android phone.
```

The assistant works through the checklist in [AGENTS.md](AGENTS.md). It:
- explains what gets installed and what leaves your computer, and waits for your OK
- checks Python, Claude Code, Codex and your GitHub login, and helps you fix what's missing
- runs the installer, which copies the collector script and schedules it every 5 minutes to update your secret Gist
- self-tests with `ai-usage-tiles --doctor`
- gives you the pairing link and guides you through the phone setup

**Good to know before you start:**
- **Claude:** real 5h and weekly numbers come from the **AI Usage Tiles mod for Claude Code**, which the installer adds. After each Claude reply it saves your plan's 5h and weekly usage on this computer, in every kind of Claude Code session: the terminal, the Claude desktop app's Code tab, `claude -p` and Remote Control. It needs Claude Code 2.1.287 or newer (2.1.286 in the desktop app); start a new session after installing so it loads. When Claude Code is signed in with your Pro/Max account (`claude auth login`), the collector also reads the exact numbers directly. Without either, you only get a rough 5h estimate and no weekly number.
- **Codex:** numbers come from the rate-limit info Codex records on this computer, so they refresh when you use Codex here. Sign in with ChatGPT (`codex login`).
- **Windows:** the scheduled job runs hidden. No console window should ever appear. If one does, re-run the installer.

### Or run it yourself
**macOS / Linux** (not tested on a real computer yet; Windows 11 is)
```bash
curl -fsSL https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.sh | bash
```
**Windows (PowerShell)**
```powershell
irm https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.ps1 | iex
```

**Needs:**
- Python 3.
- A GitHub login: either the [GitHub CLI](https://cli.github.com) signed in with `gh auth login` (easiest), or a token with only the `gist` scope.

**What the installer does:**
- Copies one script to your user folder.
- Runs it every 5 minutes with your OS's own scheduler, in the background. On Windows it runs hidden, so no window ever pops up.
- Creates a secret Gist and prints a **pairing link**.

On Windows, run it from a normal PowerShell window (Start menu), not a terminal inside another app such as the Claude desktop app.

It uses no admin rights. The only Claude Code setting it changes is adding its mod's folder (`~/.claude/ai-usage-tiles-mod`) to `CLAUDE_CODE_PLUGIN_DIRS` in the `env` block of `~/.claude/settings.json`; uninstalling removes it again.

### Phone
1. Open the pairing link on your Android phone, or scan the QR code if you have `qrencode` installed. It offers the APK download and pairs the app in one tap. You can also download [`ai-usage-tiles.apk`](https://github.com/felipemalbergier/ai_usage_tracker/releases/latest/download/ai-usage-tiles.apk) directly and paste the Gist ID into the app.
2. Long-press the home screen → **Widgets** → **AI Usage Tiles** → add Claude, Codex, Grok and/or OpenRouter.

## What's supported

| Service | How usage is read | Notes |
|---|---|---|
| Claude (Pro/Max, via Claude Code) | Claude Code's own usage endpoint, using your saved Claude Code login | The numbers the Claude Code mod last saved (`~` when over 30 min old), then a `~` estimate from local logs (5h only) |
| Codex (ChatGPT plan, Codex CLI) | Rate-limit info Codex writes to its local session logs | Updates when you use Codex on that computer |
| Grok (app/website) | **Experimental, off by default.** grok.com's limits endpoint with your browser cookie | See [HANDOFF.md §5.3](HANDOFF.md). May be blocked. |
| OpenRouter (API key) | **Off by default.** OpenRouter's official [key endpoint](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key) | Spending of one key, today and this month (below) |

### OpenRouter
Run this in your own terminal, then type or paste the key when it asks (the key stays hidden):
```
<command from the table below> --openrouter
```
It also asks for a monthly budget in US dollars. OpenRouter is pay-as-you-go, so the bars need something to compare with:
- **With a budget** (yours, or a monthly limit set on the key at OpenRouter): the `mo` bar is this month's spending against the budget, and the `1d` bar is today's spending against an even daily share of it.
- **With a daily, weekly or lifetime limit on the key:** that period gets a bar, and this month shows as an amount.
- **With neither:** the tile shows just the two dollar amounts. A tap only refreshes them.

With a budget or limit, tap the tile to see the amounts. Days and months follow OpenRouter's clock (UTC). Your account's credit balance isn't shown, because OpenRouter only gives it to management keys. `--remove-openrouter` forgets the key.

**Limits:**
- Only computers running the collector count. Claude Code on the web and Codex cloud tasks show up late or not at all.
- Grok usage from your phone isn't tracked.
- Per-model limits (e.g. Opus-only weekly limits) aren't shown.

## Privacy
- The Gist holds **only**: service names, window lengths, % used, reset times, the upload time, how each number was read (`api`, `logs` or `web`) and short error codes (like `http_403`). If you add an OpenRouter key, it also holds the dollars that key has spent and its limit or budget. No prompts, code, tokens, cookies or file paths.
- It's a *secret* Gist. It isn't listed anywhere, but anyone who has the Gist ID or link can read it, along with your GitHub username and the Gist's edit history (which shows roughly when your PC was on). Keep the link to yourself.
- Your GitHub token and the optional Grok cookie and OpenRouter key stay in a local config file, readable only by you.
- **Uninstall:** see [AGENTS.md](AGENTS.md#phase-8-uninstall-only-if-asked). Then delete the Gist at gist.github.com.

## Commands
There's one install per user, always in the same place. Re-running the installer updates it in place and keeps your Gist and phone pairing.

| | Windows | macOS / Linux |
|---|---|---|
| Run it as | `py -3 "$env:LOCALAPPDATA\ai-usage-tiles\ai_usage_collector.py"` | `~/.local/bin/ai-usage-tiles` |
| Config | `%LOCALAPPDATA%\ai-usage-tiles\config.json` | `~/.config/ai-usage-tiles/config.json` |
| Schedule | Task Scheduler task `AI Usage Tiles` | launchd `com.aiusagetiles.collector` (macOS), systemd `ai-usage-tiles.timer` or cron (Linux) |

Add one of these after it:
```
--setup   # (re)connect GitHub and show the pairing link
--pair    # show the pairing link again
--print   # see exactly what would be uploaded
--doctor  # check everything, with a fix for each problem
--openrouter         # add or change your OpenRouter key and monthly budget
--remove-openrouter  # forget the OpenRouter key
```

## For maintainers
- Forks: set `AI_USAGE_REPO=you/your-fork` when running the installer, or replace `felipemalbergier/ai_usage_tracker` everywhere.
- Turn on **GitHub Pages** (Settings → Pages → branch `main`, folder `/docs`). The pairing page lives there.
- Publish the app by pushing a tag: `git tag v1.0.0 && git push --tags`. Add the signing secrets listed in `.github/workflows/release.yml` so updates install cleanly.
- Tests: `python3 -m unittest discover -s tests -v` (also run by CI on every push).
- Spec, data contract and decisions: [HANDOFF.md](HANDOFF.md).

## License
MIT
