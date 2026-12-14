# Copies the VPS's newest nightly backup (server/deploy/backup.sh) to this PC, keeping the newest 3 here too:
# a second place for them, should the VPS be lost. Over Tailscale with the PC's SSH key; run daily by Task Scheduler
# ("Natro backups", see private/DEVELOPMENT.md), or by hand:
#   powershell -ExecutionPolicy Bypass -File scripts\pull-backups.ps1
# The backups are age-encrypted; %LOCALAPPDATA%\Natro\backup-key.txt reads them (scripts/restore-backup.py).
param(
    [string]$Server = "natro@natro-vps",
    [string]$Into = (Join-Path $env:LOCALAPPDATA "Natro\backups"),
    [int]$Keep = 3
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force $Into | Out-Null
$newest = (ssh -o BatchMode=yes -o ConnectTimeout=20 $Server 'ls -1t backups/natro-*.tar.gz* | head -1').Trim()
if (-not $newest) { throw "No backup on $Server." }
$name = Split-Path $newest -Leaf
$target = Join-Path $Into $name
if (-not (Test-Path $target)) {
    scp -q -o BatchMode=yes "${Server}:$newest" "$target.part"
    if ($LASTEXITCODE -ne 0) { throw "scp failed ($LASTEXITCODE)." }
    Move-Item -Force "$target.part" $target
}
Get-ChildItem $Into -Filter "natro-*.tar.gz*" | Where-Object { $_.Name -notlike "*.part" } |
    Sort-Object LastWriteTime -Descending | Select-Object -Skip $Keep | Remove-Item -Force
Write-Output "Newest backup here: $target"
