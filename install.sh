#!/usr/bin/env bash
# AI Usage Tiles - PC side installer (Linux + macOS).
#
#   curl -fsSL https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.sh | bash -s -- --uninstall
#
# What it does (nothing else):
#   - copies one Python script to ~/.local/bin/ai-usage-tiles
#   - adds a per-user timer (systemd on Linux, launchd on macOS, cron as fallback) that runs it every 5 min
#   - runs setup once: finds your GitHub login, creates a secret Gist, shows the phone pairing code
#   - adds a Claude Code mod (~/.claude/ai-usage-tiles-mod, named in CLAUDE_CODE_PLUGIN_DIRS in
#     ~/.claude/settings.json) that saves your real Claude 5h/weekly usage after each turn
# No sudo, no system packages, no changes to Codex settings.
set -euo pipefail

REPO="${AI_USAGE_REPO:-felipemalbergier/ai_usage_tracker}"
BRANCH="${AI_USAGE_BRANCH:-main}"
BIN="$HOME/.local/bin/ai-usage-tiles"
CONF_DIR="$HOME/.config/ai-usage-tiles"
LABEL="com.aiusagetiles.collector"
OS="$(uname -s)"

say() { printf '\033[1m%s\033[0m\n' "$*"; }

# Remove every schedule that runs the collector, so a re-install never leaves two
remove_schedules() {
  if [ "$OS" = "Darwin" ]; then
    launchctl unload "$HOME/Library/LaunchAgents/$LABEL.plist" 2>/dev/null || true
    rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
  elif command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now ai-usage-tiles.timer 2>/dev/null || true
    rm -f "$HOME/.config/systemd/user/ai-usage-tiles."{service,timer}
    systemctl --user daemon-reload 2>/dev/null || true
  fi
  if command -v crontab >/dev/null 2>&1 && crontab -l 2>/dev/null | grep -q ai-usage-tiles; then
    crontab -l 2>/dev/null | grep -v ai-usage-tiles | crontab -
  fi
}

uninstall() {
  remove_schedules
  if [ -f "$BIN" ] && command -v python3 >/dev/null 2>&1; then python3 "$BIN" --uninstall-claude-mod || true; fi
  rm -f "$BIN"
  rm -rf "$CONF_DIR"
  say "Uninstalled. Your Gist is still on GitHub; delete it at https://gist.github.com if you want."
}

if [ "${1:-}" = "--uninstall" ]; then uninstall; exit 0; fi

command -v python3 >/dev/null 2>&1 || { echo "python3 is required." >&2; exit 1; }

# 1. Install the collector (from this checkout if present, else from GitHub)
mkdir -p "$(dirname "$BIN")"
# Only a real file on disk counts as a checkout: under `curl | bash` there is none (don't pick up the cwd).
HERE=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
if [ -n "$HERE" ] && [ -f "$HERE/collector/ai_usage_collector.py" ]; then
  cp "$HERE/collector/ai_usage_collector.py" "$BIN"
else
  curl -fsSL "https://raw.githubusercontent.com/$REPO/$BRANCH/collector/ai_usage_collector.py" -o "$BIN"
fi
# Point the pairing link at this repo's GitHub Pages site
OWNER_NAME="${REPO%%/*}"; REPO_NAME="${REPO##*/}"
sed -i.bak "s#https://felipemalbergier.github.io/ai_usage_tracker/pair.html#https://$OWNER_NAME.github.io/$REPO_NAME/pair.html#" "$BIN" && rm -f "$BIN.bak"
chmod 755 "$BIN"
say "Installed $BIN"

# 2. Run every 5 minutes, with exactly one scheduler: drop the old ones first
remove_schedules
PY="$(command -v python3)"

# Claude Code mod: saves your real 5h/weekly Claude numbers after each Claude Code turn
# (terminal, desktop app, claude -p, Remote Control), so they stay right after the login expires.
if [ -d "$HOME/.claude" ]; then
  if [ -n "$HERE" ] && [ -d "$HERE/mod/ai-usage-tiles" ]; then
    MOD_SRC="$HERE/mod/ai-usage-tiles"
  else
    MOD_SRC="$(mktemp -d)"
    for f in .claude-plugin/plugin.json hooks/hooks.json hooks/register.ts; do
      mkdir -p "$MOD_SRC/$(dirname "$f")"
      curl -fsSL "https://raw.githubusercontent.com/$REPO/$BRANCH/mod/ai-usage-tiles/$f" -o "$MOD_SRC/$f"
    done
  fi
  "$PY" "$BIN" --install-claude-mod "$MOD_SRC" || say "Couldn't add the Claude Code mod (optional)"
  case "$MOD_SRC" in "$HERE"/*) ;; *) rm -rf "$MOD_SRC" ;; esac
fi
if [ "$OS" = "Darwin" ]; then
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  mkdir -p "$(dirname "$PLIST")"
  cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$BIN</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>StartInterval</key><integer>300</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardErrorPath</key><string>$CONF_DIR/collector.log</string>
</dict></plist>
PL
  mkdir -p "$CONF_DIR"
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load "$PLIST"
  say "Scheduled with launchd (every 5 min)"
elif command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/ai-usage-tiles.service" <<UNIT
[Unit]
Description=AI Usage Tiles: upload Claude/Codex/Grok usage to your Gist

[Service]
Type=oneshot
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$PY $BIN
UNIT
  cat > "$UNIT_DIR/ai-usage-tiles.timer" <<UNIT
[Unit]
Description=Run AI Usage Tiles every 5 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target
UNIT
  systemctl --user daemon-reload
  systemctl --user enable --now ai-usage-tiles.timer >/dev/null
  say "Scheduled with systemd (every 5 min, while you're logged in)"
elif command -v crontab >/dev/null 2>&1; then
  ( crontab -l 2>/dev/null | grep -v ai-usage-tiles || true; echo "*/5 * * * * $PY $BIN >/dev/null 2>&1" ) | crontab -
  say "Scheduled with cron (every 5 min)"
else
  say "No systemd, launchd or cron found: run 'ai-usage-tiles' every 5 min some other way."
fi

# 3. First run: GitHub login, Gist, pairing code
SETUP_OK=1
if [ -r /dev/tty ] && [ -t 1 ]; then
  "$PY" "$BIN" --setup </dev/tty || SETUP_OK=0
else
  "$PY" "$BIN" --setup </dev/null || SETUP_OK=0   # non-interactive (e.g. run by an AI agent)
fi
echo
if [ "$SETUP_OK" = 1 ]; then
  say "Done. Check everything: ai-usage-tiles --doctor    Pairing code again: ai-usage-tiles --pair"
else
  say "Installed, but setup isn't finished: fix the message above, then run: ai-usage-tiles --setup"
fi
say "Uninstall: curl -fsSL https://raw.githubusercontent.com/$REPO/$BRANCH/install.sh | bash -s -- --uninstall"
