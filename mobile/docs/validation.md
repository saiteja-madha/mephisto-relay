# Offline validation — 2026-09-20

## Simulator verification — 2026-10-14

### Personal Team installation — 2026-10-14

Built a standalone Release application for the connected iPhone 16 Pro (iOS 27)
and installed and launched it successfully after the user trusted the developer
profile. Both provisioning profiles expire on October 21, 2026. The JavaScript
bundle includes the initial relay URL `https://macdev.saitejamadha.dev`.

The Personal Team could not provision the previous App Group and Push Notification
entitlements. Added a native SwiftUI Live Activity renderer that reads the existing
ActivityKit content state directly, and a prebuild/postinstall override for Expo
Widgets SDK 57. Local Live Activities now need neither of those entitlements. The
native source compiled in the device Release build; physical-device visual and
background behavior remains for user testing. The earlier simulator checks below
used the previous JavaScript widget renderer.

Verified the installed development build in Xcode Device Hub on an iPhone 17 Pro
simulator running iOS 26.5, using the actual relay and Stockfish service. The
relay ran on port 3001 behind the existing `https://<your-domain>.com` tunnel.

- Expo SDK 57 dependencies updated to compatible patch versions; compatibility
  check, TypeScript, all 36 mobile tests, and widget bundle generation passed.
- Native simulator build passed. A build with signing disabled ran the app but
  produced a blank Island because the widget lacked App Group access. Rebuilding
  with simulator signing enabled and starting a fresh activity fixed rendering.
- Simulator app created sessions and received named SSE analysis through HTTPS.
  Game `185336153354` produced multiple changing positions, moves, and evaluations.
- Compact Island displayed the status icon and move. Expanding it displayed the
  native board, pieces, best move/response arrows, and both move labels.
- Player-only mode displayed a waiting state on the opponent's turn. Neo piece
  selection persisted after app relaunch.
- Stop returned the app to editable setup controls and cleared analysis.
- A saved session followed by relay restart reproduced an expired-session restore.
  The startup fix automatically cleared it on relaunch and enabled Start without
  requiring the user to press Refresh state.

Physical iPhone installation and sustained background delivery were not verified.
Simulator rendering does not establish battery behavior, location callback timing,
or updates after iOS suspends or force-quits the app.

The remainder of this file records earlier validation before these updates.

No Chess.com login or real game ID was used. Extension baseline:
`d158cc4c046dddc7f54148c49879fe090b53842c`; see [UPSTREAM.md](../../UPSTREAM.md).

| Check | Result |
| --- | --- |
| `server/.venv/bin/python -m unittest discover -s server/tests -v` | 25 passed, including real Stockfish through the extension HTTP handler and relay API |
| `cd mobile && npm test` | 10 passed, including actual widget layout executed with native-view stand-ins |
| `cd mobile && npm run typecheck` | Passed |
| `node node_modules/expo-widgets/scripts/build-bundle.mjs .` from mobile | Passed |
| `npx expo export --platform ios --output-dir /tmp/mephisto-relay-validation-export` from mobile | Passed, all 12 piece assets included |
| `npx expo prebuild --platform ios --no-install` from mobile | Passed, generated widget target includes ChessPieces.xcassets |
| Xcode `actool` compilation of generated ChessPieces.xcassets for iOS Simulator | Passed, produced Assets.car |
| `git diff --check` | Passed |
| `npx expo install --check` from mobile | Flagged installed patch versions; see below |

Fixed missing Dynamic Island arrows, stale player-only stream settings, stopped
session cleanup, and publication of analysis after the board changes while the
engine is thinking. Arrows are native vector segments over transparent 150×150 PNG
pieces; their endpoints are tested for both orientations at Lock Screen and expanded
Island sizes. The extension source was not changed by this validation pass.

Expo's compatibility check recommends newer patch versions for Expo, @expo/ui,
expo-dev-client, expo-location, expo-task-manager, expo-widgets, and react-native.
Dependencies were not upgraded in this pass. Installed versions passed the checks
above, but the compatibility check is not green.

The Stockfish integration test uses a fixture DOM and Flask's in-process HTTP test
client. It does not validate live Chess.com selectors, authentication, LAN access,
or real-device SSE delivery. Widget tests validate layout data and geometry, not
pixels. Native asset compilation does not substitute for viewing the rebuilt app
on an iPhone. Dynamic Island appearance and background refresh remain device checks.

## Piece and arrow parity follow-up

All 14 extension piece sets are now selectable. The web board uses original SVG/PNG
assets, and mobile uses bundled copies (SVG converted at 150px). The widget catalog
has 168 piece images plus two filled arrowhead images.

Arrow styling now follows the extension's `draw_move`: original colors, 0.4 opacity,
0.25/0.225-square strokes, flat caps, original source/target insets, and filled
stroke-scaled triangle markers. The native head is a bundled rasterization of the
original marker path. Regression tests execute the extension function and compare
mobile/native geometry for both orientations.

Latest suites: 34 server tests and 36 mobile tests passed. TypeScript, widget bundle,
and iOS export passed. Browser fixture testing verified piece switching and the
updated arrow appearance. Physical-device appearance still needs verification.
