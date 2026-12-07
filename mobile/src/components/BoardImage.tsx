import { useEffect, useMemo, useRef } from 'react';
import {
  ActivityIndicator,
  Animated,
  Image,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import Svg, { Defs, Line, Marker, Path } from 'react-native-svg';

import type { PlayerColor } from '../types';
import { PIECE_IMAGES } from '../pieceImages';
import { normalizePieceTheme, type PieceTheme } from '../pieceThemes';

type Props = {
  fen: string | null;
  pieceTheme?: PieceTheme;
  orientation: PlayerColor;
  primaryMove: string;
  responseMove: string;
  showBoard: boolean;
  loading: boolean;
  waiting: boolean;
};

type PieceCode = string;

const PIECE_TYPE: Record<string, string> = {
  b: 'b', k: 'k', n: 'n', p: 'p', q: 'q', r: 'r',
};

function parseFen(fen: string): Array<PieceCode | null> {
  const squares: Array<PieceCode | null> = [];
  for (const rank of (fen.split(' ')[0] ?? '').split('/')) {
    for (const token of rank) {
      if (/\d/.test(token)) {
        for (let empty = 0; empty < Number(token); empty += 1) squares.push(null);
      } else {
        const color = token === token.toUpperCase() ? 'w' : 'b';
        squares.push(`${color}${PIECE_TYPE[token.toLowerCase()]}` as PieceCode);
      }
    }
  }
  return squares.length === 64 ? squares : Array(64).fill(null);
}

function parseMove(move: string): [string, string] | null {
  const from = move.slice(0, 2);
  const to = move.slice(2, 4);
  return /^[a-h][1-8][a-h][1-8][qrbn]?$/.test(move) && from !== to ? [from, to] : null;
}

function squareCenter(square: string, orientation: PlayerColor): [number, number] {
  const file = square.charCodeAt(0) - 97;
  const rank = Number(square[1]) - 1;
  const column = orientation === 'white' ? file : 7 - file;
  const row = orientation === 'white' ? 7 - rank : rank;
  return [(column + 0.5) * 12.5, (row + 0.5) * 12.5];
}

function MoveArrow({ move, color, orientation, width }: {
  width: number;
  move: string;
  color: string;
  orientation: PlayerColor;
}) {
  const parsed = parseMove(move);
  if (!parsed) return null;
  const [startX, startY] = squareCenter(parsed[0], orientation);
  const [endX, endY] = squareCenter(parsed[1], orientation);
  const angle = Math.atan2(endY - startY, endX - startX);
  // Match the extension's draw_move in square units (viewBox is 100×100).
  const square = 12.5;
  const x1 = startX + Math.cos(angle) * square * 0.1;
  const y1 = startY + Math.sin(angle) * square * 0.1;
  const x2 = endX - Math.cos(angle) * square * 0.4;
  const y2 = endY - Math.sin(angle) * square * 0.4;
  const marker = `arrow-${color.slice(1)}`;
  return (
    <>
      <Defs>
        <Marker id={marker} markerUnits="strokeWidth" markerWidth={13} markerHeight={13} refX={1} refY={7} orient="auto">
          <Path d="M1,5.75 L3,7 L1,8.25" fill={color} />
        </Marker>
      </Defs>
      <Line x1={x1} y1={y1} x2={x2} y2={y2} stroke={color}
        strokeWidth={width * square} strokeLinecap="butt" opacity={0.4} markerEnd={`url(#${marker})`} />
    </>
  );
}

export function BoardImage({ fen, pieceTheme, orientation, primaryMove, responseMove, showBoard, loading, waiting }: Props) {
  const opacity = useRef(new Animated.Value(1)).current;
  const pieces = useMemo(() => (fen ? parseFen(fen) : []), [fen]);
  const displayedPieces = orientation === 'white' ? pieces : [...pieces].reverse();

  useEffect(() => {
    opacity.setValue(0.72);
    Animated.timing(opacity, { toValue: 1, duration: 160, useNativeDriver: true }).start();
  }, [fen, opacity]);

  if (!showBoard || !fen) {
    return (
      <View style={styles.frame}>
        <View style={styles.placeholder}>
          {loading && <ActivityIndicator color="#7DD3FC" />}
          <Text style={styles.placeholderTitle}>{waiting ? 'Waiting for your opponent' : 'Board preview'}</Text>
          <Text style={styles.placeholderCopy}>
            {waiting ? 'The next recommendation will appear on your turn.' : 'The analyzed position will appear after the first engine result.'}
          </Text>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.frame}>
      <Animated.View style={[styles.board, { opacity }]}>
        {displayedPieces.map((piece, index) => {
          const sourceIndex = orientation === 'white' ? index : 63 - index;
          const row = Math.floor(sourceIndex / 8);
          const column = sourceIndex % 8;
          return (
            <View key={index} style={[styles.square, (row + column) % 2 === 0 ? styles.light : styles.dark]}>
              {piece && <Image source={PIECE_IMAGES[normalizePieceTheme(pieceTheme)][piece]} style={styles.piece} resizeMode="contain" fadeDuration={0} />}
            </View>
          );
        })}
      </Animated.View>
      <Svg style={StyleSheet.absoluteFill} viewBox="0 0 100 100" pointerEvents="none">
        <MoveArrow move={responseMove} color="#bf0000" width={0.225} orientation={orientation} />
        <MoveArrow move={primaryMove} color="#004db8" width={0.25} orientation={orientation} />
      </Svg>
    </View>
  );
}

const styles = StyleSheet.create({
  frame: { width: '100%', aspectRatio: 1, borderRadius: 24, overflow: 'hidden', backgroundColor: '#111B2E', borderWidth: 1, borderColor: '#24314A' },
  board: { flex: 1, flexDirection: 'row', flexWrap: 'wrap' },
  square: { width: '12.5%', height: '12.5%', alignItems: 'center', justifyContent: 'center' },
  light: { backgroundColor: '#EED9B5' },
  dark: { backgroundColor: '#B58863' },
  piece: { width: '88%', height: '88%' },
  placeholder: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, gap: 12 },
  placeholderTitle: { color: '#E8EDF7', fontSize: 18, fontWeight: '700' },
  placeholderCopy: { color: '#8D9AB1', fontSize: 14, lineHeight: 20, textAlign: 'center' },
});
