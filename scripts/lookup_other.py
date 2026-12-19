#!/usr/bin/env python3
"""Optional: look up "Other" merchants and sort the ones that are clear.

The dashboard server (serve_dashboard.py) uses this file. When the dashboard shows transactions still in
Other, it hands the server their merchant descriptions, and the server asks a lookup service what kind of
business each one is. Two services are supported; set up either or both:

  Triqai (triqai.com, transaction enrichment; free plan of 100 lookups a month): key in triqai.key
  Claude (Anthropic's API with web search; paid per use): key in anthropic.key

With both, Triqai goes first and Claude takes what Triqai wasn't sure about. Only the merchant description
text is sent (Triqai also gets the country code in FIN_TRIQAI_COUNTRY, default US, and "expense", which its
API requires): never amounts, dates, account names or anything else. A category is kept only when the
service is highly confident; anything unclear stays in Other for you to sort.

Results go to data/lookups.js: {merchant key: {"c": category or null, "why": short reason}}.
Your own rules and one-off sorts in rules.js always win over a lookup, and you can change any looked-up
transaction on the page as usual. Delete an entry from lookups.js (or the whole file) to have it looked up again.

Setup (optional): put the key in keys/triqai.key or keys/anthropic.key (one line, nothing else), or set
TRIQAI_API_KEY or ANTHROPIC_API_KEY. Without a key nothing is looked up and the dashboard works as before.
Both key files are in .gitignore and the server never serves them.

You can also run it by hand to see what's there:
    py scripts\\lookup_other.py --list
Uses only the Python standard library.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the dashboard folder, one up from scripts
LOOKUPS = os.path.join(ROOT, "data", "lookups.js")
KEY_FILE = os.path.join(ROOT, "keys", "anthropic.key")
TRIQAI_KEY_FILE = os.path.join(ROOT, "keys", "triqai.key")
TRIQAI_API = "https://api.triqai.com/v1"
TRIQAI_COUNTRY = os.environ.get("FIN_TRIQAI_COUNTRY", "US")
# Payments to people carry their name, and no merchant lookup can sort them: never sent anywhere.
PERSON_PAYMENT = re.compile(r"\b(venmo|zelle|cash ?app|apple cash)\b", re.I)
TRIQAI_MIN_CONFIDENCE = 80  # out of 100
USER_AGENT = "spending-dashboard/1.0"  # Triqai's host refuses Python's default client name (403, error 1010)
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


def _key(env, path):
    k = os.environ.get(env, "").strip()
    if not k and os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            k = f.read().strip()
    return k or None


def api_key():
    """The Anthropic key, if set up."""
    return _key("ANTHROPIC_API_KEY", KEY_FILE)


def triqai_key():
    return _key("TRIQAI_API_KEY", TRIQAI_KEY_FILE)


def providers():
    """[(name, classify function, key)] for the services set up, in the order they are tried."""
    out = []
    if triqai_key():
        out.append(("Triqai", classify_triqai, triqai_key()))
    if api_key():
        out.append(("Claude", classify, api_key()))
    return out


def provider_names():
    return [p[0] for p in providers()]


def needs_lookup(entry, names=None):
    """True when a merchant has no result yet, or was unsure and a service it hasn't tried is now set up."""
    if not isinstance(entry, dict):
        return True
    if entry.get("c"):
        return False
    tried = entry.get("tried") or ([entry["by"]] if entry.get("by") else [])
    return any(n not in tried for n in (provider_names() if names is None else names))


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
    os.makedirs(os.path.dirname(LOOKUPS), exist_ok=True)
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


# Card network merchant category codes (MCC) to dashboard categories, same ranges as index.html.
MCC = [(5411, 5411, "Groceries"), (5422, 5499, "Groceries"), (5921, 5921, "Groceries"), (5811, 5814, "Dining"),
       (5541, 5542, "Transport"), (5172, 5172, "Transport"), (7511, 7549, "Transport"), (4111, 4131, "Transport"),
       (4784, 4784, "Transport"), (4789, 4789, "Transport"), (3000, 3299, "Travel"), (4511, 4511, "Travel"),
       (3351, 3441, "Travel"), (7011, 7012, "Travel"), (4722, 4722, "Travel"), (4411, 4411, "Travel"),
       (6300, 6399, "Insurance"), (4812, 4816, "Utilities"), (4899, 4899, "Subscriptions"), (4900, 4900, "Utilities"),
       (5815, 5818, "Subscriptions"), (5912, 5912, "Health"), (8011, 8099, "Health"), (7941, 7941, "Fitness"),
       (7997, 7997, "Fitness"), (5940, 5941, "Fitness"), (7230, 7230, "Personal"), (7298, 7298, "Personal"),
       (7832, 7841, "Entertainment"), (7922, 7922, "Entertainment"), (7991, 7996, "Entertainment"),
       (7999, 7999, "Entertainment"), (8211, 8299, "Education"), (8398, 8398, "Gifts"), (5200, 5261, "Home"),
       (5712, 5722, "Home"), (7210, 7217, "Home"), (5300, 5399, "Shopping"), (5600, 5699, "Shopping"),
       (5732, 5734, "Shopping"), (5942, 5999, "Shopping")]
NAME_HINTS = [(r"grocer|supermarket|liquor", "Groceries"),
              (r"restaurant|cafe|coffee|\bbars?\b|\bpubs?\b|bakery|fast food|dining|ice cream", "Dining"),
              (r"parking|transit|fuel|gas station|taxi|\bride", "Transport"),
              (r"airline|flight|hotel|lodging|ferry|travel", "Travel"), (r"gym|fitness", "Fitness"),
              (r"hardware|home improvement|laundry|dry clean", "Home"), (r"cinema|theat|concert|nightclub|entertain|amusement|museum", "Entertainment"),
              (r"pharmac|doctor|dental|medical|health", "Health"), (r"subscription|software|streaming", "Subscriptions"),
              (r"cloth|apparel|retail|shop|store|electronics", "Shopping")]


def _triqai_category(cat):
    """Map a Triqai category path to a dashboard category, or None."""
    for level in ("primary", "secondary", "tertiary"):
        c = cat.get(level) or {}
        mcc = ((c.get("code") or {}).get("mcc")) or 0
        for a, b, name in MCC:
            if a <= mcc <= b:
                return name
    names = " ".join(str((cat.get(l) or {}).get("name") or "") for l in ("primary", "secondary", "tertiary")).lower()
    for pat, name in NAME_HINTS:
        if re.search(pat, names):
            return name
    return None


def classify_triqai(desc, key):
    """Ask Triqai what desc is. Returns (category or None, short reason)."""
    desc = re.sub(r"\s+", " ", str(desc)).strip()[:256]
    body = {"title": desc, "country": TRIQAI_COUNTRY, "type": "expense"}
    req = urllib.request.Request(TRIQAI_API + "/transactions/enrich", data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"content-type": "application/json", "x-api-key": key, "user-agent": USER_AGENT,
                                          # one key per lookup, so a retry isn't charged twice (Triqai refuses a reused key)
                                          "idempotency-key": "fin-" + uuid.uuid4().hex})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(int(e.headers.get("retry-after") or 0) or 5 * (attempt + 1))
                continue
            msg = {401: "the key was refused", 402: "no lookups left on the Triqai plan this month"}.get(e.code)
            raise RuntimeError(f"Triqai error {e.code}: {msg or e.read().decode('utf-8', 'replace')[:200]}") from None
        except urllib.error.URLError as e:
            if attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"Could not reach Triqai: {e.reason}") from None
    data = res.get("data") or {}
    tx = data.get("transaction") or {}
    cat = tx.get("category") or {}
    merchant = next((e.get("data", {}).get("name") for e in data.get("entities", [])
                     if e.get("type") == "merchant" and isinstance(e.get("data"), dict)), None)
    label = " / ".join(str((cat.get(l) or {}).get("name")) for l in ("primary", "secondary") if cat.get(l))
    why = ", ".join(x for x in (merchant, label) if x)[:80] or "not sure"
    conf = min(((cat.get("confidence") or {}).get("value") or 0), ((tx.get("confidence") or {}).get("value") or 0))
    # Triqai keeps each enriched transaction in your account; remove it so it holds nothing of yours.
    tid = (res.get("meta") or {}).get("transactionId")
    if tid and re.fullmatch(r"[0-9a-fA-F-]{36}", tid):
        try:
            urllib.request.urlopen(urllib.request.Request(f"{TRIQAI_API}/transactions/{tid}", method="DELETE",
                                                          headers={"x-api-key": key, "user-agent": USER_AGENT}), timeout=30).close()
        except Exception:
            pass
    mapped = _triqai_category(cat)
    if res.get("success") and not res.get("partial") and conf >= TRIQAI_MIN_CONFIDENCE and mapped in CATEGORIES:
        return mapped, why
    return None, why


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
    """Look up [{"k": merchant key, "desc": description}] that need it; save after each one."""
    provs = providers()
    if not provs:
        return 0
    done = 0
    for it in items:
        k = it["k"]
        if PERSON_PAYMENT.search(it["desc"]) or PERSON_PAYMENT.search(k):
            continue
        entry = load().get(k)
        if not needs_lookup(entry, [p[0] for p in provs]):
            continue
        tried = list((entry or {}).get("tried") or ([entry["by"]] if entry and entry.get("by") else []))
        cat, why, by = None, (entry or {}).get("why") or "not sure", None
        for name, fn, key in provs:
            if name in tried:
                continue
            try:
                cat, why = fn(it["desc"], key)
            except RuntimeError as e:
                log(str(e))
                return done
            tried.append(name)
            by = name
            if cat:
                break
        data = load()  # pick up anything written meanwhile
        data[k] = {"c": cat, "why": why, "at": time.strftime("%Y-%m-%d"), "by": by, "tried": tried}
        save(data)
        done += 1
    return done


def main():
    if "--list" in sys.argv:
        data = load()
        for k, v in sorted(data.items(), key=lambda kv: (kv[1].get("c") is None, kv[0])):
            print(f"{k:32} {v.get('c') or '(left in Other)':14} {v.get('by') or '':22} {v.get('why', '')}")
        print(f"\n{sum(1 for v in data.values() if v.get('c'))} sorted, {sum(1 for v in data.values() if not v.get('c'))} left in Other.")
        names = provider_names()
        print("Lookups are " + ("on, using " + " then ".join(names) + "." if names else "off: no triqai.key or anthropic.key in the keys folder."))
        return
    print(__doc__)


if __name__ == "__main__":
    main()
