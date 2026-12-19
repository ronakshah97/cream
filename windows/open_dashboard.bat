@echo off
rem Opens the dashboard in your default browser. If the server isn't running yet, this starts it
rem hidden in the background (no window). It keeps running until you sign out or run stop_dashboard.bat.
cd /d "%~dp0.."
where pyw >nul 2>nul && (start "" pyw scripts\serve_dashboard.py) || (start "Dashboard server" /min py scripts\serve_dashboard.py)
