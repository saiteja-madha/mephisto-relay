# Relay server and web monitor

The relay is a long-running Flask and Playwright service. It launches Chromium with a persistent profile, reads
an authenticated Chess.com game, rebuilds its position, runs Stockfish locally by default, and publishes named Server-Sent Events. An existing or remote
Stockfish HTTP service remains available as an alternative. The bundled web monitor consumes the same session API as the iOS app.

![Web monitor](docs/screenshots/live-monitor.png)

## Requirements and installation

- Python 3.11 or newer
- Playwright 1.60 or newer
- A Stockfish executable (`brew install stockfish` on macOS)
- Playwright Chromium

```bash
python3 -m venv server/.venv
source server/.venv/bin/activate
pip install -r server/requirements.txt
playwright install chromium
```

## Startup sequence

### 1. Sign in once

```bash
python server/scripts/first_login.py
```

This opens a visible, muted browser using `server/.auth/chromium-profile/`. Complete
login and verification, then return to the terminal. The helper also writes a sensitive
cookie/local-storage backup at `server/.auth/chesscom-storage-state.json`; this file is
ignored by Git. Stop monitoring before running the helper because the same profile
cannot be open in two Chromium instances. The persistent profile is the source of login
state during monitoring; the backup is not automatically imported.

### 2. Start the relay

```bash
python -m server.app
```

The relay launches a single muted Chromium with the saved profile when a game starts.
It uses one tab per game, closes the browser after the last game stops, and starts it
again for the next session. Chromium runs headless by default. For a visible browser,
restart the relay with `MEPHISTO_BROWSER_MODE=headed`. Headless monitoring may encounter
Chess.com verification; use headed mode or run the login helper when needed. The browser
profile is exclusive to one process. Old CDP launcher and `PLAYWRIGHT_CDP_URL` settings
are not used by the relay.

The relay also starts the `stockfish` executable on its first analysis request and manages
its lifecycle. Install it with `brew install stockfish` on macOS, or set
`MEPHISTO_STOCKFISH_PATH` to its executable path. Open `http://127.0.0.1:8080`.

### Optional: use an HTTP engine service

Run the engine service locally or on another machine:

```bash
python src/scripts/remote-engine.py "$(which stockfish)" --option Hash:32 --option Threads:2 --port 9090
```

Then start the relay with `MEPHISTO_ENGINE_MODE=remote` and, if needed,
`MEPHISTO_ENGINE_URL=http://127.0.0.1:9090`. An explicitly set
`MEPHISTO_ENGINE_URL` also selects remote mode for compatibility with existing
setups; `MEPHISTO_ENGINE_MODE=local` overrides it. The original extension can
continue using the HTTP engine service. Secure remote connections before exposing
the service to untrusted networks.

For LAN access, set `MEPHISTO_HOST=0.0.0.0` and connect using the Mac's LAN address.

## Session lifecycle

1. `POST /api/sessions` receives a game ID or URL and the player's color.
2. Playwright opens a dedicated game tab and injects the shared Chess.com DOM adapter.
3. The monitor reconstructs FEN from SAN history and waits until the visible pieces match.
4. A changed position is published immediately; polling continues while Stockfish analyzes. If the board changes, the stale result is discarded and the newest position is analyzed next.
5. The relay publishes the FEN, evaluation, turn ownership, best move, response, and versioned SVG URLs.
6. Stopping a session closes its game tab. The last session closes Chromium; the next session relaunches it using the same profile.

The web UI can optionally show only the player's move. During the opponent's turn, this mode displays a waiting
state instead of retaining stale analysis.

## Safari Picture in Picture prototype

From the relay dashboard, **Test Picture in Picture** opens a simulated video.
Start a relay session to enable **Open live video in Picture in Picture** for
that session, its selected piece style, and player-only setting. Session creation
returns `videoUrl` alongside `eventsUrl`. The video page plays native HLS in
Safari. Tap **Start video**, then **Picture in Picture** and switch apps.

To try the simulated video without installing python-chess, Playwright, Chromium,
or Stockfish, install only the video requirements and start the standalone server:

```bash
python3 -m venv server/.venv
source server/.venv/bin/activate
pip install -r server/video-requirements.txt
MEPHISTO_HOST=0.0.0.0 python -m server.video
```

Open `http://<server-lan-ip>:8080/watch/test` in Safari. The positions change
every three seconds and the clock updates every second. The standalone server's
root redirects to `/watch/test`. The full relay dashboard at `/` also serves
the test route and `/watch/<session-id>` for real positions.

Video is rendered on the server at 5 FPS and encoded as H.264 in fragmented MP4
by the FFmpeg binary distributed with imageio-ffmpeg. Board changes appear in
the next video frame without additional movement animation. Conventional HLS
uses one-second segments and a three-segment startup buffer, so player buffering
adds latency. Low-Latency HLS is a future improvement.
Encoders start on playlist requests and stop after 90 seconds of inactivity or
when their relay session stops. Simulated playback was verified in Brave and
iPhone Safari. Real-mode position changes and video decoding were verified with
offline fixtures. Live authenticated Chess.com monitoring and end-to-end latency
remain to be checked on a physical device.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/sessions` | Start a session with `gameId` and `color` |
| `GET` | `/api/sessions/<id>/events` | Named SSE events and 15-second heartbeats |
| `GET` | `/api/sessions/<id>/latest` | Latest event for app restoration/background refresh |
| `GET` | `/api/sessions/<id>/latest.svg` | Versioned board with best move and response |
| `GET` | `/api/sessions/<id>/latest-player.svg` | Versioned player-only board |
| `GET` | `/watch/test` | Simulated browser video player |
| `GET` | `/watch/<id>` | Session video player (`theme`, `playerOnly` query options) |
| `GET` | `/stream/<id>/<theme>/index.m3u8` | Live HLS playlist and relative MP4 initialization/segment URLs |
| `GET` | `/stream/<id>/<theme>/player/index.m3u8` | Player-only HLS stream |
| `DELETE` | `/api/sessions/<id>` | Stop the session and close its game tab |

Example request:

```json
{"gameId": "123456789", "color": "white"}
```

Event types are `connecting`, `monitoring`, `analysis`, `analysis-error`, `reconnecting`, and `stopped`.

Run `python -m unittest server.tests.test_video server.tests.test_api -v` from
the repository root to check the video endpoints, decoded position changes,
player-only mode, and session lifecycle without contacting Chess.com.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `MEPHISTO_BROWSER_MODE` | `headless` | `headless` or `headed`; Chromium is muted in both modes |
| `MEPHISTO_ENGINE_MODE` | `local` | `local` or `remote`; defaults to `remote` when `MEPHISTO_ENGINE_URL` is set |
| `MEPHISTO_STOCKFISH_PATH` | `stockfish` | Local Stockfish executable path or command on `PATH` |
| `MEPHISTO_STOCKFISH_THREADS` | `2` | Local engine CPU threads |
| `MEPHISTO_STOCKFISH_HASH_MB` | `32` | Local engine hash size in MiB (not total memory usage) |
| `MEPHISTO_ENGINE_URL` | `http://127.0.0.1:9090` | HTTP service URL in remote mode |
| `MEPHISTO_STORAGE_STATE` | `server/.auth/chesscom-storage-state.json` | Optional backup created by the login helper; not automatically imported |
| `MEPHISTO_BROWSER_PROFILE` | `server/.auth/chromium-profile` | Persistent Chromium profile |
| `MEPHISTO_COMPUTE_TIME_MS` | `1500` | Analysis time per position |
| `MEPHISTO_POLL_INTERVAL` | `0.25` | Board polling interval in seconds |
| `MEPHISTO_HOST` | `127.0.0.1` | Bind address; use `0.0.0.0` for LAN access |
| `MEPHISTO_PORT` | `8080` | Web and API port |
| `MEPHISTO_LOG_LEVEL` | `DEBUG` | Server log verbosity |

## Troubleshooting

- **Profile in use:** stop all sessions and close any other Chromium process using the same profile before starting monitoring or login.
- **Login or verification required:** stop monitoring and run `python server/scripts/first_login.py`. Use `MEPHISTO_BROWSER_MODE=headed` to troubleshoot game loading.
- **Browser executable missing:** run `playwright install chromium` in the server environment.
- **Local Stockfish cannot start:** install Stockfish or set `MEPHISTO_STOCKFISH_PATH` to the executable. Errors appear in the session status.
- **Remote engine request failed:** check `curl http://127.0.0.1:9090/health` and restart the engine service.
- **Phone cannot connect:** bind to `0.0.0.0`, use the Mac's LAN IP, and allow Python through the macOS firewall.
- **Port already used:** change `MEPHISTO_PORT`; the legacy clicker also defaults to port 8080.

## Tests

```bash
server/.venv/bin/python -m unittest discover -s server/tests -v
```

## Piece styles

The web **Piece style** selector uses all 14 of the extension's original sets and
remembers the browser's choice. It defaults to Wikipedia. Changing the style
rerenders the same analyzed position without another engine request. The choices
are exposed by `GET /api/piece-themes`; board image routes accept an optional
`pieceTheme` query parameter while retaining their `v` position version. Unknown
styles return 400, and evicted versions retain the existing 409 response.
