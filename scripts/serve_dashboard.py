#!/usr/bin/env python3
"""Serve the dashboard on this computer only, and save category rules straight to data/rules.js.

Start it with windows\\open_dashboard.bat (double-click), or run:
    py scripts\\serve_dashboard.py

It listens on port 8765 of this computer only (127.0.0.1), so nothing outside this computer can reach it.
Open it at http://cream:8765/ once the hosts-file line from windows\\setup_autostart.bat is in place,
or at http://127.0.0.1:8765/ either way.
It serves just index.html, balances.html and, from data/, data.js, rules.js, balances.js and lookups.js. It never serves the SimpleFIN
access file, the triqai.key or anthropic.key files or any other file here. Uses only the Python standard library.

Optional web lookup: when triqai.key or anthropic.key is set up, the page sends the merchant descriptions
of transactions still in Other to /api/lookup, and a background thread looks them up with lookup_other.py.

    --no-browser   start (or check) the server without opening a browser tab; used at Windows login.
"""
import http.server
import json
import os
import socket
import sys
import threading
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the dashboard folder, one up from scripts
PORT = 8765
NAME = "cream"  # the friendly name; the hosts file maps it to 127.0.0.1
FILES = {"/": "index.html", "/index.html": "index.html", "/data/data.js": "data/data.js", "/data/rules.js": "data/rules.js",
         "/balances.html": "balances.html", "/data/balances.js": "data/balances.js", "/data/lookups.js": "data/lookups.js"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
HOSTS = ("127.0.0.1", "localhost", NAME)
ALLOWED_HOSTS = {f"{h}:{PORT}" for h in HOSTS}
ALLOWED_ORIGINS = {f"http://{h}:{PORT}" for h in HOSTS}
MAX_BODY = 2 * 1024 * 1024
MAX_HANDOFF = 20 * 1024 * 1024
LOG = os.path.join(ROOT, "logs", "server_log.txt")

HEADER = ("// Category rules for the Money in, money out dashboard. Keep this file in the data folder.\n"
          "// Each rule: if a description contains every word in m, its category becomes c.\n")

# Browser-saved settings (account flips, CSV transactions, and so on) belong to the address they were saved at.
# When the page first moves from 127.0.0.1 to cream, it parks a copy here (in memory only, never on disk)
# and the page at the new address picks it up once.
HANDOFF = {"data": None}

# Web lookups for merchants still in Other (see lookup_other.py). One background thread works through the queue.
LOOKUP = {"queue": [], "running": False, "done": 0, "error": None}
LOOKUP_LOCK = threading.Lock()


def lookup_worker():
    import lookup_other
    while True:
        with LOOKUP_LOCK:
            if not LOOKUP["queue"]:
                LOOKUP["running"] = False
                return
            item = LOOKUP["queue"].pop(0)
        errors = []
        try:
            LOOKUP["done"] += lookup_other.run([item], log=errors.append)
        except Exception as e:  # never let a lookup problem take the server down
            errors.append(str(e))
        if errors:
            print(errors[0])
            with LOOKUP_LOCK:
                LOOKUP["error"], LOOKUP["queue"], LOOKUP["running"] = errors[0][:300], [], False
            return


def lookup_status():
    import lookup_other
    with LOOKUP_LOCK:
        names = lookup_other.provider_names()
        return {"on": bool(names), "provider": " then ".join(names), "running": LOOKUP["running"], "pending": len(LOOKUP["queue"]),
                "done": LOOKUP["done"], "error": LOOKUP["error"]}


def queue_lookups(items):
    import lookup_other
    if not isinstance(items, list) or len(items) > 1000:
        raise ValueError("items must be a list")
    names = lookup_other.provider_names()
    if not names:
        return
    have = lookup_other.load()
    with LOOKUP_LOCK:
        queued = {i["k"] for i in LOOKUP["queue"]}
        for it in items:
            if not (isinstance(it, dict) and isinstance(it.get("k"), str) and isinstance(it.get("desc"), str)):
                raise ValueError("each item needs text k and desc")
            k = it["k"].strip()[:80]
            if k and lookup_other.needs_lookup(have.get(k), names) and k not in queued:
                LOOKUP["queue"].append({"k": k, "desc": it["desc"][:120]})
                queued.add(k)
        LOOKUP["error"] = None
        if LOOKUP["queue"] and not LOOKUP["running"]:
            LOOKUP["running"] = True
            threading.Thread(target=lookup_worker, daemon=True).start()


def name_works():
    """True when this computer's hosts file sends the friendly name to this computer."""
    try:
        return socket.gethostbyname(NAME) == "127.0.0.1"
    except OSError:
        return False


def page_url():
    return f"http://{NAME if name_works() else '127.0.0.1'}:{PORT}/"


def rules_text(rules, sorts):
    return (HEADER + "window.FIN_RULES = " + json.dumps(rules, indent=1) + ";\n"
            "// Transactions you sorted one at a time, without a rule: {transaction id: category}.\n"
            "window.FIN_SORTS = " + json.dumps(sorts, indent=1) + ";\n")


def clean(payload):
    rules, sorts = payload.get("rules"), payload.get("sorts", {})
    if not isinstance(rules, list) or not isinstance(sorts, dict):
        raise ValueError("rules must be a list and sorts an object")
    out = []
    for r in rules:
        if not (isinstance(r, dict) and isinstance(r.get("m"), str) and isinstance(r.get("c"), str)):
            raise ValueError("each rule needs text m and category c")
        out.append({"m": r["m"].strip().lower(), "c": r["c"]})
    out.sort(key=lambda r: r["m"])
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in sorts.items()):
        raise ValueError("sorts must map text to text")
    return out, dict(sorted(sorts.items()))


class Handler(http.server.BaseHTTPRequestHandler):
    def _host_ok(self):
        return self.headers.get("Host", "") in ALLOWED_HOSTS

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > limit:
            raise ValueError("bad size")
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "Forbidden")
        path = self.path.split("?", 1)[0]
        if path == "/api/ping":
            body = {"ok": True, "app": "financials", "name": NAME if name_works() else None}
            return self._send(200, json.dumps(body), "application/json")
        if path == "/api/lookup":
            return self._send(200, json.dumps(lookup_status()), "application/json")
        if path == "/api/handoff":
            data, HANDOFF["data"] = HANDOFF["data"], None  # hand it over once
            return self._send(200, json.dumps(data), "application/json")
        name = FILES.get(path)
        if not name:
            return self._send(404, "Not found")
        try:
            with open(os.path.join(ROOT, name), "rb") as f:
                body = f.read()
        except FileNotFoundError:
            # A missing data.js, rules.js or balances.js is fine: the page works without them.
            body = b"" if name.endswith(".js") else (name + " is missing").encode()
        return self._send(200, body, TYPES[os.path.splitext(name)[1]])

    def do_POST(self):
        # Only the dashboard itself, opened from this server, may save.
        if (not self._host_ok() or self.headers.get("Origin") not in ALLOWED_ORIGINS
                or self.path not in ("/api/rules", "/api/handoff", "/api/lookup")
                or not self.headers.get("Content-Type", "").startswith("application/json")):
            return self._send(403, "Forbidden")
        if self.path == "/api/lookup":
            try:
                queue_lookups(self._json_body(MAX_BODY).get("items"))
            except (ValueError, AttributeError, UnicodeDecodeError) as e:
                return self._send(400, f"Bad lookup request: {e}")
            return self._send(200, json.dumps(lookup_status()), "application/json")
        if self.path == "/api/handoff":
            try:
                data = self._json_body(MAX_HANDOFF)
                if not (isinstance(data, dict) and all(isinstance(k, str) and k.startswith("fin.")
                                                       and isinstance(v, str) for k, v in data.items())):
                    raise ValueError("expected fin.* settings")
            except (ValueError, UnicodeDecodeError) as e:
                return self._send(400, f"Bad settings: {e}")
            HANDOFF["data"] = data
            return self._send(200, '{"ok":true}', "application/json")
        try:
            rules, sorts = clean(self._json_body(MAX_BODY))
        except (ValueError, UnicodeDecodeError) as e:
            return self._send(400, f"Bad rules: {e}")
        target = os.path.join(ROOT, "data", "rules.js")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(rules_text(rules, sorts))
        os.replace(tmp, target)  # all-or-nothing, so a crash can't leave a half-written file
        return self._send(200, json.dumps({"ok": True, "rules": len(rules), "sorts": len(sorts)}), "application/json")

    def log_message(self, fmt, *args):
        pass  # keep it quiet


class Server(http.server.ThreadingHTTPServer):
    # On Windows, "reuse address" lets a second copy grab a port that is already in use, so turn it off
    # and ask for the port exclusively: a second copy then fails to start instead of fighting the first.
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def already_running():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
        with opener.open(f"http://127.0.0.1:{PORT}/api/ping", timeout=2) as r:
            return json.load(r).get("ok") is True
    except Exception:
        return False


def main():
    if sys.stdout is None:  # started hidden (pythonw): there is no window, so note problems in logs/server_log.txt
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8", buffering=1)
    no_browser = "--no-browser" in sys.argv
    if already_running():
        if not no_browser:
            webbrowser.open(page_url())
        return
    try:
        srv = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        print(f"Could not start on port {PORT}: {e}")
        if not no_browser:
            webbrowser.open(page_url())
        return
    if not no_browser:
        webbrowser.open(page_url())
    print(f"Dashboard running at {page_url()}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
