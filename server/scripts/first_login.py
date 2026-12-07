#!/usr/bin/env python3
"""Sign in to Chess.com using the same persistent profile as the relay."""

import argparse
import os
from pathlib import Path
from urllib.parse import urlparse
import stat
import sys

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE_PATH = ROOT / 'server' / '.auth' / 'chromium-profile'
DEFAULT_STATE_PATH = ROOT / 'server' / '.auth' / 'chesscom-storage-state.json'


def parse_args():
    parser = argparse.ArgumentParser(description='Sign in to Chess.com in a visible browser.')
    parser.add_argument('--profile', type=Path,
        default=Path(os.environ.get('MEPHISTO_BROWSER_PROFILE', DEFAULT_PROFILE_PATH)),
        help='The same persistent Chromium profile used by the relay')
    parser.add_argument('--output', type=Path,
        default=Path(os.environ.get('MEPHISTO_STORAGE_STATE', DEFAULT_STATE_PATH)),
        help='Optional backup of cookies and local storage')
    return parser.parse_args()


def run_login(args):
    profile = args.profile.expanduser().resolve()
    state_path = args.output.expanduser().resolve()
    profile.mkdir(parents=True, exist_ok=True)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        try:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile), headless=False, args=['--mute-audio'])
        except PlaywrightError as exc:
            raise RuntimeError('Could not open the Chromium profile. Stop all monitoring sessions '
                               'and close any other browser using this profile, then retry.') from exc
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto('https://www.chess.com/login', wait_until='domcontentloaded', timeout=60_000)
            print('\nComplete Chess.com login in the browser, including any verification challenge.')
            while True:
                input('When your Chess.com home page is visible, press Enter here to save the session: ')
                # Login providers can open another tab; inspect this profile's
                # Chess.com pages, not only the tab that started the flow.
                for candidate in context.pages:
                    url = urlparse(candidate.url)
                    if (url.hostname in {'chess.com', 'www.chess.com'}
                            and url.path.rstrip('/') == '/home'):
                        break
                else:
                    print('No Chess.com home page found in this browser. Finish signing in here, '
                          'open https://www.chess.com/home, then press Enter again.')
                    continue
                break
            context.storage_state(path=str(state_path))
            state_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
            print(f'Login saved in the Chromium profile. Backup saved to {state_path}')
        finally:
            context.close()


def main():
    try:
        run_login(parse_args())
    except (PlaywrightError, RuntimeError) as exc:
        print(f'Login setup failed: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('Login setup cancelled.', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
