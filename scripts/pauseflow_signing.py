#!/usr/bin/env python3
"""PauseFlow only: a temporary distribution certificate and one App Store profile per signed bundle, removed after the upload.
  create DIR | revoke DIR"""
import base64, json, subprocess, sys, time
from pathlib import Path

from asc_pauseflow import BUNDLE, Refused, call

TARGETS = {"APP": BUNDLE, "MONITOR": BUNDLE + ".monitor", "SHIELDCONFIG": BUNDLE + ".shieldconfig", "SHIELDACTION": BUNDLE + ".shieldaction"}


def create(out):
    out.mkdir(parents=True, exist_ok=True)
    ids = {}
    for name, identifier in TARGETS.items():
        found = call("GET", f"/v1/bundleIds?filter[identifier]={identifier}")["data"]
        ids[name] = next((b["id"] for b in found if b["attributes"]["identifier"] == identifier), None) or sys.exit("not registered: " + identifier)
    subprocess.run(["openssl", "genrsa", "-out", str(out / "dist.key"), "2048"], check=True, capture_output=True)
    subprocess.run(["openssl", "req", "-new", "-key", str(out / "dist.key"), "-out", str(out / "dist.csr"), "-subj", "/CN=CI/O=iletai/C=VN"],
                   check=True, capture_output=True)
    cert = None
    for kind in ("IOS_DISTRIBUTION", "DISTRIBUTION"):
        try:
            cert = call("POST", "/v1/certificates", {"data": {"type": "certificates", "attributes": {
                "certificateType": kind, "csrContent": (out / "dist.csr").read_text()}}})["data"]
            break
        except Refused as e:
            print(kind, "refused:", str(e)[:400])
    if cert is None:
        sys.exit("no distribution certificate")
    (out / "cert_id").write_text(cert["id"])
    (out / "dist.cer").write_bytes(base64.b64decode(cert["attributes"]["certificateContent"]))
    profiles = {}
    for name, identifier in TARGETS.items():
        prof = call("POST", "/v1/profiles", {"data": {"type": "profiles",
            "attributes": {"name": f"PauseFlow CI {name} {int(time.time())}", "profileType": "IOS_APP_STORE"},
            "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": ids[name]}},
                              "certificates": {"data": [{"type": "certificates", "id": cert["id"]}]}}}})["data"]
        (out / f"{name}.mobileprovision").write_bytes(base64.b64decode(prof["attributes"]["profileContent"]))
        profiles[name] = {"id": prof["id"], "name": prof["attributes"]["name"], "bundle": identifier}
        (out / "profiles.json").write_text(json.dumps(profiles))
        print("profile", prof["attributes"]["name"])


def revoke(out):
    if (out / "profiles.json").exists():
        for item in json.loads((out / "profiles.json").read_text()).values():
            call("DELETE", f"/v1/profiles/{item['id']}")
        print("temporary profiles deleted")
    if (out / "cert_id").exists():
        call("DELETE", "/v1/certificates/" + (out / "cert_id").read_text())
        print("temporary certificate revoked")


{"create": create, "revoke": revoke}[sys.argv[1]](Path(sys.argv[2]))
