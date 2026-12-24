#!/usr/bin/env python3
"""PauseFlow only: replace the version that waits for review with a fixed build. One step per call, each reads back what it did.

  status     read-only: version, build, release type, review notes, store texts, submissions with items, products
  withdraw   take the waiting submission out of the queue (refuses any other state)
  prepare    BUILD=<number>: attach that VALID build, put the review notes from PauseFlow's main branch, open a draft with
             the version and the products listed in ITEMS (product ids, 'group')
  send       submit the open draft; refuses unless BUILD is attached
"""
import base64, json, os, sys, time, urllib.error, urllib.request

import jwt

API = "https://api.appstoreconnect.apple.com"
APP, BUNDLE = "6840297433", "com.iletai.pauseflow"
NOTES = "https://raw.githubusercontent.com/iletai/PauseFlow/main/fastlane/metadata/review_information/notes.txt"
KINDS = ("appStoreVersion", "subscriptionVersion", "subscriptionGroupVersion", "inAppPurchaseVersion")
KEY = base64.b64decode(os.environ["ASC_KEY_CONTENT_BASE64"]).decode()


class Refused(Exception):
    pass


def call(method, path, body=None):
    for attempt in range(4):
        now = int(time.time())
        token = jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 900, "aud": "appstoreconnect-v1"},
                           KEY, algorithm="ES256", headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})
        req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")
            if method == "GET" and e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise Refused(f"{method} {path} -> HTTP {e.code} {msg[:1200]}")


def patch(kind, item, attrs):
    return call("PATCH", f"/v1/{kind}/{item}", {"data": {"type": kind, "id": item, "attributes": attrs}})


def version():
    return call("GET", f"/v1/apps/{APP}/appStoreVersions?filter[platform]=IOS&limit=1")["data"][0]


def attached_build(v):
    b = call("GET", f"/v1/appStoreVersions/{v['id']}/build").get("data")
    return b and b["attributes"]["version"]


def submissions():
    return call("GET", f"/v1/reviewSubmissions?filter[app]={APP}&limit=20")["data"]


def items(sub):
    return call("GET", f"/v1/reviewSubmissions/{sub}/items?limit=50&include=" + ",".join(KINDS))


def products():
    for iap in call("GET", f"/v1/apps/{APP}/inAppPurchasesV2?limit=50")["data"]:
        yield "inAppPurchaseVersion", iap["attributes"]["productId"], iap, f"/v2/inAppPurchases/{iap['id']}/versions?limit=5"
    for g in call("GET", f"/v1/apps/{APP}/subscriptionGroups?limit=10")["data"]:
        yield "subscriptionGroupVersion", "group", g, f"/v1/subscriptionGroups/{g['id']}/versions?limit=5"
        for s in call("GET", f"/v1/subscriptionGroups/{g['id']}/subscriptions?limit=50")["data"]:
            yield "subscriptionVersion", s["attributes"]["productId"], s, f"/v1/subscriptions/{s['id']}/versions?limit=5"


def versions_of(path):
    try:
        return call("GET", path).get("data", [])
    except Refused as e:
        print("  versions not readable:", str(e)[:300])
        return []


def status():
    v = version()
    a = v["attributes"]
    print("version", a["versionString"], a.get("appStoreState"), "build", attached_build(v), "release", a.get("releaseType"),
          "earliest", a.get("earliestReleaseDate"))
    for b in call("GET", f"/v1/builds?filter[app]={APP}&sort=-uploadedDate&limit=5&include=preReleaseVersion")["data"]:
        print("build", b["attributes"]["version"], b["attributes"]["processingState"], b["attributes"]["uploadedDate"],
              "encryption", b["attributes"].get("usesNonExemptEncryption"))
    try:
        d = call("GET", f"/v1/appStoreVersions/{v['id']}/appStoreReviewDetail")["data"]
        print("contact set:", bool(d["attributes"].get("contactEmail")), "attachments:",
              [x["attributes"].get("fileName") for x in call("GET", f"/v1/appStoreReviewDetails/{d['id']}/appStoreReviewAttachments")["data"]])
        print("---- review notes\n" + (d["attributes"].get("notes") or "") + "\n---- end")
    except Refused as e:
        print("review detail:", e)
    for loc in call("GET", f"/v1/appStoreVersions/{v['id']}/appStoreVersionLocalizations")["data"]:
        print("text", json.dumps({k: x for k, x in loc["attributes"].items()}, ensure_ascii=False))
    for sub in submissions():
        print("submission", sub["id"], sub["attributes"])
        try:
            doc = items(sub["id"])
        except Refused:
            print("  items gone (closed submission)")
            continue
        for it in doc["data"]:
            print("  item", it["attributes"].get("state"),
                  {k: (it["relationships"].get(k) or {}).get("data") for k in KINDS if (it["relationships"].get(k) or {}).get("data")})
        for inc in doc.get("included", []):
            print("  included", inc["type"], inc["id"], inc["attributes"])
    for kind, pid, obj, path in products():
        print("product", kind, pid, obj["attributes"].get("state"), [(x["id"], x["attributes"].get("state")) for x in versions_of(path)])


def withdraw():
    v = version()
    state = v["attributes"]["appStoreState"]
    waiting = [s for s in submissions() if s["attributes"]["state"] == "WAITING_FOR_REVIEW"]
    if state != "WAITING_FOR_REVIEW" or len(waiting) != 1:
        sys.exit(f"nothing withdrawn: version {state}, waiting submissions {len(waiting)}")
    patch("reviewSubmissions", waiting[0]["id"], {"canceled": True})
    for _ in range(40):
        time.sleep(5)
        state = version()["attributes"]["appStoreState"]
        if state in ("PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED"):
            print("withdrawn, version is now", state)
            return status()
    sys.exit("cancel sent, version still " + state)


def prepare():
    number, wanted = os.environ["BUILD"], os.environ.get("ITEMS", "").split()
    v = version()
    if v["attributes"]["appStoreState"] not in ("PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED", "REJECTED", "METADATA_REJECTED"):
        sys.exit("version is not editable: " + v["attributes"]["appStoreState"])
    b = next((b for b in call("GET", f"/v1/builds?filter[app]={APP}&filter[version]={number}&limit=5")["data"]), None)
    if not b or b["attributes"]["processingState"] != "VALID":
        sys.exit(f"build {number} not VALID yet: {b and b['attributes']['processingState']}")
    call("PATCH", f"/v1/appStoreVersions/{v['id']}/relationships/build", {"data": {"type": "builds", "id": b["id"]}})
    if os.environ.get("RELEASE"):
        patch("appStoreVersions", v["id"], {"releaseType": os.environ["RELEASE"]})
    notes = urllib.request.urlopen(NOTES, timeout=30).read().decode().strip()
    # This build has no microCMS key, so the update check never runs: say what this build really does.
    old = "Its only network request reads a public configuration that says whether an app update is available."
    if old not in notes:
        sys.exit("review notes changed on main; look at them first")
    notes = notes.replace(old, "Apart from Apple's StoreKit, it makes no network requests.")
    d = call("GET", f"/v1/appStoreVersions/{v['id']}/appStoreReviewDetail")["data"]
    patch("appStoreReviewDetails", d["id"], {"notes": notes})
    sub = next((s for s in submissions() if s["attributes"]["state"] == "READY_FOR_REVIEW"), None)
    if sub is None:
        sub = call("POST", "/v1/reviewSubmissions", {"data": {"type": "reviewSubmissions", "attributes": {"platform": "IOS"},
                   "relationships": {"app": {"data": {"type": "apps", "id": APP}}}}})["data"]
    have = {(it["relationships"].get(k) or {}).get("data", {}).get("id") for it in items(sub["id"])["data"] for k in KINDS
            if (it["relationships"].get(k) or {}).get("data")}

    def add(kind, item, label):
        if item in have:
            return print("already in the draft:", label)
        call("POST", "/v1/reviewSubmissionItems", {"data": {"type": "reviewSubmissionItems", "relationships": {
             "reviewSubmission": {"data": {"type": "reviewSubmissions", "id": sub["id"]}},
             kind: {"data": {"type": kind + "s", "id": item}}}}})
        print("added", label)

    add("appStoreVersion", v["id"], "version")
    for kind, pid, _, path in products():
        if pid in wanted:
            open_one = next((x for x in versions_of(path) if x["attributes"].get("state") in
                             ("PREPARE_FOR_SUBMISSION", "READY_FOR_REVIEW", "DEVELOPER_REJECTED", None)), None)
            if not open_one:
                sys.exit(f"no open version of {pid}; draft left unsent")
            add(kind, open_one["id"], pid)
    status()


def send():
    v = version()
    if attached_build(v) != os.environ["BUILD"]:
        sys.exit(f"build {attached_build(v)} is attached, not {os.environ['BUILD']}; nothing sent")
    drafts = [s for s in submissions() if s["attributes"]["state"] == "READY_FOR_REVIEW"]
    if len(drafts) != 1:
        sys.exit(f"{len(drafts)} open drafts; nothing sent")
    print("submitted", patch("reviewSubmissions", drafts[0]["id"], {"submitted": True})["data"]["attributes"])
    status()


if __name__ == "__main__":
    if call("GET", f"/v1/apps/{APP}")["data"]["attributes"]["bundleId"] != BUNDLE:
        sys.exit("wrong app")
    {"status": status, "withdraw": withdraw, "prepare": prepare, "send": send}[sys.argv[1]]()
