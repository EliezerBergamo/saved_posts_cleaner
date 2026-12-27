param(
    [switch]$SkipJitter,
    [int]$MaxJitterSeconds = 900, # 0 to 15 min after logon
    [int]$CooldownHours = 6,
    [int]$Limit = 20,
    [string]$Order = "desc",
    [double]$MinDelay = 8.0,
    [double]$MaxDelay = 18.0
)

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectDir "data\logs"
$BackupDir = Join-Path $ProjectDir "data\backups"

New-Item -ItemType Directory -Force -Path $LogDir, $BackupDir | Out-Null
Set-Location $ProjectDir

# Cooldown check: exit silently if a run finished within the last 6 hours
$lastRunFile = Join-Path $LogDir ".last_run"
if (-not $SkipJitter -and (Test-Path $lastRunFile)) {
    $lastRun = Get-Date (Get-Content $lastRunFile -Raw).Trim()
    $elapsedHours = ((Get-Date) - $lastRun).TotalHours
    if ($elapsedHours -lt $CooldownHours) {
        exit 0
    }
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logFile = Join-Path $LogDir "cleanup_$stamp.log"

"=== Start: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -FilePath $logFile -Encoding utf8

if (-not $SkipJitter -and $MaxJitterSeconds -gt 0) {
    $jitter = Get-Random -Minimum 0 -Maximum ($MaxJitterSeconds + 1)
    "Startup jitter: sleeping ${jitter}s to avoid fixed-clock runs." | Out-File -FilePath $logFile -Append -Encoding utf8
    Start-Sleep -Seconds $jitter
}

# Online SQLite snapshot before batch execution
$backupStamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupFile = Join-Path $BackupDir "ig_saves_$backupStamp.db"
uv run python -c "import sqlite3, sys; src=sqlite3.connect('data/ig_saves.db'); dst=sqlite3.connect(sys.argv[1]); src.backup(dst); dst.close(); src.close()" "$backupFile" *>> $logFile

# Conservative batch with wider delays to reduce HTTP rate-limit failures
uv run python -c "from src.browser_worker import run_batch; run_batch(limit=$Limit, order='$Order', min_delay=$MinDelay, max_delay=$MaxDelay)" *>> $logFile

# Leak audit and final stats
uv run python -m scripts.check_leaks *>> $logFile
uv run python main.py stats *>> $logFile

# Record completion timestamp for the 6-hour cooldown
Get-Date -Format "o" | Out-File -FilePath $lastRunFile -Encoding utf8

"=== End: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -FilePath $logFile -Append -Encoding utf8