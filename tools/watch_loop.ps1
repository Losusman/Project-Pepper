# Persistent watcher for a corpus run.
#
# `run_watch.py` prints ONE status line and exits 0 while the run lives, 1 once it is
# over. That is the right shape for a probe and the wrong shape for a person watching a
# forty-minute run, so this loops it.
#
# -Console ALSO prints to the window. Without it the watcher only appends to
# output/watch.log, which is fine for a machine and useless to a person: a watcher nobody
# can see is indistinguishable from one that was never started.
#
# It stops itself when run_watch reports the run is finished, so it cannot outlive the
# thing it is watching and sit there reporting a dead run's last known state forever.
#
# -Every SECONDS sets the cadence. It was hardcoded at 45, which is right for watching a
# forty-minute run and wrong for a twelve-hour one: 960 status lines saying the same thing
# is a log nobody reads, and a watcher nobody reads is the same as no watcher.
param([switch]$Console, [int]$Every = 45)

Set-Location "C:\Users\losus\OneDrive\Documents\Project Pepper"
if ($Console) {
    Write-Host ("Pepper run watcher - one line every {0}s, stops when the run ends." -f $Every) -ForegroundColor Cyan
    Write-Host ""
}
while ($true) {
    $line = & py tools\run_watch.py 2>&1 | Out-String
    $code = $LASTEXITCODE
    $stamp = Get-Date -Format "HH:mm:ss"
    $entry = "[{0}] {1}" -f $stamp, $line.Trim()
    $entry | Add-Content -Path output\watch.log -Encoding utf8
    if ($Console) { Write-Host $entry }
    if ($code -ne 0) {
        $done = "[{0}] watcher stopping - run is over" -f (Get-Date -Format "HH:mm:ss")
        $done | Add-Content -Path output\watch.log -Encoding utf8
        if ($Console) {
            Write-Host ""
            Write-Host $done -ForegroundColor Yellow
            Write-Host "Press any key to close..."
            $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
        }
        break
    }
    Start-Sleep -Seconds $Every
}
