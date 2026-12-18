# Money in, money out: a local spending and income dashboard

Everything runs on your own computer. `index.html` opens straight from the folder (double-click it), with no server and no install. Your data never leaves your browser.

## Files

- `index.html`: the dashboard. Shows sample data until you add your own.
- `simplefin_pull.py`: optional. Pulls read-only transactions from SimpleFIN Bridge into `data.js`. Python 3, standard library only.
- `serve_dashboard.py` and the `.bat` files: optional. Run the dashboard in the background at http://cream:8765/ (see the last section).
- `balances.html`: account balances page.
- Your data files (`data.js`, `balances.js`, `rules.js`, `.simplefin_access` and logs) are created as you use it and are not in the repo. See "Files the dashboard creates" below.

## Setting up from a fresh copy of this repo

This repo holds only the code. Your financial data and your SimpleFIN access never go into it: `.gitignore` keeps them out.

1. Install Python 3 for Windows from python.org (tick "Add python.exe to PATH"). Nothing else is needed.
2. Clone the repo, or download it as a ZIP and unzip it into a folder such as `Documents\projects\financials`.
3. Get your data in, using Route 1 (CSV) or Route 2 (SimpleFIN) below. For SimpleFIN on Windows, run `py simplefin_pull.py --setup-token YOUR_TOKEN --days 365` in that folder.
4. Optional: double-click `setup_autostart.bat` to run the dashboard in the background at http://cream:8765/ (see the last section).
5. Open the dashboard. Until there is data it shows sample numbers, and with no `rules.js` it starts with no custom rules.

### Files the dashboard creates (not in the repo)

These appear in the folder as you use it. They hold personal information, so they are listed in `.gitignore` and should never be committed.

| File | Created by | What it holds |
| --- | --- | --- |
| `.simplefin_access` | `simplefin_pull.py`, first run with `--setup-token` | Your SimpleFIN access URL. Anyone with it can read your transactions. |
| `data.js` | `simplefin_pull.py`, every run | Your accounts and transactions. |
| `balances.js` | `simplefin_pull.py`, every run | One balance snapshot per day. |
| `rules.js` | The dashboard, when you click Save rules (or automatically when it runs through the server) | Your category rules and one-off transaction sorts. |
| `pull_log.txt` | `weekly_pull.bat` (the scheduled weekly pull) | Output of each scheduled pull. |
| `server_log.txt` | `serve_dashboard.py` when running hidden | Server problems, if any. |

Back up `rules.js` somewhere private if you want to keep your rules when moving to a new computer. The rest can be rebuilt by running the pull again.

## Route 1: CSV downloads (free, nothing to sign up for)

1. Sign in to each bank yourself and download transactions as CSV:
   - Chase: open the account, then Download account activity, choose CSV and a date range.
   - Capital One card: open the card, Statements and documents, Download transactions, CSV.
   - Capital One 360: open the account's transactions, Download, CSV.
   - PNC: open the account, Download transactions, CSV. PNC may limit each download to about 90 days, so take a few and drop them all in.
2. Name each file after the account, for example `Chase checking.csv`, `Capital One Venture.csv`, `PNC savings.csv`.
3. Open `index.html` and drop the files on it. Overlapping files are fine; repeats are counted once.
4. Repeat monthly. The page remembers what you added.

## Route 2: SimpleFIN Bridge (recommended for automatic, read-only updates)

SimpleFIN Bridge costs $1.50 a month or $15 a year. You sign in to your banks on SimpleFIN's site, not here, and it hands you a token that can only read data. It refreshes about once a day; each request covers up to 90 days.

1. Make an account at SimpleFIN Bridge and subscribe.
2. In Bridge, add Chase, Capital One and PNC. Search for each; if one isn't listed or won't connect, use CSV downloads for that one. Both routes mix fine in the dashboard.
3. In Bridge, create a new app connection and copy the setup token.
4. In this folder, run once: `python3 simplefin_pull.py --setup-token YOUR_TOKEN --days 365`
5. Open `index.html`. To refresh later, run `python3 simplefin_pull.py` (one request; keep it to a few runs a day).
6. Optional: on Windows, schedule it weekly (see "Weekly automatic pulls" below). On Mac or Linux, use cron, for example `0 7 * * 0 cd /path/to/folder && python3 simplefin_pull.py`.

To cut off access at any time, delete the app connection in SimpleFIN Bridge and delete `.simplefin_access`.

## Tuning

- Categories come from the bank's own category column where there is one, and from keywords in the description otherwise. Edit the `CATS` list near the top of the first script in `index.html` to change keywords.
- Transfers between your own accounts (card payments, savings transfers) are left out of income and spending.
- If a card shows purchases as money coming in, press Flip next to that account.

## Weekly automatic pulls (Windows)

Once SimpleFIN is set up (Route 2, steps 1 to 4), Windows can fetch new transactions for you every week.

**How it works.** `weekly_pull.bat` runs `py simplefin_pull.py` from this folder and appends the date, the script's output and its exit code to `pull_log.txt`. Each run fetches the last 45 days and merges them into `data.js` (repeats are counted once), and adds today's balances to `balances.js`. A weekly run is plenty: every pull overlaps the last one by more than a month, and banks only give SimpleFIN about 90 days of history anyway, so a missed week or two loses nothing.

**Easiest setup.** Double-click `setup_autostart.bat` (see the next section). Among other things it checks for a scheduled task that runs `weekly_pull.bat`, and if there isn't one it adds **Financials weekly pull**: Sundays at 9 AM. It is set to run as soon as possible after a missed start, so if the PC was off or asleep on Sunday morning it runs at the next sign-in. It also runs on battery.

**Setting it up by hand.** Open Command Prompt (not PowerShell, which handles the quotes differently) in this folder and run:

```bat
schtasks /Create /TN "Financials weekly pull" /SC WEEKLY /D SUN /ST 09:00 /TR "\"%CD%\weekly_pull.bat\""
```

`schtasks` can't set the "run after a missed start" option. To turn it on, open Task Scheduler, open the task's Properties, and on the Settings tab tick "Run task as soon as possible after a scheduled start is missed". (Or just use `setup_autostart.bat`, which sets it for you.)

**Checking on it.**

- See when it last ran and runs next: `schtasks /Query /TN "Financials weekly pull" /V /FO LIST`
- Run it now: `schtasks /Run /TN "Financials weekly pull"`
- Read what happened: open `pull_log.txt`. `Exit code: 0` means the pull worked. If it failed, the lines above it say why (for example SimpleFIN refusing the access, or no internet).
- Stop the weekly pulls: `schtasks /Delete /TN "Financials weekly pull" /F`

Keep it to a few pulls a day at most if you also run it by hand; SimpleFIN only refreshes about once a day.

## Running in the background at a friendly address

Double-click `setup_autostart.bat` once. It:

- starts the dashboard server hidden (no window) every time you sign in to Windows, through a shortcut in your Startup folder;
- adds `127.0.0.1  cream` to the Windows hosts file (Windows asks for admin permission once), so the dashboard opens at **http://cream:8765/** in any browser on this computer;
- starts the server now, and checks that the weekly SimpleFIN pull is scheduled (and schedules it for Sundays 9 AM if not).

`open_dashboard.bat` opens the page and starts the server first if it isn't running. `stop_dashboard.bat` stops it (do that after changing `serve_dashboard.py`, then open the dashboard again). Problems while running hidden go to `server_log.txt`.

To undo: delete "Financial dashboard server" from the Startup folder (Win+R, `shell:startup`) and remove the `cream` line from `C:\Windows\System32\drivers\etc\hosts`.
