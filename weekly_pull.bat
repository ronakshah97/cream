@echo off
rem Runs simplefin_pull.py and appends the output to pull_log.txt in this folder.
rem Windows Task Scheduler runs this once a week (see README or the schtasks command).
cd /d "%~dp0"
echo ==== %DATE% %TIME% ==== >> pull_log.txt
py simplefin_pull.py >> pull_log.txt 2>&1
echo Exit code: %ERRORLEVEL% >> pull_log.txt
