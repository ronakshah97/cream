#!/usr/bin/env python3
"""Optional: look up "Other" merchants on the web and sort the ones that are clear.

The dashboard server (serve_dashboard.py) uses this file. When the dashboard shows transactions still in
Other, it hands the server their merchant descriptions, and the server asks Claude (Anthropic's API, with
web search) what kind of business each one is. Only the merchant description text is sent: never amounts,
dates, account names or anything else. A category is kept only when Claude is highly confident; anything
unclear stays in Other for you to sort.

Results go to lookups.js next to index.html: {merchant key: {"c": category or null, "why": short reason}}.
Your own rules and one-off sorts in rules.js always win over a lookup, and you can change any looked-up
transaction on the page as usual. Delete an entry from lookups.js (or the whole file) to have it looked up again.

Setup (optional): put your Anthropic API key in a file named anthropic.key in this folder (one line, nothing
else), or set the ANTHROPIC_API_KEY environment variable. Without a key nothing is looked up and the dashboard
works as before. anthropic.key is in .gitignore and the server never serves it.

You can also run it by hand to see what's there:
    py lookup_other.py --list
Uses only the Python standard library.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LOOKUPS = os.path.join(HERE, "lookups.js")
KEY_FILE = os.path.join(HERE, "anthropic.key")
MODEL = os.environ.get("FIN_LOOKUP_MODEL", "claude-opus-5-5")
API = "https://api.anthropic.com/v1/messages"

# Categories a lookup may pick. Income, transfers and investing are never assigned by a web lookup.
CATEGORIES = ["Housing", "Insurance", "Utilities", "Groceries", "Dining", "Transport", "Travel", "Subscriptions",
              "Health", "Fitness", "Shopping", "Entertainment", "Home", "Personal", "Education", "Gifts",
              "Services", "Fees"]

HEADER = ("// Merchants looked up on the web for the Money in, money out dashboard (written by lookup_other.py).\n"
          "// c is the category used for that merchant's transactions still in Other; null means not sure, left in Other.\n"
          "// Your rules and one-off sorts in rules.js win over these. Delete an entry to look it up again.\n")

PROMPT = """You sort credit card and bank transactions for a personal budget. Here is one merchant description exactly as it appears on a statement:

{desc}

Search the web to find out what kind of business this is. Card descriptors are often cut off, carry a payment processor prefix (SQ *, TST-, SP, PY *, PP*, PAYPAL *, ZETTLE_*, FSP*, LS) or a store number, and may be from outside the US.

Then pick exactly one category from this list: {cats}.
Guidance: restaurants, cafes, bars, bakeries, ice cream, food trucks and food halls are Dining. Supermarkets and grocery or liquor stores are Groceries. Parking, transit, fuel and ride share are Transport. Flights, ferries, hotels and paid sights or park entry while traveling are Travel. Hardware and household stores and laundry or dry cleaning are Home. Clothing, gear, gift and general retail shops are Shopping. Concerts, theaters, nightclubs, games and attractions are Entertainment. Gyms are Fitness.

Only give a category when you are highly confident: the search clearly identifies the business and its type, and the description plainly matches it. If the results are unclear, conflicting, could be several businesses, or the descriptor is too generic (a city, a payment app, a person's name), answer null. Being wrong is worse than leaving it unsorted.

End your reply with one line of JSON and nothing after it:
{{"category": "<one category from the list, or null>", "business": "<what the business is, a few words>", "confident": true or false}}"""


def api_key():
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not k and os.path.exists(KEY_FILE):
        with open(KEY_FILE, encoding="utf-8-sig") as f:
            k = f.read().strip()
    return k or None


def load():
    """Read lookups.js into a dict. A missing or unreadable file is an empty one."""
    try:
        with open(LOOKUPS, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    m = re.search(r"window\.FIN_LOOKUP\s*=\s*(\{.*\})\s*;", text, re.S)
    try:
        data = json.loads(m.group(1)) if m else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def save(data):
    tmp = LOOKUPS + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(HEADER + "window.FIN_LOOKUP = " + json.dumps(dict(sorted(data.items())), indent=1, ensure_ascii=False) + ";\n")
    os.replace(tmp, LOOKUPS)  # all-or-nothing


def _post(body, key):
    req = urllib.request.Request(API, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "content-type": "application/json", "x-api-key": key, "anthropic-version": "2026-10-21",
        "anthropic-beta": "server-side-fallback-2026-07-01"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < 3:
                time.sleep(int(e.headers.get("retry-after") or 0) or 5 * (attempt + 1))
                continue
            raise RuntimeError(f"Anthropic API error {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from None
        except urllib.error.URLError as e:
            if attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"Could not reach the Anthropic API: {e.reason}") from None


def classify(desc, key):
    """Ask Claude (with web search) what desc is. Returns (category or None, short reason)."""
    desc = re.sub(r"\s+", " ", str(desc))[:120]
    messages = [{"role": "user", "content": PROMPT.format(desc=desc, cats=", ".join(CATEGORIES))}]
    body = {"model": MODEL, "max_tokens": 16000, "output_config": {"effort": "low"}, "fallbacks": "default",
            "tools": [{"type": "web_search_20260318", "name": "web_search", "max_uses": 3}], "messages": messages}
    container = None
    for _ in range(4):  # resume when the server pauses a long search turn
        if container:
            body["container"] = container
        res = _post(body, key)
        container = (res.get("container") or {}).get("id") or container
        if res.get("stop_reason") != "pause_turn":
            break
        messages.append({"role": "assistant", "content": res["content"]})
    if res.get("stop_reason") == "refusal":
        return None, "lookup declined"
    text = "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text")
    found = re.findall(r"\{[^{}]*\"category\"[^{}]*\}", text)
    if not found:
        return None, "no clear answer"
    try:
        ans = json.loads(found[-1])
    except ValueError:
        return None, "no clear answer"
    cat, biz = ans.get("category"), str(ans.get("business") or "")[:80]
    if ans.get("confident") is True and cat in CATEGORIES:
        return cat, biz
    return None, biz or "not sure"


def run(items, log=print):
    """Look up [{"k": merchant key, "desc": description}] not already in lookups.js; save after each one."""
    key = api_key()
    if not key:
        return 0
    data, done = load(), 0
    for it in items:
        k = it["k"]
        if k in data:
            continue
        try:
            cat, why = classify(it["desc"], key)
        except RuntimeError as e:
            log(str(e))
            break
        data = load()  # pick up anything written meanwhile
        data[k] = {"c": cat, "why": why, "at": time.strftime("%Y-%m-%d")}
        save(data)
        done += 1
    return done


def main():
    if "--list" in sys.argv:
        data = load()
        for k, v in sorted(data.items(), key=lambda kv: (kv[1].get("c") is None, kv[0])):
            print(f"{k:32} {v.get('c') or '(left in Other)':14} {v.get('why', '')}")
        print(f"\n{sum(1 for v in data.values() if v.get('c'))} sorted, {sum(1 for v in data.values() if not v.get('c'))} left in Other.")
        print("Lookups are " + ("on (key found)." if api_key() else "off: no anthropic.key file or ANTHROPIC_API_KEY."))
        return
    print(__doc__)


if __name__ == "__main__":
    main()
