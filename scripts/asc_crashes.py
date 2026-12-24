#!/usr/bin/env python3
"""Read-only: crash logs and tester feedback of the apps on the App Store Connect account.

Prints to stdout, which asc-crashes.yml sends to a PRIVATE repo only. Tester names and emails are never printed.
  asc_crashes.py [since=2026-12-24T00:00] [app id or bundle id ...]     no app = every app on the account
With since=, it asks Apple every 30 seconds for up to 10 minutes until a crash or feedback newer than that shows up
(Apple's list lags behind what testers send), then prints as usual.
"""
import base64, concurrent.futures, json, os, sys, time, urllib.error, urllib.parse, urllib.request
import jwt

BASE = "https://api.appstoreconnect.apple.com"
KEY = base64.b64decode(os.environ["ASC_KEY_CONTENT_BASE64"]).decode()
problems = []


def get(path, accept="application/json", **params):
    url = path if path.startswith("http") else BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        now = int(time.time())
        token = jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 600,
                            "aud": "appstoreconnect-v1"}, KEY, algorithm="ES256",
                           headers={"kid": os.environ["ASC_KEY_ID"]})
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "Accept": accept})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(5 * (attempt + 1)); continue
            try:
                detail = "; ".join(x.get("detail", x.get("title", "")) for x in json.loads(body)["errors"])
            except Exception:
                detail = body[:200]
            raise RuntimeError(f"HTTP {e.code}: {detail}")


def pages(path, **params):
    doc = get(path, **params)
    while True:
        yield doc
        nxt = doc.get("links", {}).get("next")
        if not nxt:
            return
        doc = get(nxt)


def attempt(label, fn):
    try:
        return fn()
    except Exception as e:  # reported at the end, so an unread place is never mistaken for an empty one
        problems.append(f"{label}: {e}")
        print(f"  !! could not read {label}: {e}")
        return None


HIDE = {"email", "firstName", "lastName"}


def feedback(app, kind, name):
    n = 0
    for doc in pages(f"/v1/apps/{app}/{kind}", include="build", limit="50", sort="-createdDate"):
        builds = {i["id"]: i["attributes"].get("version") for i in doc.get("included", []) if i["type"] == "builds"}
        for s in doc["data"]:
            a = {k: v for k, v in s["attributes"].items() if k not in HIDE and v is not None and k != "screenshots"}
            b = (s.get("relationships", {}).get("build", {}).get("data") or {}).get("id")
            n += 1
            print(f"\n#### {name} {kind} {s['id']} build={builds.get(b, b)}")
            print(json.dumps(a, ensure_ascii=False, sort_keys=True))
            if kind == "betaFeedbackCrashSubmissions":
                log = attempt(f"{name} crash log {s['id']}",
                              lambda: get(f"/v1/betaFeedbackCrashSubmissions/{s['id']}/crashLog"))
                if log and log.get("data"):
                    print("---- BEGIN CRASH LOG"); print(log["data"]["attributes"].get("logText")); print("---- END CRASH LOG")
                else:
                    print("(no crash log attached)")
    return n


def diagnostics(app, name):
    n = 0
    doc = get("/v1/builds", **{"filter[app]": app, "sort": "-uploadedDate", "limit": "12",
                               "include": "preReleaseVersion", "fields[preReleaseVersions]": "version"})
    pre = {i["id"]: i["attributes"]["version"] for i in doc.get("included", [])}
    for b in doc["data"]:
        p = (b["relationships"].get("preReleaseVersion", {}).get("data") or {}).get("id")
        a = b["attributes"]
        print(f"  build {pre.get(p)} ({a['version']}) uploaded {a['uploadedDate']} {a['processingState']} expired={a['expired']}")
        sig = attempt(f"{name} build {a['version']} diagnostics",
                      lambda: get(f"/v1/builds/{b['id']}/diagnosticSignatures", limit="50"))
        for s in (sig or {}).get("data", []):
            n += 1
            print(f"  #### {name} diagnostic {json.dumps(s['attributes'], ensure_ascii=False)}")
            logs = attempt(f"{name} diagnostic logs {s['id']}", lambda: get(f"/v1/diagnosticSignatures/{s['id']}/logs", limit="5",
                           accept="application/vnd.apple.diagnostic-logs+json"))
            if logs:
                print(json.dumps(logs)[:60000])
    return n


def review(app, name):
    for s in get(f"/v1/apps/{app}/appStoreVersions", limit="5")["data"]:
        a = s["attributes"]
        print(f"  version {a['platform']} {a['versionString']} {a.get('appVersionState') or a.get('appStoreState')}")
    for s in get("/v1/reviewSubmissions", **{"filter[app]": app, "limit": "5"})["data"]:
        print(f"  review submission {s['attributes']}")


apps = [a for doc in pages("/v1/apps", limit="200") for a in doc["data"]]
args = sys.argv[1:]
since = next((a[6:] for a in args if a.startswith("since=")), None)
want = [a for a in args if not a.startswith("since=")]
if since:
    picked = [a["id"] for a in apps if not want or a["id"] in want or a["attributes"]["bundleId"] in want]

    def newest(app):
        found = []
        for kind in ("betaFeedbackCrashSubmissions", "betaFeedbackScreenshotSubmissions"):
            try:
                found += [d["attributes"]["createdDate"] for d in get(f"/v1/apps/{app}/{kind}", limit="1", sort="-createdDate")["data"]]
            except RuntimeError:
                pass
        return app, max(found, default="")

    stop = time.time() + 600
    while True:
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            fresh = [app for app, date in pool.map(newest, picked) if date > since]
        print(time.strftime("%H:%M:%SZ", time.gmtime()), "newer than", since, ":", fresh or "none")
        if fresh:
            want = fresh
        if fresh or time.time() > stop:
            break
        time.sleep(30)
    if not fresh:
        sys.exit(0)
summary = []
for app in apps:
    name, bundle = app["attributes"]["name"], app["attributes"]["bundleId"]
    if want and app["id"] not in want and bundle not in want:
        continue
    print(f"\n======== {name} | {bundle} | {app['id']}")
    attempt(f"{name} review state", lambda: review(app["id"], name))
    c = attempt(f"{name} TestFlight crashes", lambda: feedback(app["id"], "betaFeedbackCrashSubmissions", name))
    s = attempt(f"{name} screenshot feedback", lambda: feedback(app["id"], "betaFeedbackScreenshotSubmissions", name))
    d = attempt(f"{name} diagnostics", lambda: diagnostics(app["id"], name))
    summary.append((name, bundle, app["id"], c, s, d))
print("\n======== SUMMARY (TestFlight crashes, screenshot feedback, diagnostic signatures; None = not readable)")
for row in summary:
    print(*row, sep=" | ")
print(f"apps on the account: {len(apps)}, read: {len(summary)}")
print("problems:", *(problems or ["none"]), sep="\n  ")
sys.exit(0 if summary else 1)
