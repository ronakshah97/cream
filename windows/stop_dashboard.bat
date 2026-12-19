@echo off
rem Stops the background dashboard server (for example after updating serve_dashboard.py).
rem Start it again with open_dashboard.bat, or sign out and back in.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^(py|pyw|python|pythonw)\.exe$' -and $_.CommandLine -like '*serve_dashboard.py*' }; if ($p) { $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; 'Dashboard server stopped.' } else { 'The dashboard server was not running.' }"
pause
