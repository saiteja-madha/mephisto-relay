const form = document.getElementById('start-form');
const startButton = document.getElementById('start');
const stopButton = document.getElementById('stop');
const status = document.getElementById('status');
const turn = document.getElementById('turn');
const primaryLabel = document.getElementById('primary-label');
const primaryMove = document.getElementById('primary-move');
const responseLabel = document.getElementById('response-label');
const responseMove = document.getElementById('response-move');
const boardWrap = document.getElementById('live-board-wrap');
const imagePlaceholder = document.getElementById('image-placeholder');
const playerOnlyToggle = document.getElementById('player-only');
const primaryCard = document.querySelector('.move-card.primary');
const responseCard = document.querySelector('.move-card.response');
const bestLegend = document.getElementById('best-legend');
const responseLegendGroup = document.getElementById('response-legend-group');
const resultPanel = document.querySelector('.panel.result');
const legend = document.querySelector('.legend');

const pieceThemeSelect = document.getElementById('piece-theme');
const videoLink = document.getElementById('video-link');
let pieceTheme = 'wikipedia';
let pieceThemes = [];
let board = null, displayedPositions = null, targetPosition = null, boardTimer = null;
try { pieceTheme = localStorage.getItem('mephisto-piece-theme') || pieceTheme; } catch {}
fetch('/api/piece-themes').then(response => {
    if (!response.ok) throw new Error('Could not load piece styles');
    return response.json();
}).then(themes => {
    pieceThemes = themes;
    pieceThemeSelect.replaceChildren(...themes.map(theme => new Option(theme.label, theme.id)));
    if (!themes.some(theme => theme.id === pieceTheme)) pieceTheme = 'wikipedia';
    pieceThemeSelect.value = pieceTheme;
    updateVideoLink();
    if (latestAnalysis) renderAnalysis(latestAnalysis);
}).catch(error => console.warn(error));
pieceThemeSelect.addEventListener('change', () => {
    pieceTheme = pieceThemeSelect.value;
    updateVideoLink();
    try { localStorage.setItem('mephisto-piece-theme', pieceTheme); } catch {}
    // Change the assets in place. Rebuilding the chessboard while its previous
    // animations are running leaves old callbacks competing with new updates.
    for (const image of document.querySelectorAll('#live-board img[data-piece]')) {
        image.src = piecePath(image.dataset.piece);
    }
    if (latestAnalysis) renderArrows(latestAnalysis);
});

let sessionId = null;
let videoUrl = null;
let eventSource = null;
let latestAnalysis = null;
const sessionStorageKey = 'mephisto-web-session';

function updateVideoLink() {
    videoLink.hidden = !sessionId;
    if (sessionId) {
        const url = new URL(videoUrl || `/watch/${encodeURIComponent(sessionId)}`, location.origin);
        url.searchParams.set('theme', pieceTheme);
        if (playerOnlyToggle.checked) url.searchParams.set('playerOnly', '1');
        videoLink.href = url.href;
    }
}

function rememberSession(data) {
    try { sessionStorage.setItem(sessionStorageKey, JSON.stringify(data)); } catch {}
}
function forgetSession() {
    try { sessionStorage.removeItem(sessionStorageKey); } catch {}
}

function setStatus(message, kind = 'working') {
    status.textContent = message;
    status.dataset.kind = kind;
}

function piecePath(piece) {
    const theme = pieceThemes.find(item => item.id === pieceTheme) || {id: 'wikipedia', extension: 'svg'};
    return `/assets/chesspieces/${theme.id}/${piece}.${theme.extension}`;
}

function drawArrow(id, move, orientation) {
    const line = document.getElementById(id);
    if (!/^[a-h][1-8][a-h][1-8][qrbn]?$/.test(move || '') || move.slice(0,2) === move.slice(2,4)) {
        line.style.visibility = 'hidden'; return;
    }
    const coord = square => {
        const file = square.charCodeAt(0) - 97, rank = Number(square[1]) - 1;
        return orientation === 'black' ? [7.5 - file, rank + .5] : [file + .5, 7.5 - rank];
    };
    const [x1,y1] = coord(move.slice(0,2)), [x2,y2] = coord(move.slice(2,4));
    const dx=x2-x1, dy=y2-y1, distance=Math.hypot(dx,dy);
    const ux=dx/distance, uy=dy/distance, px=-uy, py=ux;
    const shaft = id === 'best-arrow-line' ? .125 : .1125;
    const head = .4, headWidth = .28;
    const sx=x1+ux*.1, sy=y1+uy*.1, bx=x2-ux*head, by=y2-uy*head;
    const points = [[sx+px*shaft,sy+py*shaft], [bx+px*shaft,by+py*shaft],
        [bx+px*headWidth,by+py*headWidth], [x2,y2],
        [bx-px*headWidth,by-py*headWidth], [bx-px*shaft,by-py*shaft],
        [sx-px*shaft,sy-py*shaft]];
    line.setAttribute('d', `M ${points.map(point => point.join(' ')).join(' L ')} Z`);
    line.style.visibility = 'visible';
}

function clearArrows() { drawArrow('best-arrow-line', null); drawArrow('response-arrow-line', null); }

function renderBoard(data, reset = false) {
    targetPosition = data;
    if (reset) { if (boardTimer) clearTimeout(boardTimer); boardTimer = null; displayedPositions = null; }
    if (boardTimer) return;
    const target = targetPosition;
    if (!board) {
        boardWrap.hidden = false;
        board = Chessboard('live-board', { orientation: target.playerColor, position: target.fen,
            draggable: false, pieceTheme: piecePath, showNotation: false,
            moveSpeed: 260, appearSpeed: 260, trashSpeed: 260 });
        displayedPositions = target.positions || [];
    } else {
        const history = target.positions || [];
        const prefix = displayedPositions && history.length > displayedPositions.length &&
            history.length - displayedPositions.length <= 4 &&
            displayedPositions.every((fen, i) => fen === history[i]);
        if (prefix) {
            const next = history[displayedPositions.length];
            displayedPositions = history.slice(0, displayedPositions.length + 1);
            board.position(next, true);
            boardTimer = setTimeout(() => { boardTimer = null; renderBoard(targetPosition); }, 320);
            return;
        }
        // Without a validated continuation, show the snapshot without guessing moves.
        if (board.fen() !== target.fen.split(' ')[0]) board.position(target.fen, false);
        displayedPositions = history;
    }
    if (latestAnalysis && latestAnalysis.fen === target.fen) renderArrows(latestAnalysis);
}

function renderArrows(data) {
    const waiting = playerOnlyToggle.checked && data.turn === 'opponent';
    clearArrows();
    if (waiting || boardTimer || !targetPosition || targetPosition.fen !== data.fen) return;
    drawArrow('best-arrow-line', data.primaryMove, data.playerColor);
    if (!playerOnlyToggle.checked) drawArrow('response-arrow-line', data.responseMove, data.playerColor);
}
window.addEventListener('resize', () => { if (board) board.resize(); });
document.addEventListener('visibilitychange', () => {
    if (document.hidden || !board || !targetPosition) return;
    // Browsers throttle animation timers in background tabs. Catch up to the
    // newest position on return instead of replaying a delayed animation queue.
    if (boardTimer) clearTimeout(boardTimer);
    boardTimer = null;
    board.position(targetPosition.fen, false);
    displayedPositions = targetPosition.positions || [];
    board.resize();
    if (latestAnalysis && latestAnalysis.fen === targetPosition.fen) renderArrows(latestAnalysis);
});

function renderAnalysis(data) {
    latestAnalysis = data;
    const playerOnly = playerOnlyToggle.checked;
    const waitingForPlayer = playerOnly && data.turn === 'opponent';
    const side = data.sideToMove[0].toUpperCase() + data.sideToMove.slice(1);
    turn.textContent = waitingForPlayer
        ? `${side} to move — waiting for your opponent`
        : data.turn === 'player'
        ? `${side} to move — it is your turn`
        : `${side} to move — it is your opponent's turn`;
    primaryLabel.textContent = data.primaryLabel;
    primaryMove.textContent = data.primaryMove;
    responseLabel.textContent = data.responseLabel;
    responseMove.textContent = data.responseMove;
    primaryCard.hidden = waitingForPlayer || (playerOnly && data.primaryMoveOwner !== 'player');
    responseCard.hidden = playerOnly;
    resultPanel.classList.toggle('player-only', playerOnly);
    if (waitingForPlayer) {
        boardWrap.hidden = true;
        imagePlaceholder.textContent = 'Waiting for your opponent to move…';
        imagePlaceholder.hidden = false;
    } else {
        imagePlaceholder.hidden = true;
        boardWrap.hidden = false;
        if (!targetPosition || targetPosition.fen !== data.fen) {
            renderBoard({fen: data.fen, playerColor: data.playerColor, positions: []}, true);
        }
        if (board) board.resize();
        renderArrows(data);
    }
    bestLegend.textContent = playerOnly ? 'Your move' : 'Current best move';
    responseLegendGroup.hidden = playerOnly;
    legend.hidden = waitingForPlayer;
    setStatus(`Monitoring game ${data.gameId}`, 'connected');
}

playerOnlyToggle.addEventListener('change', () => {
    updateVideoLink();
    if (latestAnalysis) renderAnalysis(latestAnalysis);
});

function onEvent(event) {
    const data = JSON.parse(event.data);
    console.debug('[Mephisto SSE]', event.type, data);
    if (event.type === 'position') {
        latestAnalysis = null;
        clearArrows();
        primaryMove.textContent = '…'; responseMove.textContent = '…';
        const side = data.fen.split(' ')[1] === 'w' ? 'White' : 'Black';
        turn.textContent = `${side} to move — analyzing…`;
        const waiting = playerOnlyToggle.checked && data.fen.split(' ')[1] !== data.playerColor[0];
        imagePlaceholder.hidden = !waiting;
        imagePlaceholder.textContent = 'Waiting for your opponent to move…';
        boardWrap.hidden = false;
        renderBoard(data);
        boardWrap.hidden = waiting;
        setStatus(`Monitoring game ${data.gameId} · analyzing…`, 'connected');
    } else if (event.type === 'analysis') {
        renderAnalysis(data);
    } else if (event.type === 'analysis-error') {
        setStatus(`${data.message}${data.retrying ? '\nRetrying automatically…' : ''}`, 'error');
    } else {
        setStatus(data.message || event.type, event.type);
    }
}

function connectEvents(eventsUrl) {
    eventSource = new EventSource(eventsUrl);
    ['connecting', 'monitoring', 'position', 'analysis', 'reconnecting', 'analysis-error', 'stopped'].forEach(type => {
        eventSource.addEventListener(type, onEvent);
    });
    eventSource.onerror = () => {
        if (sessionId) setStatus('Event stream interrupted; reconnecting…', 'error');
    };
}

form.addEventListener('submit', async event => {
    event.preventDefault();
    if (sessionId) return;
    startButton.disabled = true;
    setStatus('Starting monitor…');
    try {
        const response = await fetch('/api/sessions', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                gameId: document.getElementById('game-id').value,
                color: new FormData(form).get('color'),
            }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Unable to start monitoring');
        sessionId = data.sessionId;
        videoUrl = data.videoUrl;
        updateVideoLink();
        rememberSession({sessionId: data.sessionId, gameId: data.gameId, playerColor: data.playerColor, eventsUrl: data.eventsUrl, videoUrl});
        stopButton.disabled = false;
        connectEvents(data.eventsUrl);
    } catch (error) {
        startButton.disabled = false;
        setStatus(error.message, 'error');
    }
});

stopButton.addEventListener('click', async () => {
    if (!sessionId) return;
    const stoppingSession = sessionId;
    stopButton.disabled = true;
    startButton.disabled = true;
    setStatus('Stopping…');
    try {
        const response = await fetch(`/api/sessions/${stoppingSession}`, {method: 'DELETE'});
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || 'Unable to stop monitoring');
        }
        sessionId = null;
        videoUrl = null;
        updateVideoLink();
        forgetSession();
        eventSource?.close();
        eventSource = null;
        if (boardTimer) clearTimeout(boardTimer);
        boardTimer = null; board = null; targetPosition = null; displayedPositions = null; latestAnalysis = null;
        clearArrows(); boardWrap.hidden = true; imagePlaceholder.hidden = false;
        imagePlaceholder.textContent = 'The analyzed board will appear here.';
        startButton.disabled = false;
        setStatus('Monitoring stopped', 'idle');
    } catch (error) {
        stopButton.disabled = false;
        setStatus(error.message, 'error');
    }
});

// A reload of this tab must reconnect to its session instead of orphaning its
// managed Chess.com tab. sessionStorage is scoped to this browser tab.
(async function restoreSession() {
    let saved;
    try { saved = JSON.parse(sessionStorage.getItem(sessionStorageKey) || 'null'); } catch { forgetSession(); return; }
    if (!saved?.sessionId || !saved.eventsUrl) return;
    startButton.disabled = true;
    setStatus('Restoring monitoring session…');
    try {
        const response = await fetch(`/api/sessions/${encodeURIComponent(saved.sessionId)}/latest`);
        if (response.status === 404) { forgetSession(); startButton.disabled = false; setStatus('Previous session ended', 'idle'); return; }
        if (!response.ok) throw new Error('Unable to restore monitoring session');
        const latest = await response.json();
        if (latest.type === 'stopped') { forgetSession(); startButton.disabled = false; setStatus('Previous session ended', 'idle'); return; }
        sessionId = saved.sessionId;
        videoUrl = saved.videoUrl;
        updateVideoLink();
        document.getElementById('game-id').value = saved.gameId;
        const color = form.querySelector(`input[name="color"][value="${saved.playerColor === 'black' ? 'black' : 'white'}"]`);
        if (color) color.checked = true;
        stopButton.disabled = false;
        connectEvents(saved.eventsUrl);
    } catch (error) {
        // Retain the saved ID so a reload can recover after a temporary outage.
        setStatus(`${error.message}; reload to retry`, 'error');
    }
})();
