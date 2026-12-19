@echo off
rem One-time setup: start the dashboard server hidden at every login, add the http://myfinancials:8765 address,
rem and check the weekly SimpleFIN pull task. Safe to run again.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_autostart.ps1"
pause
