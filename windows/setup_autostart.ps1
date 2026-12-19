# One-time setup for the dashboard. Run it with setup_autostart.bat (double-click). Safe to run again.
#  1. Stops any dashboard server that is already running (so the updated one takes over).
#  2. Puts a shortcut in your Startup folder that starts the server hidden every time you sign in.
#  3. Adds "127.0.0.1  cream" to the Windows hosts file (asks for admin once) so
#     http://cream:8765 works in any browser on this computer. Nothing else can reach it.
#  4. Starts the server now and checks that it answers.
#  5. Checks that the weekly SimpleFIN pull is scheduled, schedules it (Sundays 9 AM) if not, and
#     points it at windows\weekly_pull.bat if it runs an older copy.
$ErrorActionPreference = 'Stop'
$dir = Split-Path $PSScriptRoot -Parent  # the dashboard folder, one up from windows
$server = Join-Path $dir 'scripts\serve_dashboard.py'
$pullBat = Join-Path $PSScriptRoot 'weekly_pull.bat'
$name = 'cream'
$port = 8765

function Step($t) { Write-Host ''; Write-Host "== $t" -ForegroundColor Cyan }

# Python without a console window: pyw (the Python launcher) or pythonw.
$pyw = (Get-Command pyw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) { $pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source }
if (-not $pyw) { Write-Host 'Could not find pyw.exe or pythonw.exe. Is Python installed with the py launcher?' -ForegroundColor Red; exit 1 }

Step 'Stopping any running dashboard server'
$old = Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^(py|pyw|python|pythonw)\.exe$' -and $_.CommandLine -like '*serve_dashboard.py*' }
if ($old) { $old | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Sleep -Seconds 1; Write-Host 'Stopped the old one.' }
else { Write-Host 'None was running.' }

Step 'Starting the server at every login'
$startup = [Environment]::GetFolderPath('Startup')
$lnkPath = Join-Path $startup 'Financial dashboard server.lnk'
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($lnkPath)
$lnk.TargetPath = $pyw
$lnk.Arguments = '"' + $server + '" --no-browser'
$lnk.WorkingDirectory = $dir
$lnk.WindowStyle = 7
$lnk.Description = 'Runs the spending dashboard in the background (no window).'
$lnk.Save()
Write-Host "Added: $lnkPath"

Step "Adding the address http://${name}:$port"
$hosts = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$has = Select-String -Path $hosts -Pattern "^\s*127\.0\.0\.1\s+$name(\s|$)" -Quiet
if ($has) { Write-Host 'Already in the hosts file.' }
else {
  Write-Host 'Windows will ask for admin permission to add one line to the hosts file.'
  $cmd = "Add-Content -Path '$hosts' -Value ([Environment]::NewLine + '127.0.0.1`t$name') -Encoding ASCII; ipconfig /flushdns | Out-Null"
  $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($cmd))
  try {
    Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-EncodedCommand', $enc
  } catch { Write-Host 'Admin permission was declined, so the hosts file was not changed.' -ForegroundColor Yellow }
  if (Select-String -Path $hosts -Pattern "^\s*127\.0\.0\.1\s+$name(\s|$)" -Quiet) { Write-Host 'Added.' }
  else { Write-Host "Not added. The dashboard still works at http://127.0.0.1:$port" -ForegroundColor Yellow }
}

Step 'Starting the server now'
Start-Process -FilePath $pyw -ArgumentList ('"' + $server + '"'), '--no-browser' -WorkingDirectory $dir
$ok = $null
foreach ($i in 1..10) {
  Start-Sleep -Milliseconds 500
  try { $ok = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/ping" -TimeoutSec 2 -ErrorAction Stop; break } catch {}
}
if ($ok -and $ok.ok) {
  if ($ok.name) { Write-Host "Running. Open http://${name}:$port/ and bookmark it." -ForegroundColor Green }
  else { Write-Host "Running at http://127.0.0.1:$port/ (the cream name is not set up yet)." -ForegroundColor Green }
} else { Write-Host 'The server did not answer. See logs\server_log.txt.' -ForegroundColor Red }

Step 'Checking the weekly SimpleFIN pull'
$tasks = Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { ($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -match 'weekly_pull' }
if ($tasks) {
  foreach ($t in $tasks) {
    # If the dashboard folder or its layout moved, point the task at the current weekly_pull.bat.
    if (-not (($t.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -match [regex]::Escape($pullBat))) {
      $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument ('/c "' + $pullBat + '"') -WorkingDirectory $dir
      try {
        Set-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -Action $action -ErrorAction Stop | Out-Null
        Write-Host "Updated '$($t.TaskName)' to run $pullBat"
      } catch { Write-Host "Could not update '$($t.TaskName)': $($_.Exception.Message)" -ForegroundColor Red; continue }
    }
    $info = $t | Get-ScheduledTaskInfo
    Write-Host "Scheduled: '$($t.TaskName)'  next run $($info.NextRunTime)  last run $($info.LastRunTime)  last result $($info.LastTaskResult)" -ForegroundColor Green
  }
} else {
  $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument ('/c "' + $pullBat + '"') -WorkingDirectory $dir
  $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 9am
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  try {
    Register-ScheduledTask -TaskName 'Financials weekly pull' -Action $action -Trigger $trigger -Settings $settings -Description 'Runs weekly_pull.bat (SimpleFIN pull into data\data.js).' | Out-Null
    $info = Get-ScheduledTaskInfo -TaskName 'Financials weekly pull'
    Write-Host "It was not scheduled. Added 'Financials weekly pull': Sundays 9 AM (or at next sign-in if the PC was off). Next run $($info.NextRunTime)" -ForegroundColor Green
  } catch { Write-Host "Could not schedule the weekly pull: $($_.Exception.Message)" -ForegroundColor Red }
}

Write-Host ''
Write-Host 'All done.'
