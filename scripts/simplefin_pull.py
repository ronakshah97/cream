#!/usr/bin/env python3
"""Pull read-only transactions from SimpleFIN Bridge into data/data.js for the dashboard.

Uses only the Python standard library. Run it on your own computer, from the
folder that holds index.html.

First time (claims your one-time setup token and saves the access URL locally):
    python3 scripts/simplefin_pull.py --setup-token PASTE_TOKEN_HERE --days 365

After that (fetches the last 45 days and merges them into data.js):
    python3 scripts/simplefin_pull.py

SimpleFIN asks apps to make 24 requests a day or fewer, and recommends that each
request cover 45 days or fewer. --days 365 makes 10 requests; the default makes 2.
Most banks only give SimpleFIN about 90 days of history, so asking for more may
not return anything older.

The access URL is saved to keys/.simplefin_access, readable only by you. Anyone who has that URL can read your transactions, so keep it private and
never commit it anywhere. To cut off access, delete the app connection in
SimpleFIN Bridge (and this file).
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the dashboard folder, one up from scripts
ACCESS_FILE = os.path.join(ROOT, "keys", ".simplefin_access")
DATA_FILE = os.path.join(ROOT, "data", "data.js")
BAL_FILE = os.path.join(ROOT, "data", "balances.js")  # one balance snapshot per day, never overwritten
WINDOW_DAYS = 45  # SimpleFIN recommends 45 days or fewer per request
UA = {"User-Agent": "simplefin-pull/1.2 (personal dashboard)"}


def claim(setup_token):
    claim_url = base64.b64decode(setup_token.strip()).decode("utf-8").strip()
    if not claim_url.startswith("https://"):
        sys.exit("That setup token doesn't decode to an https address. Copy it again from SimpleFIN Bridge.")
    req = urllib.request.Request(claim_url, data=b"", method="POST", headers={"Content-Length": "0", **UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            access_url = r.read().decode("utf-8").strip()
    except urllib.error.HTTPError as e:
        if e.code == 403:
            sys.exit("SimpleFIN refused this setup token (403). It has either been used already or doesn't exist.\n"
                     "SimpleFIN says that can mean the token was seen by someone else, so in SimpleFIN Bridge\n"
                     "delete that app connection, create a new one, and run this again with the new token.")
        raise
    os.makedirs(os.path.dirname(ACCESS_FILE), exist_ok=True)
    fd = os.open(ACCESS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(access_url)
    print("Saved your access URL to keys/.simplefin_access (only you can read it).")
    return access_url


def fetch(access_url, start, end):
    u = urllib.parse.urlsplit(access_url)
    user, pw = urllib.parse.unquote(u.username or ""), urllib.parse.unquote(u.password or "")
    host = u.hostname + (":%d" % u.port if u.port else "")
    base = urllib.parse.urlunsplit((u.scheme, host, u.path.rstrip("/"), "", ""))
    q = urllib.parse.urlencode({"start-date": int(start), "end-date": int(end), "version": 2})
    req = urllib.request.Request(base + "/accounts?" + q, headers=UA)
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def load_existing():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            text = f.read()
        return json.loads(text[text.index("{"): text.rindex("}") + 1])
    except (OSError, ValueError):
        return {"accounts": []}


STATEMENT_DAY_TOLERANCE = 4  # same as import_statements.py


def _day(t):
    return int((t.get("transacted_at") or t.get("posted") or 0) // 86400)


def merge(old, new):
    accts = {a["id"]: a for a in old.get("accounts", []) if "id" in a}
    for a in new.get("accounts", []):
        cur = accts.setdefault(a["id"], {k: v for k, v in a.items() if k != "transactions"})
        cur.update({k: v for k, v in a.items() if k != "transactions"})
        txs = {t["id"]: t for t in cur.get("transactions", [])}
        # Rows added by import_statements.py have ids starting "CSV-". When SimpleFIN
        # brings one of them, fill that row in with SimpleFIN's details but keep its id
        # (so one-off sorts in rules.js still apply) and remember SimpleFIN's id in sf_id.
        by_sf = {t["sf_id"]: t for t in txs.values() if t.get("sf_id")}
        for t in a.get("transactions", []):
            if t["id"] in txs:
                txs[t["id"]] = t
                continue
            row = by_sf.get(t["id"])
            if row is None:
                amt = round(float(t.get("amount") or 0), 2)
                best = None
                for r in txs.values():
                    if not r["id"].startswith("CSV-") or r.get("sf_id"):
                        continue
                    if round(float(r.get("amount") or 0), 2) != amt:
                        continue
                    gap = abs(_day(r) - _day(t))
                    if gap <= STATEMENT_DAY_TOLERANCE and (best is None or gap < best[0]):
                        best = (gap, r)
                row = best and best[1]
            if row is not None:
                keep = row["id"]
                row.clear()
                row.update(t, id=keep, sf_id=t["id"])
                by_sf[t["id"]] = row
            else:
                txs[t["id"]] = t
        cur["transactions"] = sorted(txs.values(), key=lambda t: t.get("posted", 0))
    return {"accounts": list(accts.values()), "updated": int(time.time())}


def load_snapshots():
    try:
        with open(BAL_FILE, encoding="utf-8") as f:
            text = f.read()
        return json.loads(text[text.index("{"): text.rindex("}") + 1]).get("snapshots", [])
    except FileNotFoundError:
        return []
    except ValueError:
        # Don't overwrite a file we can't read: keep it aside so no history is lost.
        bad = BAL_FILE + ".unreadable-" + time.strftime("%Y%m%d-%H%M%S")
        os.replace(BAL_FILE, bad)
        print("balances.js could not be read; kept it as", os.path.basename(bad), "and started a new one.")
        return []


def record_snapshot(data, now=None):
    """Add today's balances to balances.js. Earlier days are kept as they are;
    a second run on the same day updates only that day's entry."""
    now = now or time.time()
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    accts = {}
    for a in data.get("accounts", []):
        if "id" not in a or a.get("balance") in (None, ""):
            continue
        accts[a["id"]] = {
            "name": a.get("name", ""),
            "org": (a.get("org") or {}).get("name", ""),
            "balance": a.get("balance"),
            "available": a.get("available-balance"),
            "balance_date": a.get("balance-date"),
        }
    if not accts:
        return 0
    snaps = [s for s in load_snapshots() if s.get("date") != day]
    snaps.append({"date": day, "taken": int(now), "accounts": accts})
    snaps.sort(key=lambda s: s.get("date", ""))
    tmp = BAL_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("// Account balance snapshots, one per day, added by simplefin_pull.py. Older days are never changed.\n"
                "window.FIN_BALANCES = " + json.dumps({"snapshots": snaps}, indent=1) + ";\n")
    os.replace(tmp, BAL_FILE)
    return len(snaps)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--setup-token", help="one-time setup token from SimpleFIN Bridge")
    ap.add_argument("--days", type=int, default=45, help="how many days back to fetch (default 45)")
    args = ap.parse_args()

    if args.setup_token:
        access_url = claim(args.setup_token)
    elif os.path.exists(ACCESS_FILE):
        with open(ACCESS_FILE, encoding="utf-8") as f:
            access_url = f.read().strip()
    else:
        sys.exit("No access URL yet. Run once with --setup-token from SimpleFIN Bridge.")

    now = time.time()
    start_all = now - args.days * 86400
    data = load_existing()
    end = now
    while end > start_all:
        # Windows of 40 days so each overlaps the next by 5 and stays inside the 45-day range.
        start = max(start_all, end - (WINDOW_DAYS - 5) * 86400)
        resp = fetch(access_url, start, end)
        for e in resp.get("errlist", []) or []:
            print("SimpleFIN says:", e.get("msg", e) if isinstance(e, dict) else e)
        for e in resp.get("errors", []) or []:
            print("SimpleFIN says:", e)
        # Version 2 puts the bank name on connections; copy it onto each account.
        conns = {c.get("conn_id"): c for c in resp.get("connections", []) or []}
        for a in resp.get("accounts", []):
            c = conns.get(a.get("conn_id"))
            if c and not a.get("org"):
                a["org"] = {"name": c.get("name") or c.get("org_name") or ""}
        data = merge(data, resp)
        end = start
        if end > start_all:
            time.sleep(1)

    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        f.write("window.FIN_DATA = " + json.dumps(data, indent=1) + ";\n")
    n = sum(len(a.get("transactions", [])) for a in data["accounts"])
    print(f"Wrote data/data.js: {len(data['accounts'])} accounts, {n} transactions. Reload index.html.")
    days = record_snapshot(data)
    print(f"Saved today's balances to data/balances.js ({days} days of snapshots).")


if __name__ == "__main__":
    main()
