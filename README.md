# ios-build-runner


## What runs here
`Build` (`.github/workflows/build.yml`, `workflow_dispatch`): `repo` (must be in `allowed-repos.txt`), `ref`, `task`:
- `test`: xcodegen, SwiftLint `--strict`, `xcodebuild test` on the `<Repo>-Dev` scheme.
- `screenshots`: the app's `scripts/screenshots.sh` for `locale`, then commits `appstore/raw/<locale>` to `ref` in the private repo.
- `gallery`: `UIGalleryTests`, thumbnails pushed to the private repo's `ui-gallery` branch.

Results: a commit status `runner/<task>` on the private commit, the full log on the private `runner-logs` branch (`runs/<run id>/`). This repo's own log shows pass/fail lines only.

`Apple shell` (`.github/workflows/apple-shell.yml`, `workflow_dispatch`): `repo`, `ref`, `minutes`. A Linux runner with the private app and fastlane, plus an upterm SSH session that only the repo owner's GitHub SSH keys can join. The owner connects from their phone and runs `scripts/asc/create_app.sh`, typing the Apple ID password and 2FA code themselves. The log shows the SSH line (no use without the owner's key), never what is typed. Optional secrets `APPLE_ID` and `FASTLANE_PASSWORD` keep the password off the upterm relay.

`App Store Connect` (`.github/workflows/asc.yml`, `workflow_dispatch`): `repo`, `ref`, `command` (`check`, `iap`, `testflight`, `next-build` run the app's `scripts/asc/asc_api.py`; `status`, `metadata`, `screenshots`, `products`, `pricing`, `build` run its `scripts/asc/asc_store.py`) with the owner's API key (secrets `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_KEY_CONTENT_BASE64`). Output goes to the private `runner-logs` branch, the result to commit status `runner/asc-<command>`. It never submits anything for review.

`Release to TestFlight` (`.github/workflows/release.yml`, `workflow_dispatch`): `repo`, `ref`. Runs the app's `scripts/asc/release.sh` on macOS with the same API key: archive, temporary distribution certificate (revoked at the end), upload. Full log on `runner-logs`, result in commit status `runner/release`. It never submits for review.

`Render figures` (`.github/workflows/render.yml`, `workflow_dispatch`): `repo`, `ref`, `frames`, `shards`, `only`. Renders the app's exercise figures with its `tools/anatomy/studio.py` (Blender as a Python module) on Linux runners, encodes them on macOS with `tools/anatomy/encode.swift` (HEVC with alpha) and commits `App/Resources/Figures` to `ref`. Frames travel over short-lived `render/frames-<n>` branches of the private repo, never as artifacts here.

`Record voices` (`.github/workflows/voices.yml`, `workflow_dispatch`): `repo`, `ref`, `shards`, `out`. Runs the app's `scripts/audio/world.py record` on Linux runners side by side, then packs the takes and commits them to `ref`. Takes travel over short-lived `voices/part-<n>` branches of the private repo, never as artifacts here.

`Check microCMS keys` (`.github/workflows/cms-check.yml`, `workflow_dispatch`): reads each app's version file with its GET-only key and prints only whether it could.

## Rules (this repo is public)
- No app source, screenshots, logs or artifacts are stored or uploaded here.
- One secret: `SOURCE_TOKEN`, a fine-grained token limited to the repos in `allowed-repos.txt` with Contents read/write and Commit statuses read/write. GitHub masks it in logs.
- Only people with write access to this repo can dispatch it; forks and pull requests never run it.
- App Store Connect API calls run here with the owner's key (`asc.yml`); TestFlight uploads run here too (`release.yml`); submits for review do not. The Apple shell holds no Apple ID credentials unless the owner sets them.

## Dispatch
```bash
gh api -X POST repos/iletai/ios-build-runner/actions/workflows/build.yml/dispatches \
  -f ref=develop -f inputs[repo]=iletai/SoDanhThiep -f inputs[ref]=feature/vivid-ui -f inputs[task]=screenshots -f inputs[locale]=vi
```

Proprietary. All rights reserved.
