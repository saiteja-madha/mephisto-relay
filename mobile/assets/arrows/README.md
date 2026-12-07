# Extension arrowheads

These SVGs contain the filled marker path from `src/popup/popup.js`:
`M1,5.75 L3,7 L1,8.25`. The viewBox crops to its exact bounds. The widget
uses PNG copies because its SwiftUI bridge does not expose arbitrary SVG paths.
The shaft stays native, with the same square-relative dimensions as the extension.

Regenerate PNGs from the repository root:

```bash
npx --yes --package=sharp-cli@6.1.0 sharp --input mobile/assets/arrows/best.svg mobile/assets/arrows/response.svg --output mobile/assets/arrows --format png
```

Colors: best `#004db8`, response `#bf0000`. Opacity 0.4 is applied at render time.
Shaft thickness is 0.25 squares for best and 0.225 for response. Shafts start 0.1
squares past the source center and end 0.4 squares before the target center.
The head is 2 stroke-widths long and 2.5 stroke-widths wide. No rounded caps.
