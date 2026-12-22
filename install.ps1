# AI Usage Tiles - PC side installer for Windows (PowerShell 5.1+).
#
#   irm https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/felipemalbergier/ai_usage_tracker/main/install.ps1))) -Uninstall
#
# What it does (nothing else):
#   - copies one Python script to %LOCALAPPDATA%\ai-usage-tiles
#   - adds a per-user Task Scheduler task that runs it every 5 min, hidden (no console window)
#   - runs setup once: finds your GitHub login, creates a secret Gist, shows the phone pairing link
#   - adds a Claude Code mod (~/.claude/ai-usage-tiles-mod, named in CLAUDE_CODE_PLUGIN_DIRS in
#     ~/.claude/settings.json) that saves your real Claude 5h/weekly usage after each turn
# No admin rights, no changes to Codex settings.
param([switch]$Uninstall)
$prevEAP = $ErrorActionPreference
$ErrorActionPreference = 'Stop'
try {

$Repo   = if ($env:AI_USAGE_REPO) { $env:AI_USAGE_REPO } else { 'felipemalbergier/ai_usage_tracker' }
$Branch = if ($env:AI_USAGE_BRANCH) { $env:AI_USAGE_BRANCH } else { 'main' }
$Dir    = Join-Path $env:LOCALAPPDATA 'ai-usage-tiles'
$Script = Join-Path $Dir 'ai_usage_collector.py'
$Task   = 'AI Usage Tiles'
$Conf   = Join-Path $HOME '.config\ai-usage-tiles'   # old config place; the collector moves it into $Dir

function Say($m) { Write-Host $m -ForegroundColor Cyan }

# Every scheduled task that runs the collector, whatever its name (older or hand-made installs)
function Get-CollectorTasks {
    Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {
        (($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -join ' ') -match 'ai_usage_collector|ai-usage-tiles\\run-hidden'
    }
}

if ($Uninstall) {
    # Remove the Claude Code mod with the Python the task used (or any on PATH)
    $taskPy = (Get-CollectorTasks | Select-Object -First 1).Actions | Select-Object -First 1 -ExpandProperty Execute
    if (-not ($taskPy -and $taskPy -match 'pythonw?\.exe$' -and (Test-Path $taskPy))) {
        $taskPy = (Get-Command python -ErrorAction SilentlyContinue).Source
    }
    if ($taskPy -and (Test-Path $Script)) { & $taskPy $Script --uninstall-claude-mod }
    Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
    Get-CollectorTasks | ForEach-Object { Unregister-ScheduledTask -TaskName $_.TaskName -TaskPath $_.TaskPath -Confirm:$false }
    Remove-Item -Recurse -Force $Dir, $Conf -ErrorAction SilentlyContinue
    Say 'Uninstalled. Your Gist is still on GitHub; delete it at https://gist.github.com if you want.'
    return
}

# 1. Find a real Python (the Microsoft Store "python" alias is only a stub)
$py = $null; $pyw = $null
foreach ($cmd in 'py', 'python') {
    # @(...) keeps an array: in PowerShell 5.1 `if` unwraps @('-3') to a string, and splatting a string passes its characters
    $pre = @(if ($cmd -eq 'py') { '-3' })
    try {
        # No `| Select-Object -First 1` here: it stops the pipeline early and $LASTEXITCODE becomes -1
        $exe = @(& $cmd @pre -c 'import sys; print(sys.executable)' 2>$null)[0]
        if ($LASTEXITCODE -eq 0 -and $exe -and (Test-Path $exe.Trim())) { $py = $exe.Trim(); $pyCmd = "$cmd $pre".Trim(); break }
    } catch { }
}
if (-not $py) {
    Write-Host 'Python 3 is required. Install it with:  winget install Python.Python.3.12  then run this again.' -ForegroundColor Yellow
    return
}
$pyw = Join-Path (Split-Path $py) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $null }

# Inside a packaged app (e.g. an agent in the Claude desktop app), Windows silently redirects new files in
# %LOCALAPPDATA% to that app's private folder. Task Scheduler can't see them, so stop before installing there.
$probeDir = Join-Path $env:LOCALAPPDATA "ai-usage-tiles-probe-$PID"
New-Item -ItemType Directory -Force -Path $probeDir | Out-Null
try {
    $probe = Join-Path $probeDir 'probe.txt'
    'probe' | Set-Content $probe -Encoding ASCII
    $real = & $py -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' $probe
} finally { Remove-Item -Recurse -Force $probeDir -ErrorAction SilentlyContinue }
if ($real -like '*\AppData\Local\Packages\*\LocalCache\*') {
    Write-Host 'Not installed: this window runs inside an app that keeps its files private, so the background job could not find the script.' -ForegroundColor Yellow
    Write-Host 'Open PowerShell from the Start menu and run the same install command there.' -ForegroundColor Yellow
    return
}

# 2. Install the collector (from this checkout if present, else from GitHub)
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
$local = if ($PSScriptRoot) { Join-Path $PSScriptRoot 'collector\ai_usage_collector.py' } else { $null }
if ($local -and (Test-Path $local)) { Copy-Item $local $Script -Force }
else { Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/$Repo/$Branch/collector/ai_usage_collector.py" -OutFile $Script }
$owner, $name = $Repo.Split('/')
(Get-Content $Script -Raw) -replace 'https://felipemalbergier\.github\.io/ai_usage_tracker/pair\.html', "https://$owner.github.io/$name/pair.html" |
    Set-Content $Script -Encoding UTF8 -NoNewline
Say "Installed $Script"

# 2b. Claude Code mod: saves your real 5h/weekly Claude numbers after each Claude Code turn
# (terminal, desktop app, claude -p, Remote Control), so they stay right after the login expires.
if (Test-Path (Join-Path $HOME '.claude')) {
    $localMod = if ($PSScriptRoot) { Join-Path $PSScriptRoot 'mod\ai-usage-tiles' } else { $null }
    if ($localMod -and (Test-Path $localMod)) { $modSrc = $localMod }
    else {
        $modSrc = Join-Path $env:TEMP "ai-usage-tiles-mod-$PID"
        foreach ($f in '.claude-plugin/plugin.json', 'hooks/hooks.json', 'hooks/register.ts') {
            $out = Join-Path $modSrc $f
            New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
            Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/$Repo/$Branch/mod/ai-usage-tiles/$f" -OutFile $out
        }
    }
    & $py $Script --install-claude-mod $modSrc
    if ($modSrc -ne $localMod) { Remove-Item -Recurse -Force $modSrc -ErrorAction SilentlyContinue }
}

# 3. Run every 5 minutes, hidden, as the current user.
# Never point the task at python.exe: it opens a console window that flashes every 5 min.
# pythonw.exe has no console; if it's missing, a tiny wscript launcher starts python with window style 0 (hidden).
if ($pyw) {
    $action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$Script`""
} else {
    $Launcher = Join-Path $Dir 'run-hidden.vbs'
    "CreateObject(""WScript.Shell"").Run """"""$py"""" """"$Script"""""", 0, True" | Set-Content $Launcher -Encoding ASCII
    $action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\wscript.exe') -Argument "//B //Nologo `"$Launcher`""
}
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Uploads Claude/Codex/Grok usage numbers to your secret Gist for the AI Usage Tiles phone widget' -Force | Out-Null
Say 'Scheduled with Task Scheduler (every 5 min, hidden: no window will pop up)'
# Keep exactly one: remove any other task that runs the collector
Get-CollectorTasks | Where-Object { -not ($_.TaskName -eq $Task -and $_.TaskPath -eq '\') } | ForEach-Object {
    Unregister-ScheduledTask -TaskName $_.TaskName -TaskPath $_.TaskPath -Confirm:$false
    Say "Removed a duplicate task: $($_.TaskPath)$($_.TaskName)"
}

# 4. First run: GitHub login, Gist, pairing link
# PowerShell 5.1 turns a native command's stderr into a terminating error under 'Stop'
$ErrorActionPreference = 'Continue'
& $py $Script --setup
$setupOk = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = 'Stop'
Write-Host ''
if ($setupOk) { Say 'Done.' }
else { Write-Host "Installed, but setup isn't finished: fix the message above, then run:  $pyCmd `"$Script`" --setup" -ForegroundColor Yellow }
Say "Check everything:  $pyCmd `"$Script`" --doctor"
Say "Show the pairing link again:  $pyCmd `"$Script`" --pair"
if ($local -and (Test-Path $local)) { Say "Uninstall:  powershell -ExecutionPolicy Bypass -File '$PSCommandPath' -Uninstall" }
else { Say "Uninstall:  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/$Repo/$Branch/install.ps1))) -Uninstall" }
} finally { $ErrorActionPreference = $prevEAP }  # leave the user's shell as it was
