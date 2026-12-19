#!/usr/bin/env python3
"""Import bank and card statement CSVs into data.js without duplicating transactions.

Uses only the Python standard library. Run it from the folder that holds index.html:

    python scripts\\import_statements.py "C:\\Users\\you\\Downloads\\data\\some_export.csv" [more files...]

Add --dry-run to see what would be added without changing anything.

Formats it understands (it tells them apart by their header row):
  * Capital One bank export:  Account Number, Transaction Description, Transaction Date,
                              Transaction Type, Transaction Amount, Balance
  * Capital One card export:  Transaction Date, Posted Date, Card No., Description,
                              Category, Debit, Credit
  * Chase card export:        Transaction Date, Post Date, Description, Category, Type,
                              Amount, Memo  (last 4 digits come from the file name, e.g. Chase1234_...)
  * Simple CSV:               Account, Transaction Date, Posted Date, Description, Amount
                              (Amount negative for money out; Account is the last 4 digits)

Each row goes to the account in data.js whose name ends in "(last 4)". If none does,
the file is skipped unless you pass --new-account-name (and --org) to create one.

Duplicates: a row is skipped when the same account already has a transaction with
exactly the same amount within DAY_TOLERANCE days of the row's date, each existing
transaction matching at most one row. Running the same file twice adds nothing.
Imported rows get ids starting with "CSV-". simplefin_pull.py knows about them: when a
later pull brings the same transaction, it fills in that row instead of adding a copy.

Before writing, data/data.js is copied to data/backups/data.js.before-import-<time>.
"""
import argparse
import calendar
import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the dashboard folder, one up from scripts
DATA_FILE = os.path.join(ROOT, "data", "data.js")
BACKUP_DIR = os.path.join(ROOT, "data", "backups")
DAY_TOLERANCE = 4  # card and bank dates can differ by a few days from SimpleFIN's


def load_data(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def parse_date(s):
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError("unknown date format: %r" % s)


def noon_utc(d):
    # Noon UTC lands on the same calendar day in every US time zone.
    return calendar.timegm((d.year, d.month, d.day, 12, 0, 0))


def money(s):
    s = (s or "").replace(",", "").replace("$", "").strip()
    return float(s) if s else 0.0


def clean_desc(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    # Capital One bank exports prefix every row; SimpleFIN doesn't.
    return re.sub(r"^(Withdrawal from|Deposit from|Withdrawal to|Deposit to) ", "", s)


def read_rows(path):
    """Yield dicts: last4, date, posted, desc, amount (negative = money out)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.reader(f) if any(c.strip() for c in r)]
    if not rows:
        return
    head = [h.strip().lower() for h in rows[0]]
    body = [dict(zip(head, r)) for r in rows[1:]]
    if "transaction amount" in head and "account number" in head:
        for r in body:
            amt = abs(money(r["transaction amount"]))
            if r.get("transaction type", "").strip().lower() == "debit":
                amt = -amt
            d = parse_date(r["transaction date"])
            yield dict(last4=r["account number"].strip()[-4:], date=d, posted=d,
                       desc=clean_desc(r["transaction description"]), amount=amt)
    elif "card no." in head and "debit" in head:
        for r in body:
            amt = money(r.get("credit")) - money(r.get("debit"))
            yield dict(last4=r["card no."].strip()[-4:], date=parse_date(r["transaction date"]),
                       posted=parse_date(r.get("posted date") or r["transaction date"]),
                       desc=clean_desc(r["description"]), amount=amt)
    elif "post date" in head and "type" in head and "amount" in head:
        m = re.search(r"(\d{4})", os.path.basename(path))
        if not m:
            sys.exit("%s looks like a Chase export, but its name has no account digits (like Chase1234_...)." % path)
        for r in body:
            yield dict(last4=m.group(1), date=parse_date(r["transaction date"]),
                       posted=parse_date(r.get("post date") or r["transaction date"]),
                       desc=clean_desc(r["description"]), amount=money(r["amount"]))
    elif "account" in head and "amount" in head and "description" in head:
        for r in body:
            yield dict(last4=r["account"].strip()[-4:], date=parse_date(r["transaction date"]),
                       posted=parse_date(r.get("posted date") or r["transaction date"]),
                       desc=clean_desc(r["description"]), amount=money(r["amount"]))
    else:
        sys.exit("Don't recognise the columns in %s: %s" % (path, ", ".join(rows[0])))


def tx_day(t):
    ts = t.get("transacted_at") or t.get("posted") or 0
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).date()


def find_account(data, last4):
    for a in data["accounts"]:
        if re.search(r"\(%s\)\s*$" % re.escape(last4), a.get("name", "")):
            return a
    return None


def import_rows(data, rows, since=None, new_name=None, new_org=None):
    """Add rows to data in place. Returns (added, skipped_dupes, skipped_old, per_account)."""
    stats = {}
    added = dupes = old = 0
    seen_ids = {}
    by_acct = {}
    for r in rows:
        if since and r["date"] < since:
            old += 1
            continue
        by_acct.setdefault(r["last4"], []).append(r)
    for last4, rs in by_acct.items():
        acct = find_account(data, last4)
        if acct is None:
            if not new_name:
                print("No account ending in (%s) in data.js; skipped %d rows. Use --new-account-name to add it." % (last4, len(rs)))
                continue
            acct = {"id": "CSV-ACT-%s" % last4, "name": "%s (%s)" % (new_name, last4), "currency": "USD",
                    "balance": "0.00", "available-balance": "0.00",
                    "balance-date": int(time.time()), "holdings": [],
                    "org": {"name": new_org or ""}, "imported": True, "transactions": []}
            data["accounts"].append(acct)
        txs = acct.setdefault("transactions", [])
        existing = [(tx_day(t), round(float(t.get("amount") or 0), 2), t) for t in txs]
        used = set()
        a_add = a_dup = 0
        # Oldest first so occurrence numbers (and so ids) stay the same on every run.
        for r in sorted(rs, key=lambda r: (r["date"], r["desc"], r["amount"])):
            amt = round(r["amount"], 2)
            best = None
            for i, (d, a, t) in enumerate(existing):
                if i in used or a != amt:
                    continue
                gap = abs((d - r["date"]).days)
                if gap <= DAY_TOLERANCE and (best is None or gap < best[0]):
                    best = (gap, i)
            if best is not None:
                used.add(best[1])
                a_dup += 1
                continue
            key = "%s|%s|%.2f|%s" % (last4, r["date"].isoformat(), amt, r["desc"].upper())
            n = seen_ids.get(key, 0)
            seen_ids[key] = n + 1
            tid = "CSV-" + hashlib.sha1(("%s|%d" % (key, n)).encode()).hexdigest()[:20]
            t = {"id": tid, "posted": noon_utc(r["posted"]), "amount": "%.2f" % amt,
                 "description": r["desc"], "payee": "", "memo": "",
                 "transacted_at": noon_utc(r["date"]), "mcc": None, "source": "statement"}
            txs.append(t)
            existing.append((r["date"], amt, t))
            used.add(len(existing) - 1)
            a_add += 1
        txs.sort(key=lambda t: t.get("posted", 0))
        stats[acct["name"]] = (a_add, a_dup)
        added += a_add
        dupes += a_dup
    return added, dupes, old, stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="CSV files to import")
    ap.add_argument("--since", help="skip rows dated before this day (YYYY-MM-DD)")
    ap.add_argument("--new-account-name", help="name for an account data.js doesn't have yet, e.g. \"Venture\". It is added with a $0.00 balance as of today, as for a closed, paid-off card")
    ap.add_argument("--org", help="bank name for a new account, e.g. \"Capital One\"")
    ap.add_argument("--data", default=DATA_FILE, help="data.js to update (default: data/data.js)")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, change nothing")
    args = ap.parse_args()

    data = load_data(args.data)
    rows = []
    for p in args.files:
        rows.extend(read_rows(p))
    since = parse_date(args.since) if args.since else None
    added, dupes, old, stats = import_rows(data, rows, since, args.new_account_name, args.org)
    for name, (a, d) in sorted(stats.items()):
        print("  %-40s added %4d, already there %4d" % (name, a, d))
    if old:
        print("  skipped %d rows dated before %s" % (old, since))
    print("Read %d rows: %d added, %d skipped as duplicates." % (len(rows), added, dupes))
    if args.dry_run or not added:
        print("Nothing written." if not added else "Dry run: nothing written.")
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    backup = os.path.join(BACKUP_DIR, "data.js.before-import-" + time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(args.data, backup)
    data["updated"] = data.get("updated") or int(time.time())
    tmp = args.data + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.FIN_DATA = " + json.dumps(data, indent=1) + ";\n")
    os.replace(tmp, args.data)
    print("Wrote %s (backup: %s). Reload the dashboard." % (os.path.basename(args.data), os.path.relpath(backup, ROOT)))


if __name__ == "__main__":
    main()
