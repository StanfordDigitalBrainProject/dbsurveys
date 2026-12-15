"""Loopback-only static demo server, optionally mounting a private directory."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--private-dir', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    private = args.private_dir.resolve() if args.private_dir else None

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *arguments, **kwargs):
            super().__init__(*arguments, directory=str(root), **kwargs)

        def translate_path(self, path):
            requested = unquote(urlsplit(path).path)
            if requested.startswith('/private-demo/'):
                if private is None:
                    return str(root / '__private_mount_disabled__')
                candidate = (private / requested.removeprefix('/private-demo/')).resolve()
                if not candidate.is_relative_to(private):
                    return str(root / '__outside_private_mount__')
                return str(candidate)
            return super().translate_path(path)

    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as server:
        print(f'http://127.0.0.1:{server.server_port}/visual_search_prototype/', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
