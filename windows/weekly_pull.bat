@echo off
rem Runs scripts\simplefin_pull.py and appends the output to logs\pull_log.txt.
rem Windows Task Scheduler runs this once a week (see README or the schtasks command).
cd /d "%~dp0.."
if not exist logs mkdir logs
echo ==== %DATE% %TIME% ==== >> logs\pull_log.txt
py scripts\simplefin_pull.py >> logs\pull_log.txt 2>&1
echo Exit code: %ERRORLEVEL% >> logs\pull_log.txt
