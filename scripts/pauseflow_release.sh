#!/usr/bin/env bash
# PauseFlow only: archive Prod from the current folder and upload it to App Store Connect. Never submits for review.
#   pauseflow_release.sh <work_dir> <build number>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
W=$1 BUILD=$2
mkdir -p "$W"
KC="$W/ci.keychain-db"
printf '%s' "$ASC_KEY_CONTENT_BASE64" | base64 --decode > "$W/AuthKey.p8"; chmod 600 "$W/AuthKey.p8"
cleanup() {
  python3 "$here/pauseflow_signing.py" revoke "$W/sign" || echo "!! could not remove the temporary certificate or profiles"
  security delete-keychain "$KC" >/dev/null 2>&1 || true
  rm -rf "$W/AuthKey.p8" "$W"/sign/*.key "$W"/sign/*.p12
}
trap cleanup EXIT

# Each signed target gets its own profile through a variable; package targets get none.
python3 - <<'PY'
import re
s = open("project.yml").read()
for suffix, var in (("", "APP"), (".monitor", "MONITOR"), (".shieldconfig", "SHIELDCONFIG"), (".shieldaction", "SHIELDACTION")):
    s, n = re.subn(r"(?m)^( +)PRODUCT_BUNDLE_IDENTIFIER: \$\(APP_BUNDLE_IDENTIFIER\)" + re.escape(suffix) + "$",
                   lambda m: m.group(0) + f"\n{m.group(1)}PROVISIONING_PROFILE_SPECIFIER: $(PF_PROFILE_{var})", s)
    assert n == 1, (suffix, n)
open("project.yml", "w").write(s)
PY
command -v xcodegen >/dev/null || brew install xcodegen
xcodegen generate

python3 "$here/pauseflow_signing.py" create "$W/sign"
KCPASS=$(openssl rand -hex 16); P12PASS=$(openssl rand -hex 16)
security create-keychain -p "$KCPASS" "$KC"
security set-keychain-settings -lut 3600 "$KC"
security unlock-keychain -p "$KCPASS" "$KC"
openssl x509 -inform DER -in "$W/sign/dist.cer" -out "$W/sign/dist.pem"
openssl pkcs12 -export -legacy -inkey "$W/sign/dist.key" -in "$W/sign/dist.pem" -out "$W/sign/dist.p12" -passout "pass:$P12PASS" 2>/dev/null \
  || openssl pkcs12 -export -inkey "$W/sign/dist.key" -in "$W/sign/dist.pem" -out "$W/sign/dist.p12" -passout "pass:$P12PASS"
security import "$W/sign/dist.p12" -k "$KC" -P "$P12PASS" -T /usr/bin/codesign -T /usr/bin/security
security set-key-partition-list -S apple-tool:,apple: -s -k "$KCPASS" "$KC" >/dev/null
# shellcheck disable=SC2046
security list-keychains -d user -s "$KC" $(security list-keychains -d user | tr -d '"')
P="$HOME/Library/MobileDevice/Provisioning Profiles"; mkdir -p "$P"
for f in "$W"/sign/*.mobileprovision; do
  security cms -D -i "$f" > "$W/p.plist"
  cp "$f" "$P/$(plutil -extract UUID raw -o - "$W/p.plist").mobileprovision"
  /usr/libexec/PlistBuddy -c "Print :Entitlements:com.apple.developer.family-controls" "$W/p.plist" >/dev/null || { echo "no Family Controls in $f"; exit 1; }
done
CERT=$(openssl x509 -in "$W/sign/dist.pem" -noout -fingerprint -sha1 | sed 's/.*=//; s/://g')
name() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]]["name"])' "$W/sign/profiles.json" "$1"; }

xcodebuild archive -project PauseFlow.xcodeproj -scheme PauseFlow -configuration Release-Prod \
  -destination 'generic/platform=iOS' -archivePath "$W/App.xcarchive" \
  CODE_SIGN_STYLE=Manual CODE_SIGN_IDENTITY="$CERT" CURRENT_PROJECT_VERSION="$BUILD" \
  PF_PROFILE_APP="$(name APP)" PF_PROFILE_MONITOR="$(name MONITOR)" \
  PF_PROFILE_SHIELDCONFIG="$(name SHIELDCONFIG)" PF_PROFILE_SHIELDACTION="$(name SHIELDACTION)"

APP="$W/App.xcarchive/Products/Applications/PauseFlow.app"
for b in "$APP" "$APP"/PlugIns/*.appex; do
  i="$b/Info.plist"
  echo "$(plutil -extract CFBundleIdentifier raw -o - "$i") $(plutil -extract CFBundleShortVersionString raw -o - "$i") ($(plutil -extract CFBundleVersion raw -o - "$i"))"
  codesign -d --entitlements - --xml "$b" 2>/dev/null > "$W/e.plist"
  /usr/libexec/PlistBuddy -c "Print :com.apple.developer.family-controls" -c "Print :com.apple.security.application-groups" "$W/e.plist"
done
[ "$(ls -d "$APP"/PlugIns/*.appex | wc -l | tr -d ' ')" = 3 ] || { echo "expected 3 extensions"; exit 1; }

python3 - "$W" "$CERT" <<'PY'
import json, plistlib, sys
w, cert = sys.argv[1:]
prof = json.load(open(w + "/sign/profiles.json"))
plistlib.dump({"method": "app-store-connect", "destination": "upload", "teamID": "AP58YLHQ2S", "signingStyle": "manual",
               "signingCertificate": cert, "provisioningProfiles": {p["bundle"]: p["name"] for p in prof.values()},
               "manageAppVersionAndBuildNumber": False, "uploadSymbols": True}, open(w + "/export.plist", "wb"))
PY
xcodebuild -exportArchive -archivePath "$W/App.xcarchive" -exportOptionsPlist "$W/export.plist" -exportPath "$W/export" \
  -authenticationKeyPath "$W/AuthKey.p8" -authenticationKeyID "$ASC_KEY_ID" -authenticationKeyIssuerID "$ASC_ISSUER_ID"
echo "Uploaded build $BUILD"
