const video = document.getElementById('video');
const play = document.getElementById('play');
const pip = document.getElementById('pip');
const status = document.getElementById('video-status');
const streamId = location.pathname.split('/').filter(Boolean).pop();
const theme = new URLSearchParams(location.search).get('theme') || 'wikipedia';
const test = streamId === 'test';
const playerOnly = !test && new URLSearchParams(location.search).get('playerOnly') === '1';
document.getElementById('watch-title').textContent = test ? 'PiP test stream' : 'Mephisto live video';
document.getElementById('watch-description').textContent = test
    ? 'Simulated positions change every three seconds. The clock updates every second.'
    : 'Live chessboard from your relay session.';

function updatePiP() {
    const webkitPiP = video.webkitSupportsPresentationMode?.('picture-in-picture');
    pip.disabled = video.readyState < 2 || !(webkitPiP || (document.pictureInPictureEnabled && video.requestPictureInPicture));
}

play.addEventListener('click', async () => {
    if (!video.getAttribute('src') || video.error) {
        const mode = playerOnly ? '/player' : '';
        video.src = `/stream/${encodeURIComponent(streamId)}/${encodeURIComponent(theme)}${mode}/index.m3u8`;
        video.load();
    }
    status.textContent = 'Loading live stream…';
    try {
        await video.play();
    } catch (error) {
        status.textContent = `Playback failed: ${error.message}. Use Safari for native HLS playback.`;
    }
});
pip.addEventListener('click', async () => {
    try {
        if (video.webkitSupportsPresentationMode?.('picture-in-picture')) {
            video.webkitSetPresentationMode(video.webkitPresentationMode === 'picture-in-picture' ? 'inline' : 'picture-in-picture');
        } else if (document.pictureInPictureElement) {
            await document.exitPictureInPicture();
        } else {
            await video.requestPictureInPicture();
        }
    } catch (error) {
        status.textContent = `Picture in Picture unavailable: ${error.message}`;
    }
});
video.addEventListener('playing', () => {
    status.textContent = 'Live · tap Picture in Picture, then switch apps.';
    updatePiP();
});
video.addEventListener('loadeddata', updatePiP);
video.addEventListener('error', () => {
    pip.disabled = true;
    status.textContent = 'Video playback failed. Verify that the stream is running and retry in Safari.';
});
