#!/usr/bin/env bash
# Commit a folder from the private checkout back to a branch of the private repo, with the token in an
# HTTP header (never in a URL, .git/config or the log). Retries with a rebase when another run pushed first.
#   push_private.sh <src-dir> <branch> <message> <path>...
set -euo pipefail
src=$1 branch=$2 message=$3; shift 3
auth="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$SOURCE_TOKEN" | base64 | tr -d '\n')"
cd "$src"
git config user.name "ios-build-runner"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -- "$@"
if git diff --cached --quiet; then echo "nothing to push"; exit 0; fi
git commit --quiet -m "$message"
for i in 1 2 3 4; do
  if git -c http.extraheader="$auth" pull --quiet --rebase origin "$branch" >/dev/null 2>&1 \
     && git -c http.extraheader="$auth" push --quiet origin "HEAD:$branch" >/dev/null 2>&1; then
    echo "pushed to the private repo"; exit 0
  fi
  sleep 5
done
echo "::error::could not push to the private repo"; exit 1
