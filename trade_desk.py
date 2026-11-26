"""Launch the local Persian UI: python trade_desk.py [--no-browser]."""
import argparse
from pathlib import Path
import os
import threading
import webbrowser


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--data-dir', action='append', default=[], help='additional read-only candle directory')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent
    temporary = root / 'outputs/_tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    os.environ['TEMP'] = os.environ['TMP'] = str(temporary)
    from engine_ui.server import create_server
    try:
        server = create_server(args.port, data_dirs=args.data_dir)
    except (OSError, ValueError) as exc:
        parser.error(f'Cannot start local desk on port {args.port}: {exc}. Try --port 8766.')
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'Trade Desk: {url}', flush=True)
    print('Press Ctrl+C to close the desk and stop its active engine run.', flush=True)
    if not args.no_browser:
        threading.Timer(.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.manager.close()
        server.server_close()


if __name__ == '__main__':
    main()
