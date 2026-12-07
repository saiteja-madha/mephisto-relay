import math
import re
import base64
import json
from functools import lru_cache
from hashlib import blake2s
from html import escape
from pathlib import Path
from xml.etree import ElementTree

BOARD_SIZE = 560
SQUARE_SIZE = BOARD_SIZE // 8
PIECE_ROOT = Path(__file__).resolve().parents[1] / "res" / "chesspieces"
PIECE_THEMES = {item["id"]: item for item in json.loads((PIECE_ROOT / "themes.json").read_text())}
DEFAULT_PIECE_THEME = "wikipedia"


def validate_piece_theme(theme: str) -> str:
    if theme not in PIECE_THEMES:
        raise ValueError("unknown piece theme")
    return theme

ElementTree.register_namespace("", "http://www.w3.org/2000/svg")


@lru_cache(maxsize=168)
def _piece_vector(piece: str, theme: str) -> tuple[str, str]:
    root = ElementTree.parse(PIECE_ROOT / theme / f"{piece}.svg").getroot()
    view_box = root.attrib.get("viewBox")
    if not view_box and root.attrib.get("width", "").isdigit() and root.attrib.get("height", "").isdigit():
        view_box = f'0 0 {root.attrib["width"]} {root.attrib["height"]}'
    if not view_box:
        raise ValueError(f"piece {piece} does not define a viewBox")
    contents = "".join(ElementTree.tostring(child, encoding="unicode") for child in root)
    contents = contents.replace(' xmlns="http://www.w3.org/2000/svg"', "")
    return view_box, contents


def _pieces_from_fen(fen: str):
    ranks = fen.split()[0].split("/")
    if len(ranks) != 8:
        raise ValueError("invalid FEN")
    for rank_index, rank in enumerate(ranks):
        file_index = 0
        for token in rank:
            if token.isdigit():
                file_index += int(token)
            else:
                color = "w" if token.isupper() else "b"
                yield color + token.upper(), file_index, rank_index
                file_index += 1
        if file_index != 8:
            raise ValueError("invalid FEN rank")


def _display_square(square: str, orientation: str):
    file_index = ord(square[0]) - ord("a")
    rank_index = int(square[1]) - 1
    if orientation == "white":
        return file_index, 7 - rank_index
    return 7 - file_index, rank_index


def _arrow(move: str, orientation: str, color: str, marker: str, width: float):
    if not move or not re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", move) or move[:2] == move[2:4]:
        return ""
    start_x, start_y = _display_square(move[:2], orientation)
    end_x, end_y = _display_square(move[2:4], orientation)
    x1 = (start_x + 0.5) * SQUARE_SIZE
    y1 = (start_y + 0.5) * SQUARE_SIZE
    x2 = (end_x + 0.5) * SQUARE_SIZE
    y2 = (end_y + 0.5) * SQUARE_SIZE
    # Exact draw_move geometry from src/popup/popup.js, scaled from squares.
    distance = math.hypot(x2 - x1, y2 - y1)
    dx, dy = (x2 - x1) / distance, (y2 - y1) / distance
    x1, y1 = x1 + 0.1 * SQUARE_SIZE * dx, y1 + 0.1 * SQUARE_SIZE * dy
    x2, y2 = x2 - 0.4 * SQUARE_SIZE * dx, y2 - 0.4 * SQUARE_SIZE * dy
    return (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
        f'stroke="{color}" stroke-width="{width * SQUARE_SIZE}" stroke-linecap="butt" '
        f'opacity="0.4" marker-end="url(#{marker})" />'
    )


def render_analysis_svg(
    fen: str,
    orientation: str,
    primary_move: str,
    response_move: str,
    piece_theme: str = DEFAULT_PIECE_THEME,
) -> bytes:
    validate_piece_theme(piece_theme)
    orientation = "black" if orientation == "black" else "white"
    pieces = list(_pieces_from_fen(fen))
    render_token = blake2s(
        f"{fen}|{orientation}|{primary_move}|{response_move}".encode(), digest_size=4
    ).hexdigest()
    best_marker = f"best-arrow-{render_token}"
    response_marker = f"response-arrow-{render_token}"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{BOARD_SIZE}" height="{BOARD_SIZE}" '
        f'viewBox="0 0 {BOARD_SIZE} {BOARD_SIZE}" role="img" '
        f'aria-label="Best move {escape(primary_move)}; response {escape(response_move)}">',
        "<defs>",
        f'<marker id="{best_marker}" markerUnits="strokeWidth" markerWidth="13" markerHeight="13" '
        'refX="1" refY="7" orient="auto"><path d="M1,5.75 L3,7 L1,8.25" fill="#004db8" /></marker>',
        f'<marker id="{response_marker}" markerUnits="strokeWidth" markerWidth="13" markerHeight="13" '
        'refX="1" refY="7" orient="auto"><path d="M1,5.75 L3,7 L1,8.25" fill="#bf0000" /></marker>',
    ]
    parts.append("</defs>")

    for row in range(8):
        for column in range(8):
            color = "#eed9b5" if (row + column) % 2 == 0 else "#b58863"
            parts.append(
                f'<rect x="{column * SQUARE_SIZE}" y="{row * SQUARE_SIZE}" '
                f'width="{SQUARE_SIZE}" height="{SQUARE_SIZE}" fill="{color}" />'
            )

    for piece, file_index, rank_index in pieces:
        if orientation == "black":
            file_index = 7 - file_index
            rank_index = 7 - rank_index
        if PIECE_THEMES[piece_theme]["extension"] == "png":
            encoded = base64.b64encode((PIECE_ROOT / piece_theme / f"{piece}.png").read_bytes()).decode()
            parts.append(
                f'<image x="{file_index * SQUARE_SIZE + 3}" y="{rank_index * SQUARE_SIZE + 3}" '
                f'width="{SQUARE_SIZE - 6}" height="{SQUARE_SIZE - 6}" '
                f'href="data:image/png;base64,{encoded}" preserveAspectRatio="xMidYMid meet" />'
            )
            continue
        view_box, contents = _piece_vector(piece, piece_theme)
        parts.append(
            f'<svg x="{file_index * SQUARE_SIZE + 3}" y="{rank_index * SQUARE_SIZE + 3}" '
            f'width="{SQUARE_SIZE - 6}" height="{SQUARE_SIZE - 6}" '
            f'viewBox="{view_box}" preserveAspectRatio="xMidYMid meet">'
            f"{contents}</svg>"
        )

    parts.append(_arrow(primary_move, orientation, "#004db8", best_marker, 0.25))
    parts.append(_arrow(response_move, orientation, "#bf0000", response_marker, 0.225))
    parts.append("</svg>")
    return "".join(parts).encode("utf-8")
