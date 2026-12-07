# Relay server and web monitor

The relay is a long-running Flask and Playwright service. It attaches to a persistent Chromium instance, reads
an authenticated Chess.com game, rebuilds its position, runs Stockfish locally by default, and publishes named Server-Sent Events. An existing or remote
Stockfish HTTP service remains available as an alternative. The bundled web monitor consumes the same session API as the iOS app.

![Web monitor](docs/screenshots/live-monitor.png)

## Requirements and installation

- Python 3.11 or newer
- Playwright 1.60 or newer (CDP attachment uses `no_defaults=True`)
- A Stockfish executable (`brew install stockfish` on macOS)
- Playwright Chromium

```bash
python3 -m venv server/.venv
source server/.venv/bin/activate
pip install -r server/requirements.txt
playwright install chromium
```

## Startup sequence

### 1. Launch the persistent browser

```bash
python server/scripts/launch_browser.py
```

The default Chrome DevTools Protocol (CDP) discovery endpoint is `http://127.0.0.1:9222`. The command is
idempotent and reuses `server/.auth/chromium-profile/` when the browser is already running.

For a remote browser, set `PLAYWRIGHT_CDP_URL` to its existing `ws://` or `wss://` CDP endpoint and skip the
local launcher.

### 2. Save the Chess.com login once

```bash
python server/scripts/first_login.py
```

Complete login in the opened browser, then return to the terminal. The helper saves cookies and local storage to
`server/.auth/chesscom-storage-state.json`. This file is sensitive, ignored by Git, and must not be shared.

### 3. Start the relay

```bash
python -m server.app
```

The relay starts the `stockfish` executable on its first analysis request and manages
its lifecycle. Install it with `brew install stockfish` on macOS, or set
`MEPHISTO_STOCKFISH_PATH` to its executable path. No separate engine service is
needed in local mode. Open `http://127.0.0.1:8080`.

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
3. The monitor reconstructs FEN from SAN history, with a direct piece snapshot as fallback.
4. A changed position triggers Stockfish analysis.
5. The relay publishes the FEN, evaluation, turn ownership, best move, response, and versioned SVG URLs.
6. Stopping the session closes its event stream and game tab but leaves the persistent browser available.

The web UI can optionally show only the player's move. During the opponent's turn, this mode displays a waiting
state instead of retaining stale analysis.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/sessions` | Start a session with `gameId` and `color` |
| `GET` | `/api/sessions/<id>/events` | Named SSE events and 15-second heartbeats |
| `GET` | `/api/sessions/<id>/latest` | Latest event for app restoration/background refresh |
| `GET` | `/api/sessions/<id>/latest.svg` | Versioned board with best move and response |
| `GET` | `/api/sessions/<id>/latest-player.svg` | Versioned player-only board |
| `DELETE` | `/api/sessions/<id>` | Stop the session and close its game tab |

Example request:

```json
{"gameId": "123456789", "color": "white"}
```

Event types are `connecting`, `monitoring`, `analysis`, `analysis-error`, `reconnecting`, and `stopped`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `PLAYWRIGHT_CDP_URL` | `http://127.0.0.1:9222` | Local discovery URL or full CDP WebSocket URL |
| `MEPHISTO_ENGINE_MODE` | `local` | `local` or `remote`; defaults to `remote` when `MEPHISTO_ENGINE_URL` is set |
| `MEPHISTO_STOCKFISH_PATH` | `stockfish` | Local Stockfish executable path or command on `PATH` |
| `MEPHISTO_STOCKFISH_THREADS` | `2` | Local engine CPU threads |
| `MEPHISTO_STOCKFISH_HASH_MB` | `32` | Local engine hash size in MiB (not total memory usage) |
| `MEPHISTO_ENGINE_URL` | `http://127.0.0.1:9090` | HTTP service URL in remote mode |
| `MEPHISTO_STORAGE_STATE` | `server/.auth/chesscom-storage-state.json` | Saved Chess.com session |
| `MEPHISTO_BROWSER_PROFILE` | `server/.auth/chromium-profile` | Persistent Chromium profile |
| `MEPHISTO_COMPUTE_TIME_MS` | `1500` | Analysis time per position |
| `MEPHISTO_POLL_INTERVAL` | `0.25` | Board polling interval in seconds |
| `MEPHISTO_HOST` | `127.0.0.1` | Bind address; use `0.0.0.0` for LAN access |
| `MEPHISTO_PORT` | `8080` | Web and API port |
| `MEPHISTO_LOG_LEVEL` | `DEBUG` | Server log verbosity |

## Troubleshooting

- **`Browser.setDownloadBehavior: Browser context management is not supported`:** update dependencies with `server/.venv/bin/python -m pip install -r server/requirements.txt` and restart the relay. Both the relay and login helper attach with `no_defaults=True` to preserve the existing browser settings and avoid the unsupported download override.
- **`Storage.setCookies: Browser context management is not supported`:** restart with the updated relay. It skips saved cookies and local storage for this specific unsupported operation and uses the attached browser's existing login. Sign in to Chess.com directly in that browser if needed; other restore errors still surface.
- **CDP connection refused:** run `playwright install chromium`, then `server/scripts/launch_browser.py`.
- **Redirected to login:** rerun `server/scripts/first_login.py` and restart the relay.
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
