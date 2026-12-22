# AI Usage Tiles: handoff

This file is the single source of truth for the project: what we're building, every decision made so far, how the data flows, and what is still open. It's written for the next agent or developer who will finish and ship the Android app. Read it fully before changing anything.

---

## 1. Goal

The owner wants to see at a glance, on their **Android home screen**, how much of each AI subscription's usage limits is left, and whether they're on pace to last until the limit resets.

**Subscriptions in scope**

| Service | Plan | Where it's used |
|---|---|---|
| Claude | **Claude Pro**, used through Claude Code | Owner's Linux PC |
| Codex | ChatGPT plan, used through the Codex CLI | Owner's Linux PC |
| Grok | Grok app/website subscription (not the xAI API) | Browser / phone |

**Owner's environment:** Linux PC, Android phone. No Android Studio; APKs are built by GitHub Actions.

---

## 2. Decisions log

Newest last. Don't reverse any of these without asking the owner.

| # | Decision | Why |
|---|---|---|
| D1 | **Architecture:** PC collector → secret GitHub Gist → Android widget | Usage data lives on the PC (Claude Code/Codex logs and login). The Gist needs no server, and the phone holds no secrets. |
| D2 | **Native Android app** (Kotlin, AppWidget), built by **GitHub Actions** | The owner chose native over KWGT. There's no local Android SDK. |
| D3 | **Collector runs every 5 min** via the OS's per-user scheduler (systemd user timer / launchd / cron / Windows Task Scheduler); the widget fetches every 15 min (WorkManager's minimum) | Fresh enough without wasting battery or rate limits |
| D4 | **Grok is in scope.** It's experimental and opt-in (needs the user's grok.com browser cookie). | The owner asked to include it. There's no official usage API (§5.3). |
| D5 | **One 1×1 tile per subscription** (Claude, Codex, Grok), each a separate widget in the picker | The owner wants each tile the size of one app icon, to place anywhere |
| D6 | **Visual design "B · Budget bars"** (§6). Designs A (rings) and C (verdict) were rejected. | The owner's choice |
| D7 | **Pace indicator:** compare % used with % of the window's time already passed | The owner wants to know whether usage is "on track" |
| D8 | **Pace colours:** green when used − elapsed ≤ 0; yellow when it's ≤ 15 points; red when it's > 15 points | Simple, and easy to read on a small tile |
| D9 | **No detail screen in the app.** The app is only a setup screen (Gist ID). | The owner said "no app itself with more details" for now |
| D10 | **The tile has 2 pages; tap flips between them.** Page 1 = usage bars, page 2 = **exact clock time** each window resets. | Swipe stacks are unreliable on a 1×1 tile on many launchers. The owner said page 2 must always show the exact 5h and 7d reset times. |
| D11 | **Windows are generic.** A service may have 5h + 7d, **only 7d**, only 5h, or another length (Grok: e.g. 2h). All of them go through one function and one data shape (§4). | The owner asked for one central model that copes with whichever windows exist, and always shows a reset time when one is known |
| D12 | **At most 2 windows on a tile:** the shortest and the longest | Space. 5h + 7d is the normal case. |
| D14 | **Per-model limits (Opus, Sonnet, Fable, …) are out of scope for now.** Only the general 5h / 7d windows are shown. | The owner's decision |
| D15 | **Public GitHub repo `felipemalbergier/ai_usage_tracker`** (MIT). Anyone installs it by asking their AI coding tool to install it, or by running one command. It must be as easy and unintrusive as possible. | The owner's decision |
| D16 | **Transport stays a secret Gist in the *user's own* GitHub account.** No hosted relay for now. | "Users own their data." A hosted relay (Cloudflare Workers + D1, end-to-end encrypted, QR pairing) is the planned **future** option for users without GitHub. |
| D17 | **GitHub login order:** config `github_token` → env `AI_USAGE_GITHUB_TOKEN` → `gh auth token` (GitHub CLI) → prompt (only if interactive). The `gh` token is never written to disk. | Most AI-tool users already have `gh` signed in (its default scopes include `gist`), so there's nothing to paste |
| D18 | **One-line installers:** `install.sh` (Linux + macOS) and `install.ps1` (Windows). Per-user only, **no sudo/admin**, no edits to Claude Code/Codex settings, and `--uninstall` / `-Uninstall`. | Least intrusive. Windows support was requested by the owner. |
| D19 | **Timer, not tool hooks** (for now) | It doesn't touch the user's Claude Code/Codex config. Hooks (Claude Code Stop hook, Codex `notify`) are a possible later optimisation. |
| D20 | **Collector stays Python 3, standard library only** (no Node port for now) | Python ships with macOS and Linux; Windows users install it with winget. One file, no dependencies. |
| D21 | **Pairing:** the collector prints `https://felipemalbergier.github.io/ai_usage_tracker/pair.html#<gistId>` (QR code if `qrencode` exists). The page (`docs/pair.html`, GitHub Pages) opens the app via `aiusage://pair?gist=<id>` / an Android intent link, or offers the APK download. The app also accepts a pasted ID or gist URL. | Camera apps open https links reliably; custom schemes they don't. The Gist ID sits after `#`, so it's never sent to any server. |
| D22 | **App distribution:** GitHub Releases. Pushing a `v*` tag builds `ai-usage-tiles.apk` (signed via repo secrets), so `releases/latest/download/ai-usage-tiles.apk` is a stable link. | Free and simple. Obtainium or F-Droid can come later. |
| D23 | **AI-assistant install instructions live in `AGENTS.md`** (`CLAUDE.md` imports it) | Claude Code, Codex and others read these files |
| D24 | **`AGENTS.md` is a phased checklist:** explain and consent → prerequisites (OS, Python, Claude Code/Codex present and signed in, GitHub account, `gh` with `gist` scope, optional qrencode) → install → verify → phone pairing → optional Grok → wrap-up → uninstall, plus a troubleshooting table. Rules: never handle secrets in chat, ask before installing extra software, no edits to Claude Code/Codex settings. | The owner wants the one prompt sent to the AI tool to check and help with everything discussed here |
| D25 | **`ai-usage-tiles --doctor`** checks Python, Claude login and API, Codex logs, Grok, GitHub login and `gist` scope, Gist freshness and the scheduler. Each problem gets a `fix:` line; exit code 1 if anything blocks. | Gives the AI assistant (and the user) a reliable self-test loop |
| D26 | **The user-facing install prompt** (in the README) tells the agent to fetch `AGENTS.md` from raw.githubusercontent.com and follow every phase | One paste, works in any agent that can fetch URLs and run commands |
| D27 | **One shared repo `felipemalbergier/ai_usage_tracker`** with two parts: Android tiles (this kit, at the repo root so the one-line install URLs stay short) and a Windows widget in `windows/` (design later). The old macOS status-bar code lives in `archive/macos-statusbar/`. | The owner's decision |
| D28 | **`--doctor` says "all good" only when Claude numbers are exact.** With a log estimate it says so and still exits 0. It also warns when the pairing page or APK release isn't online, and `--pair` then shows only the Gist ID. | In a real install, "all good" hid a missing Claude login, and the printed link was a 404 |
| D29 | **The Windows installer refuses to run inside a packaged app** (it checks whether a probe file in `%LOCALAPPDATA%` lands in `Packages\…\LocalCache`). | Task Scheduler can't see files redirected there, so the install would look fine and never run |
| D30 | **One install per user, at fixed paths, run one fixed way** (the table above; `TILES` in AGENTS.md). Re-running the installer updates in place. The collector holds a run lock, both installers remove any other schedule that runs it, and `--doctor` fails on duplicates. On Windows the config sits next to the script, so it's one folder. | AI assistants were starting extra copies instead of updating the existing one |
| D31 | **One tap flips the page and refreshes** (as in D10, now with visible feedback). No double tap. The footer shows "updating…", then how old the PC's upload is ("✓ data 3m old") or what went wrong, for 4 s. Before pairing, a tap opens the app. | The owner's decision; a double tap was tried in PR 8 and rejected. A tap gets the PC's newest upload, not a live reading. |
| D32 | **No big percentage on the tile.** An estimate shows as `~` before the window label (`~5h`). | The owner's decision |
| D34 | **No reset time on page 1.** Reset times are only on page 2, next to their window label. | The owner's decision: the line showed the soonest reset, so Claude's was the 5h one and Codex's the 7d one, and they didn't compare |
| D33 | **Debug builds are signed with the key in `android/debug.keystore`.** It's public, so anyone could sign an APK that Android accepts as an update to a debug install. It never signs a release: without the secret key (D22) the release workflow stops. | CI used a new random key per run, so every new build needed an uninstall, which lost the pairing |
| D35 | **OpenRouter tile = spending of one API key**, today and this month. Bars compare it with a monthly budget (the user's, else the key's own limit; today's bar uses an even daily share). With no limit the tile shows only the dollar amounts, on both pages, with no reset times. With a limit, page 2 shows dollars instead of reset times. | It's pay-as-you-go, so there are no 5h/7d windows. No budget, just numbers and no reset text, is the owner's choice (2026-12-22). |
| D36 | **The OpenRouter key is typed on the PC only** (`--openrouter`, hidden input) and lives in the config file. Spending in dollars does go to the Gist. | The repo is public and the key can spend money |
| D13 | **Brand colours:** Claude `#D97757`, Codex `#10A37F`, Grok `#E7E9EA`, OpenRouter `#94A3B8` | Each service name is drawn in its brand colour |

---

## 3. Architecture

```
 Linux PC                                     GitHub                 Android phone
┌──────────────────────────────────┐     ┌──────────────┐     ┌──────────────────────────┐
│ ai_usage_collector.py (every 5m) │     │ secret Gist   │     │ FetchWorker (every 15m)  │
│  claude(): OAuth usage API       │──▶ │  usage.json   │──▶ │  GET api.github.com/     │
│            └ fallback: logs      │PATCH│  (schema v2)  │ GET │      gists/{id}          │
│  codex():  ~/.codex/sessions     │     └──────────────┘     │  → SharedPreferences     │
│  grok():   grok.com (cookie)     │                           │  → Tiles.redrawAll()     │
└──────────────────────────────────┘                           │  3 tile providers, 1×1   │
                                                               └──────────────────────────┘
```

**Repo layout**
```
install.sh                        # Linux + macOS installer/uninstaller (curl | bash)
install.ps1                       # Windows installer/uninstaller (irm | iex)
AGENTS.md / CLAUDE.md             # phased install checklist for AI assistants (D24)
collector/ai_usage_collector.py   # all data sources + Gist upload + pairing; --setup/--pair/--print/--doctor
mod/ai-usage-tiles/                # Claude Code mod: saves real 5h/7d Claude numbers to ~/.claude/ai-usage-tiles-limits.json after each turn
docs/pair.html                    # GitHub Pages pairing page (opens app or offers APK)
android/                          # Gradle project (AGP 8.7.3, Kotlin 2.0.21, minSdk 26, targetSdk 35)
  app/src/main/java/com/aiusage/widget/
    Tiles.kt         # TileProvider base + Claude/Codex/Grok/OpenRouter providers + all drawing (both pages)
    FetchWorker.kt   # WorkManager: downloads the Gist, saves it, redraws tiles
    Store.kt         # SharedPreferences: gist id, last JSON, last error, page per tile
    MainActivity.kt  # setup screen; handles aiusage://pair?gist=<id>; accepts ID or gist URL
  app/src/main/res/layout/widget_tile.xml   # single ImageView; the tile is a drawn bitmap
  app/src/main/res/xml/tile_{claude,codex,grok,openrouter}.xml   # 1×1 widget metadata
  app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml  # adaptive icon (two bars + marker)
.github/workflows/build-apk.yml   # CI: debug APK + collector compile check on every push/PR
.github/workflows/release.yml     # tag v* → signed ai-usage-tiles.apk on GitHub Releases
tests/test_collector.py           # collector unit tests (python3 -m unittest discover -s tests)
windows/                          # Windows widget (placeholder, D27)
archive/macos-statusbar/          # old macOS menu-bar app + Claude Code status line (archived)
```

**Local files on the user's PC**

| | Linux / macOS | Windows |
|---|---|---|
| Collector | `~/.local/bin/ai-usage-tiles` | `%LOCALAPPDATA%\ai-usage-tiles\ai_usage_collector.py` |
| Config (mode 600: gist_id, optional token/Grok cookie) | `~/.config/ai-usage-tiles/config.json` | `%LOCALAPPDATA%\ai-usage-tiles\config.json` (moved there from `%USERPROFILE%\.config\…` on first run) |
| Scheduler | systemd user timer `ai-usage-tiles.timer`, launchd `com.aiusagetiles.collector`, or a cron line | Task Scheduler task "AI Usage Tiles" (runs `pythonw`, or `wscript` + `run-hidden.vbs` if pythonw is missing; never a console window. The collector starts `gh`/`schtasks` with `CREATE_NO_WINDOW` so they can't flash a console either) |

---

## 4. Data contract (schema v2)

This is the one central format. Every source is converted to it in the collector (`make_window` / `make_service`), and the app reads only this.

```json
{
  "version": 2,
  "updated": 1796824461,
  "services": [
    {
      "id": "claude", "name": "Claude", "source": "api",
      "windows": [
        {"id": "5h", "seconds": 18000,  "used_percent": 42.0, "resets_at": 1796839200, "estimate": false},
        {"id": "7d", "seconds": 604800, "used_percent": 18.0, "resets_at": 1797200000, "estimate": false}
      ]
    },
    {
      "id": "codex", "name": "Codex", "source": "logs",
      "windows": [
        {"id": "7d", "seconds": 604800, "used_percent": 44.0, "resets_at": 1796828060, "estimate": false}
      ]
    },
    {
      "id": "grok", "name": "Grok", "source": "web",
      "windows": [
        {"id": "2h", "seconds": 7200, "used_percent": 70.0, "resets_at": null, "estimate": false}
      ]
    }
  ],
  "errors": {"grok": "http_403"}
}
```

| Field | Meaning |
|---|---|
| `updated` | Epoch seconds when the PC collected the data. The tile shows "⚠ PC offline" when this is more than 3 h old. |
| `services[].id` | `claude` / `codex` / `grok` / `openrouter`. Each tile provider picks its own. A service is missing when it has no data. |
| `services[].source` | `api` (exact), `logs` (read from local files), `web` (grok.com) |
| `windows` | **1 or more**, sorted shortest first. Never assume 5h and 7d are both present. |
| `windows[].id` | Label made from `seconds`: `5h`, `7d`, `2h`, … |
| `used_percent` | 0–100, clamped. `null` for an OpenRouter window without a limit. |
| `spent_usd`, `limit_usd` | OpenRouter windows only: dollars spent, and the limit or budget (`null` if none). Window ids there are `1d`, `7d`, `mo` and `all` (lifetime limit, `seconds` 0). |
| `resets_at` | Epoch seconds, or **`null`** when unknown (rolling window, or no active window). The collector already zeroes windows whose reset has passed, and so does the app, because data can be up to 3 h old. |
| `estimate` | `true` when the number is a guess (Claude log fallback). Shown as `~` before the window label. |
| `errors` | Per-service short error code (`http_403`, `network`, `parse`, `file`, or the exception type). Full text stays in the PC log, so no local paths are uploaded. One failing source never blocks the others. |

**Rules both sides implement**
- elapsed % = `100 − (resets_at − now) / seconds × 100`. It's undefined when `resets_at` is null, and then no white line is drawn.
- Pace colour per D8. With no elapsed value: red at ≥85% used, yellow at ≥60%, otherwise green.
- When there are more than 2 windows, the tile keeps the shortest and the longest (D12).

---

## 5. Data sources: how each service is fed

### 5.1 Claude (Pro, via Claude Code), status: works
1. **Primary, exact:** `GET https://api.anthropic.com/api/oauth/usage`
   - Headers: `Authorization: Bearer <accessToken>`, `anthropic-beta: oauth-2025-04-20`.
   - The token is read from `~/.claude/.credentials.json` → `claudeAiOauth.accessToken` (Linux; macOS keeps it in the Keychain).
   - Response: `five_hour` and `seven_day`, each `{utilization: 0–100, resets_at: ISO-8601}`. **Either can be missing or null**, which is how a 7d-only result arrives. Per-model extras (`seven_day_opus`, `seven_day_sonnet`) are currently **ignored**.
   - **Undocumented** (it's what Claude Code's `/usage` calls), so it may change. On macOS, Claude Code keeps the login in the Keychain (service `Claude Code-credentials`); the collector reads it with `security` (macOS may ask permission once). On Windows it's the same file as on Linux. Several community tools rely on it (cship, burnrate, claude-usage crates).
   - The token expires. Claude Code refreshes it whenever it runs. The collector **does not** refresh it itself; it falls back instead. *Possible improvement:* refresh with `refreshToken` (endpoint not verified).
2. **Fallback, estimate:** parse `~/.claude/projects/**/*.jsonl` (assistant messages with `message.usage`, deduplicated by `message.id` + `requestId`), group them into 5h blocks the way ccusage does, and compare the current block with the largest past block (or `claude_5h_token_limit` in config). It gives a 5h window only, marked `estimate: true`. **Known weakness:** with little history it shows 100%.

### 5.2 Codex (ChatGPT plan, Codex CLI), status: works (parser tested on sample lines)
- Reads `~/.codex/sessions/**/rollout-*.jsonl` (also honours `$CODEX_HOME`) and takes the **latest** event that has `payload.rate_limits`.
- `rate_limits.primary` (usually 300 min) and `rate_limits.secondary` (usually 10080 min). **Either can be missing**, so 7d-only works.
- Fields: `used_percent`, `window_minutes`, and `resets_at` (epoch s) **or** the older `resets_in_seconds` (relative to the event timestamp). Both are handled.
- Only updates when Codex runs on the PC. Cloud tasks aren't seen until the CLI runs again.

### 5.3 Grok (app/website subscription), status: experimental, untested against the live site
- There's **no official usage API** for the consumer subscription. The xAI API (docs.x.ai) only covers API-key billing.
- grok.com's own UI calls the **undocumented** `POST https://grok.com/rest/rate-limits` with body `{"requestKind":"DEFAULT","modelName":"<model>"}`.
  - A community report shows the response as `{"windowSizeSeconds":7200,"remainingQueries":24,"totalQueries":25}`, sometimes with a wait-time field.
  - The collector reads `windowSizeSeconds`, `remainingQueries`/`totalQueries` (or `*Tokens`) and optional `waitTimeSeconds`.
- **Auth:** the user's logged-in browser **cookie**, set in `~/.config/ai-usage-tiles/config.json`:
  ```json
  { "grok_cookie": "<copy the full Cookie header from DevTools → Network on grok.com>",
    "grok_user_agent": "<the same browser's User-Agent>",
    "grok_models": ["grok-4"] }
  ```
- **Risks:**
  - Cloudflare may block non-browser requests (403).
  - The cookie expires.
  - Model names change.
  - Using it may go against grok.com's terms.
  - The window is **rolling**, so there's usually no fixed reset time (`resets_at: null`, and page 2 shows "rolling").
- xAI said in its FAQ that paid-user limits were moving to a "simpler, more flexible system" (June 2026), so the response shape may differ now.
- **More robust alternative (not built):** a small browser userscript/extension on grok.com that calls the endpoint from inside the logged-in page and POSTs the result to the collector or the Gist. It avoids Cloudflare and copying cookies.

### 5.4 OpenRouter (API key), status: tested against the documented response, not yet with a real key
- `GET https://openrouter.ai/api/v1/key` with `Authorization: Bearer <key>` ([docs](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key)). Works with a normal key.
- Fields used: `usage`, `usage_daily`, `usage_weekly`, `usage_monthly` (USD; UTC days, Monday weeks, UTC months), `limit`, `limit_reset` (`daily`/`weekly`/`monthly`/null), and `byok_usage*` when `include_byok_in_limit` is true.
- Not used: `GET /api/v1/credits` (account balance), which needs a management key.
- Config: `openrouter_key`, `openrouter_monthly_budget`. Budget rules are in the `openrouter()` docstring.

### 5.5 Adding a new service
1. Write `def newsvc(cfg)` returning `make_service(id, name, source, [make_window(...)...])`, or None.
2. Add it to `COLLECTORS`.
3. Android: add a `class NewTileProvider : TileProvider("id")`, an entry in `Tiles.PROVIDERS`/`NAMES`/`BRAND`, an `res/xml/tile_id.xml` and a `<receiver>` in the manifest.

---

## 6. Tile spec (design B · Budget bars)

A 1×1 home-screen widget, drawn as a 240×240 bitmap in an `ImageView` (`fitCenter`).
- **Background:** `#EB16161A`, corner radius 66.
- **Why a bitmap:** RemoteViews can't position the "time passed" marker freely before API 31.

**Page 1: usage** (default)
```
┌───────────────┐
│ Claude        │  name (brand colour)
│ 5h ▓▓▓░┃░░░░  │  label (~5h if estimate) · bar fill = used %, colour = pace (D8); white line = % of time passed
│ 7d ▓▓▓▓┃░░░   │  second bar only if a second window exists
│               │  empty · "⚠ PC offline" if stale · tap status for a moment (D31)
└───────────────┘
```
With only one window (e.g. 7d only), a single, taller bar sits centred.

**Page 2: reset times** (tap to flip, tap again to go back)
```
┌───────────────┐
│ Claude      ↻ │
│ 5h      15:10 │  exact local clock time (12/24h follows phone setting);
│       in 2h 24m│  "Thu 09:00" when it's not today
│ 7d  Thu 09:00 │
│       in 3d 1h │  "rolling / no fixed reset" when resets_at is null; "not started" when unused
└───────────────┘
```

**Placeholders:** "Open app / to set up" (no Gist ID yet), "No data / yet", "⚠ can't / read usage" (the service has an entry in `errors` and no windows).

**Interaction:**
- Tap flips the page at once and refreshes, with a short status in the footer (D31).
- The page is stored per widget instance (`page_<appWidgetId>`).
- Automatic refresh runs every 15 min.

---

## 7. Setup and build

**End user** (full text in README.md / AGENTS.md)
1. Ask their AI assistant "Install https://github.com/felipemalbergier/ai_usage_tracker", or run the one-liner (`install.sh` / `install.ps1`).
2. If there's no GitHub login, run `gh auth login` (or make a gist-only token). The installer re-runs setup.
3. Open the printed pairing link on the phone. It installs the APK and pairs.
4. Add the tiles from the widget picker.

**Maintainer (owner), once before going public**
1. ~~Replace `OWNER`~~ Done: links point at `felipemalbergier/ai_usage_tracker`.
2. Enable GitHub Pages: branch `main`, folder `/docs`.
3. Create a signing key (`keytool -genkeypair -v -keystore release.jks -alias aiusage -keyalg RSA -keysize 2048 -validity 10000`) and add repo secrets `ANDROID_KEYSTORE_BASE64` (`base64 -w0 release.jks`), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`. **Keep the keystore safe.** Losing it means users must uninstall to update.
4. `git tag v1.0.0 && git push --tags` to publish the APK.

## 8. Status and what to do next

**Verified**
- The collector runs on Python 3, standard library only.
- Claude log parsing was checked against real Claude Code logs.
- Codex parsing was checked against sample lines, including 5h+7d, 7d-only, `resets_at` and `resets_in_seconds`.
- Grok response mapping was checked against a mocked response.

**Also verified:** `install.sh` install/uninstall on Linux without systemd or cron; setup, pairing and the "no login" and "GitHub refused" messages.

**Verified on a real Windows 11 PC (2026-12-12):** `install.ps1` and the hidden scheduled task (Python 3.12); the Claude usage endpoint with a Pro account (same 5h and 7d numbers as the Claude app); rate limits from Codex CLI 0.163 logs.

**Not verified yet (highest priority)**
1. **The Android app on a device.** GitHub Actions builds the debug APK. Still to test: placing tiles, flipping pages, refreshing, no Gist ID, stale data.
2. Grok endpoint against the live site (Cloudflare, cookie, current response shape, model names).
3. `install.sh` on macOS (launchd + Keychain) and with systemd.
4. Pairing page → `intent://` link → app on a real Android phone. Camera QR scan.
5. Release workflow with signing secrets.

**Open questions for the owner**
- Later: hosted relay (D16) for users without GitHub, and tool hooks instead of a timer (D19).
- Grok: accept the cookie approach, or build the userscript alternative?

**Known limitations**
- Only usage from PCs running the collector counts. Claude Code on the web and Codex cloud tasks show up late or not at all.
- Anyone with the Gist ID can read the percentages; nothing else is stored there.
- The GitHub API allows 60 unauthenticated reads per hour per IP. The phone uses about 4 per hour.
