#!/usr/bin/env python3
"""Compare the web lookup services side by side on merchants whose category you already know.

    py scripts\\compare_lookups.py              # about 40 merchants, every service you have a key for
    py scripts\\compare_lookups.py --limit 20   # fewer lookups (Triqai's free plan is 100 a month)

It picks merchants from three places:
  yours   merchants you sorted yourself (rules and one-off sorts in rules.js): the real answer key
  claude  merchants from Claude's one-time pass on 2026-12-19 (in lookups.js): a second opinion
  open    merchants still in Other, where nobody knows the answer yet: shows how many each service sorts

Each merchant's description text goes to every service set up (triqai.key, anthropic.key), exactly as the
dashboard would send it, and nothing else. Results go to data/compare_report.html (open it in a browser) and
compare_report.csv. It does not change lookups.js or rules.js. Running it again reuses earlier answers
saved in compare_cache.json, so nothing is looked up or charged twice. Uses only the Python standard library.
"""
import csv
import html
import json
import os
import random
import re
import sys
import time

import lookup_other as lo

ROOT = lo.ROOT
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "compare_cache.json")
STOP = set("ppd ccd web id pos ach debit credit purchase card payment pmt co inc llc the sq tst sp pp dd ext des indn "
           "orig recurring authorized on with".split())


# Same text cleanup and merchant key as index.html (cleanDesc, keyOf, ruleHit).
def clean_desc(d):
    d = re.sub(r"[*#]", " ", str(d or "").lower())
    d = re.sub(r"[^a-z& .'-]+", " ", d)
    return re.sub(r"\s+", " ", d).strip()


def key_of(d):
    d = re.sub(r"\b\d{1,2}/\d{1,2}(/\d{2,4})?\b.*$", "", str(d))
    d = re.sub(r"\S*\d\S*", " ", re.sub(r"[*#]", " ", d))
    w = [x for x in clean_desc(d).split(" ") if len(x) > 1 and x not in STOP and not re.fullmatch(r"[.'&-]+", x)]
    return " ".join(w[:3]) or str(d).lower()


def rule_hit(m, cd):
    return all(w in cd for w in m.split(" "))


def js_value(path, name):
    try:
        with open(os.path.join(DATA, path), encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return None
    m = re.search(r"window\." + name + r"\s*=\s*", text)
    if not m:
        return None
    val, _ = json.JSONDecoder().raw_decode(text[m.end():])
    return val


def transactions():
    feed = js_value("data.js", "FIN_DATA") or {}
    for a in feed.get("accounts", []):
        for t in a.get("transactions", []):
            desc = re.sub(r"\s+", " ", str(t.get("description") or t.get("payee") or "")).strip()
            try:
                amt = float(t.get("amount"))
            except (TypeError, ValueError):
                continue
            if desc and amt < 0 and not lo.PERSON_PAYMENT.search(desc):
                yield t.get("id"), desc


def pick(limit):
    rules = js_value("rules.js", "FIN_RULES") or []
    sorts = js_value("rules.js", "FIN_SORTS") or {}
    lookups = lo.load()
    rules = sorted(({"m": r["m"].lower(), "c": r["c"]} for r in rules if isinstance(r, dict) and r.get("m")),
                   key=lambda r: -len(r["m"]))
    yours, claude, open_, seen = {}, {}, {}, set()
    for tid, desc in transactions():
        k = key_of(desc)
        cd = clean_desc(desc)
        r = next((r for r in rules if rule_hit(clean_desc(r["m"]), cd)), None)
        truth = sorts.get(tid) or (r and r["c"])
        if truth:
            if truth in lo.CATEGORIES and k not in yours:
                yours[k] = (desc, truth)
            continue
        e = lookups.get(k)
        if e and e.get("c") and str(e.get("by", "")).startswith("Claude, one-time") and k not in claude:
            claude[k] = (desc, e["c"])
        elif (not e or not e.get("c")) and k not in open_:
            open_[k] = (desc, "")
    rnd = random.Random(7)  # same sample every run, so the cache is reused
    out = []
    for name, group, share in (("yours", yours, 0.5), ("claude", claude, 0.25), ("open", open_, 0.25)):
        keys = sorted(group)
        rnd.shuffle(keys)
        for k in keys[:max(1, round(limit * share))]:
            out.append({"k": k, "desc": group[k][0], "truth": group[k][1], "source": name})
    return out


def main():
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return 0
    limit = 40
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    provs = lo.providers()
    try:
        with open(CACHE, encoding="utf-8") as f:
            cache = json.load(f)
    except (FileNotFoundError, ValueError):
        cache = {}
    items = pick(limit)
    active = [p[0] for p in provs]
    # a service without a key is never called, but its saved answers still go in the report
    saved = [n for n in ("Triqai", "Claude") if n not in active and any(n + "|" + it["desc"] in cache for it in items)]
    if not active and not saved:
        print("No lookup service is set up yet. Put a key in keys/triqai.key and/or keys/anthropic.key (see the README), then run this again.")
        return 1
    print(f"Comparing {', '.join(active + [n + ' (saved answers)' for n in saved])} on {len(items)} merchants...")
    for i, it in enumerate(items, 1):
        for name in saved:
            if name + "|" + it["desc"] in cache:
                it[name] = cache[name + "|" + it["desc"]]
        for name, fn, key in provs:
            ck = name + "|" + it["desc"]
            if ck not in cache:
                t0 = time.time()
                try:
                    c, why = fn(it["desc"], key)
                except RuntimeError as e:
                    print(f"{name} stopped: {e}")
                    provs = [p for p in provs if p[0] != name]
                    continue
                cache[ck] = {"c": c, "why": why, "secs": round(time.time() - t0, 1)}
                with open(CACHE, "w", encoding="utf-8") as f:
                    json.dump(cache, f, indent=1)
            it[name] = cache[ck]
        print(f"  {i}/{len(items)} {it['desc']}")
    names = [n for n in ("Triqai", "Claude") if any(n in it for it in items)]

    def stats(name, source):
        rows = [it for it in items if it["source"] == source and name in it]
        sure = [it for it in rows if it[name]["c"]]
        right = [it for it in sure if it[name]["c"] == it["truth"]]
        return len(rows), len(sure), len(right)

    summary = []
    for n in names:
        a, s, r = stats(n, "yours")
        b, s2, r2 = stats(n, "claude")
        c, s3, _ = stats(n, "open")
        summary.append((n, f"{r} right, {s - r} wrong, {a - s} left unsorted (of {a})",
                        f"{r2} agree, {s2 - r2} differ, {b - s2} unsorted (of {b})", f"{s3} sorted (of {c})"))
        print(f"\n{n}:\n  your sorts:  {summary[-1][1]}\n  Claude pass: {summary[-1][2]}\n  still Other: {summary[-1][3]}")

    with open(os.path.join(DATA, "compare_report.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Merchant", "Known answer", "From"] + [x for n in names for x in (n, n + " says")])
        for it in items:
            w.writerow([it["desc"], it["truth"], it["source"]] + [x for n in names for x in ((it.get(n) or {}).get("c") or "", (it.get(n) or {}).get("why", ""))])

    e = html.escape
    src = {"yours": "Your sort", "claude": "Claude pass", "open": "Still in Other"}

    def cell(it, n):
        r = it.get(n)
        if not r:
            return "<td></td>"
        c = r["c"]
        cls = "" if not c else ("ok" if c == it["truth"] else ("bad" if it["truth"] else ""))
        return f'<td class="{cls}">{e(c or "(unsure)")}<div class="why">{e(r.get("why", ""))}</div></td>'

    rows = "".join(f"<tr><td>{e(it['desc'])}</td><td>{e(it['truth'] or '-')}<div class='why'>{src[it['source']]}</div></td>"
                   + "".join(cell(it, n) for n in names) + "</tr>" for it in items)
    head = "".join(f"<tr><td><b>{e(n)}</b></td><td>{e(a)}</td><td>{e(b)}</td><td>{e(c)}</td></tr>" for n, a, b, c in summary)
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Lookup comparison</title><style>
body{{font:15px system-ui,sans-serif;margin:24px;color:#1d2733}}table{{border-collapse:collapse;margin:12px 0 28px}}
td,th{{border-bottom:1px solid #e3e7ec;padding:6px 10px;text-align:left;vertical-align:top}}.why{{font-size:12px;color:#6a7682}}
.ok{{background:#e5f4ec}}.bad{{background:#fbe6e3}}</style></head><body>
<h1>Web lookup comparison</h1><p>{e(time.strftime('%Y-%m-%d %H:%M'))}. Green: matches the known answer. Red: confidently wrong. "(unsure)": left in Other, which is fine.
What matters most: few wrong answers on your own sorts, then how many it sorts.</p>
<table><tr><th>Service</th><th>On merchants you sorted yourself</th><th>Against Claude's one-time pass</th><th>On merchants still in Other</th></tr>{head}</table>
<table><tr><th>Merchant</th><th>Known answer</th>{''.join(f'<th>{e(n)}</th>' for n in names)}</tr>{rows}</table></body></html>"""
    with open(os.path.join(DATA, "compare_report.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print("\nWrote compare_report.html and compare_report.csv in the data folder.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
