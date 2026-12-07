These are generated copies of the extension's original `res/chesspieces` assets.
PNG originals are copied unchanged; SVG originals are rasterized at 150×150 with
sharp-cli 6.1.0. Theme names come from the extension's appearance selector.
See the repository's original assets and LICENSE for provenance.

Regenerate from the repository root with:

    python3 mobile/scripts/sync-chess-pieces.py

Commit the generated assets, `res/chesspieces/themes.json`, and
`mobile/src/pieceThemes.ts` / `pieceImages.ts` together. Normal app builds do not
need sharp-cli or network access to generate images.
