<p align="center">
  <img src="res/mephisto_banner_lowercase.png" alt="Mephisto" width="620">
</p>

<h1 align="center">Mephisto Relay</h1>

<p align="center">
  Live, turn-aware Stockfish analysis on the web, Safari Picture in Picture, iPhone, Lock Screen, and Dynamic Island.
</p>

<p align="center">
  <a href="server/README.md">Relay server</a> ·
  <a href="mobile/README.md">iOS client</a> ·
  <a href="src/README.md">Browser extension</a> ·
  <a href="LICENSE">License</a>
</p>

Mephisto Relay watches an authenticated Chess.com game in a dedicated Chromium session, reconstructs each new
position, analyzes it with Stockfish, and streams the result to connected clients. Recommendations are labeled
from the selected player's perspective, with a blue best-move arrow and red expected-response arrow.

> [!NOTE]
> This project is intended for personal development and analysis. Follow the rules of the chess platform and
> event in which you use it.

## See it in action

<table align="center">
  <tr>
    <td width="33%" align="center"><strong>Relay setup</strong></td>
    <td width="33%" align="center"><strong>Native iOS analysis</strong></td>
    <td width="33%" align="center"><strong>Dynamic Island</strong></td>
  </tr>
  <tr>
    <td align="center"><img src="mobile/docs/screenshots/setup.png" alt="iOS relay setup" width="310"></td>
    <td align="center"><img src="mobile/docs/screenshots/analysis.png" alt="Mephisto Relay analysis on iPhone" width="310"></td>
    <td align="center"><img src="mobile/docs/screenshots/dynamic-island.png" alt="Chess analysis in Dynamic Island" width="310"></td>
  </tr>
</table>

<p align="center">
  <img src="server/docs/screenshots/live-monitor.png" alt="Mephisto Relay web monitor" width="900">
</p>

## Highlights

- Dedicated Playwright/Chromium monitoring session with reusable Chess.com login state.
- Local Stockfish analysis managed by the relay, with optional remote-engine HTTP support.
- Named Server-Sent Events with reconnection, heartbeats, and latest-state recovery.
- Responsive web monitor with versioned, self-contained SVG boards.
- Server-rendered live video for browser Picture in Picture, with a standalone simulated stream for testing.
- Expo iOS client with native piece assets, smooth updates, player-only mode, and session refresh.
- ActivityKit Live Activity for the Lock Screen and Dynamic Island.
- Original Manifest V3 browser-extension implementation retained for reference and standalone use.

## Architecture

```mermaid
flowchart LR
    GAME["Chess.com game"] --> BROWSER["Persistent Chromium"]
    BROWSER --> MONITOR["Playwright monitor"]
    MONITOR --> ENGINE["Stockfish: local or remote HTTP"]
    ENGINE --> RELAY["Flask sessions + SSE"]
    RELAY --> WEB["Web monitor"]
    RELAY --> HLS["H.264 / HLS video"] --> PIP["Safari Picture in Picture"]
    RELAY --> IOS["Expo iOS app"]
    IOS --> LIVE["Lock Screen + Dynamic Island"]
```

## Quick start

Requirements: Python 3.11+, Node.js, Playwright Chromium, and Stockfish.

```bash
python3 -m venv server/.venv
source server/.venv/bin/activate
pip install -r server/requirements.txt
playwright install chromium
```

Sign in once with `python server/scripts/first_login.py` (stop monitoring first),
then start the relay from the repository root:

```bash
python -m server.app
```

The relay launches a muted, headless browser and Stockfish when needed. Use
`MEPHISTO_BROWSER_MODE=headed python -m server.app` to show Chromium. For phone
access, also set `MEPHISTO_HOST=0.0.0.0`. See [server/README.md](server/README.md)
for login, troubleshooting, and remote engine options.

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). For browser Picture in Picture, start a relay session,
open its live video link, start playback, and activate Picture in Picture in Safari.

To test the video without a Chess.com account or chess engine, use the standalone simulated stream:

```bash
pip install -r server/video-requirements.txt
MEPHISTO_HOST=0.0.0.0 python -m server.video
```

Open `/watch/test` at the server address. See the [video setup and API guide](server/README.md#safari-picture-in-picture-prototype).

For the optional native iOS development build:

```bash
cd mobile
pnpm install
pnpm ios
```

The iPhone must use the Mac's LAN address, such as `http://192.168.1.20:8080`, rather than `127.0.0.1`.

## Documentation

| Component         | Documentation                        | Purpose                                                           |
| ----------------- | ------------------------------------ | ----------------------------------------------------------------- |
| Relay and web UI  | [server/README.md](server/README.md) | Authentication, services, API, configuration, and troubleshooting |
| iOS application   | [mobile/README.md](mobile/README.md) | Device builds, LAN setup, Live Activities, and validation         |
| Browser extension | [src/README.md](src/README.md)       | Original extension architecture, engines, and optional automation |

## Tests

```bash
server/.venv/bin/python -m unittest discover -s server/tests -v

cd mobile
pnpm typecheck
pnpm test
```

Authenticated browser state under `server/.auth/` is private and ignored by Git. Never commit cookies, storage
state, account information, or unsanitized authenticated URLs.

Mephisto Relay is derived from and reuses parts of the
[original Mephisto browser extension](https://github.com/AlexPetrusca/Mephisto).

## Upstream maintenance

The extension baseline is `d158cc4c046dddc7f54148c49879fe090b53842c` from
[AlexPetrusca/Mephisto](https://github.com/AlexPetrusca/Mephisto).
See [UPSTREAM.md](UPSTREAM.md) for the verified commit, reuse boundary, and future comparison commands.
