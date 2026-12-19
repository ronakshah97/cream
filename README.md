# Money in, money out: a local spending and income dashboard

Everything runs on your own computer. `index.html` opens straight from the folder (double-click it), with no server and no install. Your data never leaves your browser.

## Files

- `index.html`: the dashboard. Shows sample data until you add your own.
- `scripts/simplefin_pull.py`: optional. Pulls read-only transactions from SimpleFIN Bridge into `data/data.js`. Python 3, standard library only.
- `scripts/import_statements.py`: optional. Adds older history from bank and card CSV exports into `data/data.js`, skipping anything already there (see "Adding older history").
- `scripts/serve_dashboard.py` and the files in `windows/`: optional. Run the dashboard in the background at http://cream:8765/ (see the last section).
- `scripts/lookup_other.py`: optional. Looks up merchants still in Other with Triqai or Claude and sorts the clear ones (see "Optional: web lookup for Other").
- `scripts/compare_lookups.py`: optional. Compares the two lookup services side by side.
- `balances.html`: account balances page.
- `data/` (your transactions, balances, rules, lookups, imports and backups), `keys/` (the SimpleFIN access file and API keys) and `logs/` are created as you use it and are not in the repo. See "Files the dashboard creates" below.

## Setting up from a fresh copy of this repo

This repo holds only the code. Your financial data and your SimpleFIN access never go into it: `.gitignore` keeps them out.

1. Install Python 3 for Windows from python.org (tick "Add python.exe to PATH"). Nothing else is needed.
2. Clone the repo, or download it as a ZIP and unzip it into a folder such as `Documents\projects\financials`.
3. Get your data in, using Route 1 (CSV) or Route 2 (SimpleFIN) below. For SimpleFIN on Windows, run `py scripts\simplefin_pull.py --setup-token YOUR_TOKEN --days 365` in that folder.
4. Optional: double-click `windows\setup_autostart.bat` to run the dashboard in the background at http://cream:8765/ (see the last section).
5. Open the dashboard. Until there is data it shows sample numbers, and with no `data/rules.js` it starts with no custom rules.

### Files the dashboard creates (not in the repo)

These appear in the folder as you use it. They hold personal information, so they are listed in `.gitignore` and should never be committed.

| File | Created by | What it holds |
| --- | --- | --- |
| `keys/.simplefin_access` | `simplefin_pull.py`, first run with `--setup-token` | Your SimpleFIN access URL. Anyone with it can read your transactions. |
| `data/data.js` | `simplefin_pull.py`, every run | Your accounts and transactions. |
| `data/balances.js` | `simplefin_pull.py`, every run | One balance snapshot per day. |
| `data/rules.js` | The dashboard, when you click Save rules (or automatically when it runs through the server) | Your category rules and one-off transaction sorts. |
| `data/lookups.js` | The dashboard server, when web lookup is on (or a one-time pass by Claude) | Merchants looked up on the web and the category found for each. |
| `keys/triqai.key`, `keys/anthropic.key` | You, if you turn on web lookup | Your Triqai or Anthropic API key. Never commit or share them. |
| `data/compare_report.html`, `data/compare_report.csv`, `data/compare_cache.json` | `compare_lookups.py` | The lookup comparison and its saved answers. |
| `data/backups/` | `import_statements.py`, before each import | A copy of `data/data.js` from just before the import. |
| `logs/pull_log.txt` | `weekly_pull.bat` (the scheduled weekly pull) | Output of each scheduled pull. |
| `logs/server_log.txt` | `serve_dashboard.py` when running hidden | Server problems, if any. |

Back up `data/rules.js` and `data/data.js` somewhere private if you want to keep them when moving to a new computer. SimpleFIN only gives about 90 days, so history older than that (from statement imports or earlier pulls) can't be rebuilt by pulling again.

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
4. In this folder, run once: `python3 scripts/simplefin_pull.py --setup-token YOUR_TOKEN --days 365`
5. Open `index.html`. To refresh later, run `python3 scripts/simplefin_pull.py` (one request; keep it to a few runs a day).
6. Optional: on Windows, schedule it weekly (see "Weekly automatic pulls" below). On Mac or Linux, use cron, for example `0 7 * * 0 cd /path/to/folder && python3 scripts/simplefin_pull.py`.

To cut off access at any time, delete the app connection in SimpleFIN Bridge and delete `keys/.simplefin_access`.

## Adding older history from statement CSVs

SimpleFIN only reaches back about 90 days. To add a longer history, download CSVs from each bank and run, in this folder:

```
py scripts\import_statements.py --since 2026-01-01 "C:\Users\you\Downloads\data\file1.csv" "C:\Users\you\Downloads\data\file2.csv"
```

- It reads Capital One 360, Capital One card and Chase card exports (Chase files must keep the account digits in the name, like `Chase1234_Activity...CSV`), plus a simple `Account, Transaction Date, Posted Date, Description, Amount` CSV.
- Rows go to the account whose name ends in the same last four digits. For an account SimpleFIN doesn't have (a closed card, say), add `--new-account-name "Venture" --org "Capital One"`.
- A row is skipped when that account already has a transaction with the same amount within 4 days. Running the same file again adds nothing. Add `--dry-run` to preview.
- `data/data.js` is copied to `data/backups/` first.
- Weekly pulls know about imported rows: when SimpleFIN brings the same transaction, it fills in the imported row instead of adding a second copy, and one-off sorts on that row are kept.

## Tuning

- Categories come from the bank's own category column where there is one, and from keywords in the description otherwise. Edit the `CATS` list near the top of the first script in `index.html` to change keywords.
- Transfers between your own accounts (card payments, savings transfers) are left out of income and spending.
- If a card shows purchases as money coming in, press Flip next to that account.

## Optional: web lookup for Other

An extra sorting step you can turn on. Merchants the rules can't place end up in Other. With web lookup on, the dashboard server asks a lookup service what kind of business each one is, and sorts it only when the answer is clear. Anything unclear stays in Other for you. It covers every transaction in Other, including ones you add later from CSV imports, and each merchant is looked up once per service.

Two services work. Set up either one, or both:

| Service | What it is | Cost | Key file |
| --- | --- | --- | --- |
| Triqai (triqai.com) | A transaction enrichment API built for bank descriptions | Free plan: 100 lookups a month | `triqai.key` |
| Claude (Anthropic API) | Claude searches the web for each merchant and judges the results | Roughly 10 cents per merchant | `anthropic.key` |

With both, Triqai goes first, and Claude takes the merchants Triqai wasn't sure about.

**Without a key** nothing changes: the page works exactly as before and no lookups happen. Lookups only run through the server (http://cream:8765/), not when `index.html` is opened straight from the folder.

**What is sent.** Only the merchant description text (for example `SQ *EXAMPLE CAFE ANYTOWN`). Never amounts, dates, account names or anything else. Triqai's API also requires a country code and the word "expense", so it gets `US` (change it with a `FIN_TRIQAI_COUNTRY` environment variable). Triqai keeps a copy of each lookup in your Triqai account, so the dashboard deletes it right after reading the answer.

**Turning it on.**

1. Get a key:
   - Triqai: sign up at triqai.com and copy your API key (it starts with `triq_`).
   - Claude: make an account at console.anthropic.com, add a payment method (and a monthly spend limit if you like), and create an API key under API keys.
2. In the `keys` folder (create it if it isn't there), create a text file named `triqai.key` or `anthropic.key` and paste the key into it, alone on one line. In Notepad, choose "Save as type: All files" so it isn't saved as `triqai.key.txt`. (Environment variables `TRIQAI_API_KEY` or `ANTHROPIC_API_KEY` work too.)
3. Restart the server: double-click `stop_dashboard.bat`, then `open_dashboard.bat`, in the `windows` folder.

The `keys` folder is listed in `.gitignore`, so they never go into the repo, and the server never serves them. Keep them private: anyone with a key can use your account.

**On the page.** The "Still in Other" section says whether web lookup is on (and with which service), off, or working on some merchants right now, and how many transactions it sorted. Those transactions say "looked up" next to their category in the transactions list (hover for what the business is and which service found it). Change any of them the usual way: your rules and one-off sorts always win over a lookup.

**Comparing the two services.** Before choosing, run this in the folder, with one or both keys in place:

```
py scripts\compare_lookups.py
```

It looks up about 40 merchants with every service you have a key for: 20 you sorted yourself (the answer key), 10 from Claude's one-time pass, and 10 still in Other. It writes `data/compare_report.html` (open it in your browser) with each service's right, wrong and unsure counts and every answer side by side, plus `compare_report.csv`. It doesn't change your sorts or `lookups.js`, and running it again reuses earlier answers instead of looking them up again. It uses about 40 of Triqai's 100 free monthly lookups and about $4 of Claude. Use `--limit 20` for fewer. Run it before opening the dashboard with the new key, so the dashboard's own lookups don't use up Triqai's free lookups first.

**Checking or redoing.** Run `py scripts\lookup_other.py --list` to see every merchant looked up, what it got, and which service found it. `data/lookups.js` is plain text: delete an entry (or the whole file) to have it looked up again next time the page opens.

**Turning it off.** Delete the key file(s) and restart the server. Results already in `data/lookups.js` stay in use; delete that file too to drop them.

## Weekly automatic pulls (Windows)

Once SimpleFIN is set up (Route 2, steps 1 to 4), Windows can fetch new transactions for you every week.

**How it works.** `windows\weekly_pull.bat` runs `py scripts\simplefin_pull.py` and appends the date, the script's output and its exit code to `logs\pull_log.txt`. Each run fetches the last 45 days and merges them into `data/data.js` (repeats are counted once), and adds today's balances to `data/balances.js`. A weekly run is plenty: every pull overlaps the last one by more than a month, and banks only give SimpleFIN about 90 days of history anyway, so a missed week or two loses nothing.

**Easiest setup.** Double-click `windows\setup_autostart.bat` (see the next section). Among other things it checks for a scheduled task that runs `weekly_pull.bat`, and if there isn't one it adds **Financials weekly pull**: Sundays at 9 AM. If the folder has moved, it updates the task's path. It is set to run as soon as possible after a missed start, so if the PC was off or asleep on Sunday morning it runs at the next sign-in. It also runs on battery.

**Setting it up by hand.** Open Command Prompt (not PowerShell, which handles the quotes differently) in this folder and run:

```bat
schtasks /Create /TN "Financials weekly pull" /SC WEEKLY /D SUN /ST 09:00 /TR "\"%CD%\windows\weekly_pull.bat\""
```

`schtasks` can't set the "run after a missed start" option. To turn it on, open Task Scheduler, open the task's Properties, and on the Settings tab tick "Run task as soon as possible after a scheduled start is missed". (Or just use `setup_autostart.bat`, which sets it for you.)

**Checking on it.**

- See when it last ran and runs next: `schtasks /Query /TN "Financials weekly pull" /V /FO LIST`
- Run it now: `schtasks /Run /TN "Financials weekly pull"`
- Read what happened: open `logs\pull_log.txt`. `Exit code: 0` means the pull worked. If it failed, the lines above it say why (for example SimpleFIN refusing the access, or no internet).
- Stop the weekly pulls: `schtasks /Delete /TN "Financials weekly pull" /F`

Keep it to a few pulls a day at most if you also run it by hand; SimpleFIN only refreshes about once a day.

## Running in the background at a friendly address

Double-click `windows\setup_autostart.bat` once. Run it again if you move the folder. It:

- starts the dashboard server hidden (no window) every time you sign in to Windows, through a shortcut in your Startup folder;
- adds `127.0.0.1  cream` to the Windows hosts file (Windows asks for admin permission once), so the dashboard opens at **http://cream:8765/** in any browser on this computer;
- starts the server now, and checks that the weekly SimpleFIN pull is scheduled (and schedules it for Sundays 9 AM if not).

`windows\open_dashboard.bat` opens the page and starts the server first if it isn't running. `windows\stop_dashboard.bat` stops it (do that after changing `scripts/serve_dashboard.py`, then open the dashboard again). Problems while running hidden go to `logs/server_log.txt`.

To undo: delete "Financial dashboard server" from the Startup folder (Win+R, `shell:startup`) and remove the `cream` line from `C:\Windows\System32\drivers\etc\hosts`.
