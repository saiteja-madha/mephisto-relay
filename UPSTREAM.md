# Extension upstream baseline

- Repository: https://github.com/AlexPetrusca/Mephisto.git
- Branch: `master`
- Baseline commit: `d158cc4c046dddc7f54148c49879fe090b53842c` (`add flex png`)
- Verified against upstream `HEAD` and `master` with `git ls-remote` on 2026-09-20.
- This commit is already an ancestor of the relay repository; it is the extension baseline, not a relay release.
- `origin` is the relay fork: https://github.com/saiteja-madha/mephisto-relay.git

## Reuse boundary

The extension remains the source of the browser selectors and the remote Stockfish
HTTP service. `src/scripts/chesscom-adapter.js` extracts the extension's DOM access
and is loaded by both `manifest.json` / `content-script.js` and the Playwright relay.
`server/engine_client.py` calls the existing `src/scripts/remote-engine.py` service;
the mobile app does not run a second chess engine.

The relay currently reconstructs positions with python-chess and invokes the
shared remote engine itself. It does **not** forward the extension's displayed
analysis or inherit its popup settings, local WASM engine, or auto-click behavior.
Compute time and UCI settings are configured on the relay/remote engine. Mobile
owns only session controls, event consumption, board presentation, and Live Activities.

Existing changes to upstream extension files are limited to loading/delegating to
the shared adapter and remote-engine reliability changes (serialization, restart,
health endpoint). This validation pass changes only mobile and relay files.

## Comparing future upstream changes

Add the upstream remote once if it is absent; keep `origin` pointing to the fork:

```bash
git remote add upstream https://github.com/AlexPetrusca/Mephisto.git
git fetch upstream
git log --oneline d158cc4c046dddc7f54148c49879fe090b53842c..upstream/master
git diff d158cc4c046dddc7f54148c49879fe090b53842c upstream/master -- src manifest.json lib res
git diff d158cc4c046dddc7f54148c49879fe090b53842c HEAD -- src manifest.json
```

Review selector and engine protocol changes against the shared adapter and relay
client before merging upstream. Keep this baseline until an upstream update is
actually integrated and tested, then record the new full commit hash.
