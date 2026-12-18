#!/usr/bin/env python3
"""Weekly link check for the IELTS free tests directory.

Reads data.js, checks every URL (main link + per-part links), and writes
links_status.js:  window.LINKS={checked:"YYYY-MM-DD", dead:{url:"404"}, ...}

Rules (to avoid marking working sites as dead):
- 2xx/3xx                       -> ok
- 401/403/429/503, Cloudflare   -> "blocked" (site refuses bots; NOT dead)
- 404/410, DNS error, refused   -> failure; marked dead only after 2 checks in a row
- timeouts / other errors       -> "unsure"; never marked dead on their own
"""
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data.js")
OUT = os.path.join(ROOT, "links_status.js")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TIMEOUT = 25
WORKERS = 12
HARD = {404, 410}
SOFT = {401, 403, 405, 406, 429, 451, 503, 999}


def load_rows():
    s = open(DATA, encoding="utf-8").read()
    return json.loads(s[s.index("["): s.rindex("]") + 1])


def load_prev():
    if not os.path.exists(OUT):
        return {}
    s = open(OUT, encoding="utf-8").read()
    try:
        return json.loads(s[s.index("{"): s.rindex("}") + 1])
    except Exception:
        return {}


def urls_of(rows):
    out = set()
    for r in rows:
        out.add(r[4])
        if len(r) > 13 and r[13]:
            for _label, u in r[13]:
                out.add(u)
    return sorted(u for u in out if u.startswith("http"))


def fetch(url, method):
    req = urllib.request.Request(url, method=method, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as r:
        return r.status


def check(url):
    for attempt in range(2):
        try:
            try:
                code = fetch(url, "HEAD")
            except urllib.error.HTTPError as e:
                if e.code in (403, 404, 405, 501):
                    code = fetch(url, "GET")  # many sites reject HEAD only
                else:
                    raise
            return url, "ok", str(code)
        except urllib.error.HTTPError as e:
            if e.code in HARD:
                return url, "fail", str(e.code)
            if e.code in SOFT:
                return url, "blocked", str(e.code)
            if attempt == 0:
                time.sleep(3)
                continue
            return url, "unsure", str(e.code)
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, socket.gaierror):
                return url, "fail", "dns"
            if isinstance(reason, ConnectionRefusedError):
                return url, "fail", "refused"
            if attempt == 0:
                time.sleep(3)
                continue
            return url, "unsure", type(reason).__name__
        except Exception as e:  # timeouts, ssl, etc.
            if attempt == 0:
                time.sleep(3)
                continue
            return url, "unsure", type(e).__name__
    return url, "unsure", "?"


def main():
    rows = load_rows()
    urls = urls_of(rows)
    prev = load_prev()
    prev_fail = prev.get("fail", {})
    print(f"checking {len(urls)} urls", file=sys.stderr)
    res = {}
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        for url, st, code in ex.map(check, urls):
            res[url] = (st, code)

    dead, fail, blocked, unsure = {}, {}, {}, {}
    for url, (st, code) in res.items():
        if st == "fail":
            fail[url] = code
            if url in prev_fail or url in prev.get("dead", {}):
                dead[url] = code          # failed twice in a row
        elif st == "blocked":
            blocked[url] = code
        elif st == "unsure":
            unsure[url] = code

    out = {
        "checked": dt.date.today().isoformat(),
        "total": len(urls),
        "ok": sum(1 for v in res.values() if v[0] == "ok"),
        "dead": dead,
        "fail": fail,
        "blocked": blocked,
        "unsure": unsure,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("window.LINKS=" + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(json.dumps({k: (len(v) if isinstance(v, dict) else v) for k, v in out.items()}), file=sys.stderr)


if __name__ == "__main__":
    main()
