import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';
import { toLiveAnalysisProps, waitingProps } from '../src/domain.ts';

// Execute the real layout with lightweight native-view stand-ins. This checks
// layout/coordinates and assets without pretending to render SwiftUI pixels.
const source = readFileSync(new URL('../widgets/ChessAnalysisActivity.tsx', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: {
  jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;
const jsx = (type, props) => typeof type === 'function' ? type(props) : { type, ...props };
const module = { exports: {} };
vm.runInNewContext(compiled, {
  exports: module.exports,
  require(name) {
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx };
    if (name === 'expo-widgets') return { createLiveActivity: (_name, layout) => layout };
    if (name.endsWith('/modifiers')) return new Proxy({}, { get: (_, type) => (...args) => ({ type, args }) });
    if (name === '@expo/ui/swift-ui') return new Proxy({}, { get: (_, type) => type });
    throw new Error(`Unexpected runtime import: ${name}`);
  },
});
const render = module.exports.default;
const session = { gameId: 'fixture', sessionId: 'fixture', serverUrl: 'http://localhost', playerColor: 'white', playerOnly: false };
const event = { type: 'analysis', turn: 'player', sideToMove: 'white', primaryMove: 'e2e4', responseMove: 'e7e5',
  fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1' };
function nodes(tree, type) {
  if (!tree || typeof tree !== 'object') return [];
  if (Array.isArray(tree)) return tree.flatMap(child => nodes(child, type));
  return [...(tree.type === type ? [tree] : []), ...nodes(tree.children, type)];
}
const modifier = (node, type) => node.modifiers.find(item => item.type === type).args[0];
const close = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-6, `${actual} != ${expected}`);
function endpoints(segment) {
  const { width } = modifier(segment, 'frame');
  const angle = modifier(segment, 'rotationEffect') * Math.PI / 180;
  const { x, y } = modifier(segment, 'offset');
  return [x - Math.cos(angle) * width / 2, y - Math.sin(angle) * width / 2,
    x + Math.cos(angle) * width / 2, y + Math.sin(angle) * width / 2];
}
for (const color of ['white', 'black']) {
  for (const [region, size] of [['expandedBottom', 11], ['banner', 15]]) {
    test(`${region}: ${color} pieces and arrows use the same orientation`, () => {
      const props = toLiveAnalysisProps(event, { ...session, playerColor: color });
      const tree = render(props, {})[region];
      const pieces = nodes(tree, 'Image').filter(image => image.assetName && !image.assetName.startsWith('chess_arrow_'));
      assert.equal(pieces.length, 32);
      assert.equal(pieces[0].assetName, color === 'white' ? 'chess_wikipedia_br' : 'chess_wikipedia_wr');
      for (const image of pieces) {
        const code = image.assetName.split('_').at(-1);
        assert.ok(existsSync(new URL(`../assets/piece-themes/wikipedia/${code[0]}${code[1].toUpperCase()}.png`, import.meta.url)));
      }
      const arrows = nodes(tree, 'Rectangle');
      assert.equal(arrows.length, 2);
      const sign = color === 'white' ? 1 : -1;
      // Match extension start/end insets and stroke-scaled filled marker.
      assert.equal(modifier(arrows[0], 'foregroundStyle'), '#bf0000');
      assert.equal(modifier(arrows[1], 'foregroundStyle'), '#004db8');
      endpoints(arrows[1]).forEach((v, i) => close(v, [0.5, 2.4, 0.5, 0.9][i] * size * sign));
      const head = nodes(tree, 'Image').find(image => image.assetName === 'chess_arrow_best');
      close(modifier(head, 'frame').width, 0.5 * size);
      close(modifier(head, 'frame').height, 0.625 * size);
      close(modifier(head, 'offset').x, 0.5 * size * sign);
      close(modifier(head, 'offset').y, 0.65 * size * sign);
      assert.equal(modifier(head, 'opacity'), 0.4);
      assert.equal(modifier(arrows[1], 'opacity'), 0.4);
    });
  }
}
test('knight, castling, promotion, and invalid moves render safely', () => {
  for (const [move, count] of [['g1f3', 1], ['e1g1', 1], ['a7a8q', 1], ['(none)', 0], ['—', 0], ['e2e2', 0], ['e2e4junk', 0]]) {
    const tree = render({ ...toLiveAnalysisProps(event, session), bestMove: move, responseMove: '' }, {}).expandedBottom;
    const arrows = nodes(tree, 'Rectangle');
    assert.equal(arrows.length, count, move);
    for (const arrow of arrows) assert.ok(endpoints(arrow).every(Number.isFinite));
  }
});
test('player-only and lifecycle states remove obsolete arrows and pieces', () => {
  const player = { ...session, playerOnly: true };
  assert.equal(nodes(render(toLiveAnalysisProps(event, player), {}).expandedBottom, 'Rectangle').length, 1);
  for (const props of [waitingProps(session), toLiveAnalysisProps({ ...event, turn: 'opponent' }, player),
    ...['connecting', 'monitoring', 'analysis-error', 'reconnecting', 'stopped'].map(type => toLiveAnalysisProps({ ...event, type }, session))]) {
    const tree = render(props, {}).expandedBottom;
    assert.equal(nodes(tree, 'Rectangle').length, 0);
    assert.equal(nodes(tree, 'Image').filter(image => image.assetName && !image.assetName.startsWith('chess_arrow_')).length, 0);
  }
});
test('ActivityKit payload stays below 4 KB without embedded image data', () => {
  assert.ok(Buffer.byteLength(JSON.stringify(toLiveAnalysisProps(event, session))) < 4096);
});

const themes = JSON.parse(readFileSync(new URL('../../res/chesspieces/themes.json', import.meta.url)));
for (const theme of themes) {
  test(`widget uses bundled ${theme.label} assets, including after session restoration`, () => {
    const restored = JSON.parse(JSON.stringify({ ...session, pieceTheme: theme.id }));
    const props = toLiveAnalysisProps(event, restored);
    assert.equal(props.pieceTheme, theme.id);
    const tree = render(props, {}).expandedBottom;
    for (const image of nodes(tree, 'Image').filter(image => image.assetName && !image.assetName.startsWith('chess_arrow_'))) {
      assert.ok(image.assetName.startsWith(`chess_${theme.id}_`));
      const code = image.assetName.split('_').at(-1);
      assert.ok(existsSync(new URL(`../assets/piece-themes/${theme.id}/${code[0]}${code[1].toUpperCase()}.png`, import.meta.url)));
    }
    assert.equal(nodes(tree, 'Rectangle').length, 2);
  });
}

// Execute the original extension renderer as the geometry oracle, so future
// upstream arrow changes make this parity check fail instead of silently drifting.
const popup = readFileSync(new URL('../../src/popup/popup.js', import.meta.url), 'utf8');
const drawSource = popup.slice(popup.indexOf('function draw_move('), popup.indexOf('function clear_annotations('));
for (const orientation of ['white', 'black']) {
  for (const move of ['e2e4', 'h7g6', 'g1f3', 'e1g1']) {
    test(`native arrows match extension geometry: ${orientation} ${move}`, () => {
      const overlay = { innerHTML: '' };
      const context = { board: { orientation: () => orientation }, overlay, move };
      vm.runInNewContext(drawSource + "draw_move(move, '#004db8', overlay, 0.25);", context);
      const line = overlay.innerHTML.match(/<line[^>]+>/)[0];
      const attr = name => Number(line.match(new RegExp(`${name}='([^']+)'`))[1]);
      const props = { ...toLiveAnalysisProps(event, session), playerColor: orientation, bestMove: move, responseMove: '' };
      for (const [region, size] of [['expandedBottom', 11], ['banner', 15]]) {
        const tree = render(props, {})[region];
        const shaft = nodes(tree, 'Rectangle')[0];
        endpoints(shaft).forEach((value, index) => close(value, (attr(['x1', 'y1', 'x2', 'y2'][index]) - 4) * size));
        close(modifier(shaft, 'frame').height, attr('stroke-width') * size);
        close(modifier(shaft, 'opacity'), attr('opacity'));
        const head = nodes(tree, 'Image').find(image => image.assetName === 'chess_arrow_best');
        assert.ok(head);
        close(modifier(head, 'rotationEffect'), modifier(shaft, 'rotationEffect'));
      }
    });
  }
}

const boardSource = readFileSync(new URL('../src/components/BoardImage.tsx', import.meta.url), 'utf8');
const boardCode = ts.transpileModule(boardSource + '\nexport { MoveArrow };', { compilerOptions: {
  jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;
const boardModule = { exports: {} };
vm.runInNewContext(boardCode, {
  exports: boardModule.exports,
  require(name) {
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx };
    if (name === 'react-native') return { StyleSheet: { create: value => value } };
    if (name === 'react-native-svg') return { Line: 'Line', Marker: 'Marker', Path: 'Path', Defs: 'Defs' };
    if (['react', '../pieceImages', '../pieceThemes'].includes(name)) return {};
    throw new Error(`Unexpected board runtime import: ${name}`);
  },
});
for (const orientation of ['white', 'black']) {
  for (const [color, width] of [['#004db8', 0.25], ['#bf0000', 0.225]]) {
    test(`mobile SVG matches extension: ${orientation} ${color}`, () => {
      const overlay = { innerHTML: '' };
      vm.runInNewContext(drawSource + 'draw_move("h7g6", color, overlay, width);', {
        board: { orientation: () => orientation }, color, width, overlay,
      });
      const expected = overlay.innerHTML.match(/<line[^>]+>/)[0];
      const attr = name => Number(expected.match(new RegExp(`${name}='([^']+)'`))[1]);
      const tree = boardModule.exports.MoveArrow({ move: 'h7g6', color, width, orientation });
      const line = nodes(tree, 'Line')[0];
      for (const key of ['x1', 'y1', 'x2', 'y2']) close(line[key], attr(key) * 12.5);
      close(line.strokeWidth, attr('stroke-width') * 12.5);
      close(line.opacity, attr('opacity'));
      assert.equal(line.strokeLinecap, 'butt');
      assert.equal(nodes(tree, 'Path')[0].d, 'M1,5.75 L3,7 L1,8.25');
      assert.equal(nodes(tree, 'Marker')[0].markerUnits, 'strokeWidth');
    });
  }
}
