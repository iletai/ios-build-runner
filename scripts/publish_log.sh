#!/usr/bin/env bash
# Put a full build log on the private repo's runner-logs branch (newest 30 runs kept), never in this public log.
#   publish_log.sh <log-file> <task>
set -euo pipefail
log=$1 task=$2
# A key written for the build never goes along, should a build step have printed it.
keys="${GITHUB_WORKSPACE:-.}/src/Config/Secrets.xcconfig"
if [ -f "$keys" ]; then
  python3 -I - "$keys" "$log" <<'PY'
import sys
text = open(sys.argv[2], encoding="utf-8", errors="replace").read()
for line in open(sys.argv[1], encoding="utf-8"):
    value = line.partition("=")[2].strip()
    if len(value) > 7:
        text = text.replace(value, "***")
open(sys.argv[2], "w", encoding="utf-8").write(text)
PY
fi
auth="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$SOURCE_TOKEN" | base64 | tr -d '\n')"
remote="https://github.com/$REPO.git"
dir=$(mktemp -d)
git -c http.extraheader="$auth" clone --quiet --depth 1 --branch runner-logs "$remote" "$dir" >/dev/null 2>&1 || git init --quiet -b runner-logs "$dir"
cd "$dir"
mkdir -p "runs/$GITHUB_RUN_ID"
# What went wrong first, cut to a line each: long UI tests push it out of the last 4000 lines.
{ grep -E "error: |recorded an issue|Test Case .*(passed|failed)" "$log" | cut -c1-1500 | head -300 || true; echo "--- end of findings ---"; tail -n 4000 "$log"; } > "runs/$GITHUB_RUN_ID/$task.log"
(cd runs && printf '%s\n' * | sort -rn | tail -n +31 | xargs rm -rf)
git checkout --quiet --orphan flat
git add -A
git -c user.name=ios-build-runner -c user.email=41898282+github-actions[bot]@users.noreply.github.com commit --quiet -m "runner log $GITHUB_RUN_ID"
git -c http.extraheader="$auth" push --quiet --force "$remote" flat:runner-logs >/dev/null 2>&1 && echo "log on the private runner-logs branch: runs/$GITHUB_RUN_ID/$task.log"
