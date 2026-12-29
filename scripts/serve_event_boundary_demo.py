#!/usr/bin/env python3
"""Serve event_boundary_pilot against a private trial build, on this machine only.

    python3 scripts/serve_event_boundary_demo.py --build /private/build

Open the printed address in Chrome. `?group_index=N` picks list N the way the
deploy host does. The page mirrors the host contract: `window.efVars`,
`window.dataSync()` after consent and after each clip but the last, and an
on_finish upload. Each save is kept in memory, and with --save-dir also written
there as a session record that `python3 -m analysis.event_boundary` reads.
Nothing leaves this machine except jsPsych itself, which loads from a public CDN
unless --jspsych-dir names a local copy (a deploy server's static/jspsych7 folder).
"""
import argparse
import json
import re
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = ROOT / 'event_boundary_pilot'
CDN = {
    'jspsych.js': 'https://cdn.jsdelivr.net/npm/jspsych@7.3.1/dist/index.browser.min.js',
    'jspsych.css': 'https://cdn.jsdelivr.net/npm/jspsych@7.3.1/css/jspsych.css',
    'plugin-html-button-response.js':
        'https://cdn.jsdelivr.net/npm/@jspsych/plugin-html-button-response@1.1.2/dist/index.browser.min.js',
    'plugin-instructions.js': 'https://cdn.jsdelivr.net/npm/@jspsych/plugin-instructions@1.1.3/dist/index.browser.min.js',
    'plugin-call-function.js': 'https://cdn.jsdelivr.net/npm/@jspsych/plugin-call-function@1.1.2/dist/index.browser.min.js',
}

# No doctype, like the deploy host page.
PAGE = """<html><head><meta charset="utf-8"><title>Event boundary pilot (local demo)</title>
<script>
window.efVars = %(ef_vars)s;
window.eventBoundaryPilotStudyBase = '/study/';
</script>
%(tags)s</head><body><script>
(function () {
  var session = %(session)s;
  function body(finished) {
    return JSON.stringify({session: session, finished: finished, dateTime: Date.now(),
      trialdata: jsPsych.data.get().values()});
  }
  function post(finished) {
    return fetch('/demo-save', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: body(finished)});
  }
  window.dataSync = function () { post(false); };
  window.jsPsych = initJsPsych({on_finish: function () {
    post(true).then(function () {
      document.body.innerHTML = '<p style="margin:80px;font:18px system-ui">Demo complete. ' +
        'Responses were saved by the local demo server.</p>';
    });
  }});
  event_boundary_pilot_init();
  jsPsych.run(event_boundary_pilot_experiment);
})();
</script></body></html>
"""


def asset_tags(jspsych_dir):
    """Script and style tags in the order config.json lists them."""
    run = json.loads((EXPERIMENT / 'config.json').read_text())[0]['run']
    tags = []
    for asset in run:
        name = asset.rsplit('/', 1)[-1]
        if asset.startswith('static/jspsych7/'):
            href = f'/jspsych7/{name}' if jspsych_dir else CDN[name]
        else:
            href = f'/event_boundary_pilot/{asset}'
        tags.append(f'<link rel="stylesheet" href="{href}">' if name.endswith('.css')
                    else f'<script src="{href}"></script>')
    return '\n'.join(tags)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--build', type=Path, required=True, help='trial build folder; its study/ folder is served')
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--jspsych-dir', type=Path, help='local folder with jspsych.js and the three plugins')
    parser.add_argument('--save-dir', type=Path, help='write each save here as a session record')
    args = parser.parse_args()
    build = args.build.resolve() / 'study'
    if not (build / 'manifest.json').exists():
        parser.error(f'{build} has no manifest.json')
    mounts = {'/study/': build, '/event_boundary_pilot/': EXPERIMENT}
    if args.jspsych_dir:
        mounts['/jspsych7/'] = args.jspsych_dir.resolve()
    save_dir = args.save_dir.resolve() if args.save_dir else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)
    tags = asset_tags(args.jspsych_dir)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *arguments, **kwargs):
            super().__init__(*arguments, directory=str(EXPERIMENT), **kwargs)

        def log_message(self, *arguments):
            pass

        def translate_path(self, path):
            requested = unquote(urlsplit(path).path)
            for prefix, folder in mounts.items():
                if requested.startswith(prefix):
                    candidate = (folder / requested[len(prefix):]).resolve()
                    return str(candidate) if candidate.is_relative_to(folder) else str(folder / '__outside__')
            return str(EXPERIMENT / '__not_served__')

        def end_headers(self):
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Cache-Control', 'no-cache')
            super().end_headers()

        def do_GET(self):
            parts = urlsplit(self.path)
            if parts.path == '/':
                query = parse_qs(parts.query)
                ef_vars = {}
                if query.get('group_index', [''])[0].isdigit():
                    ef_vars['group_index'] = int(query['group_index'][0])
                page = PAGE % dict(ef_vars=json.dumps(ef_vars), tags=tags, session=json.dumps('demo-' + uuid.uuid4().hex[:12]))
                data = page.encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range', ''))
            path = Path(self.translate_path(self.path))
            if not match or not path.is_file():
                return super().do_GET()
            size = path.stat().st_size
            start = int(match[1]) if match[1] else max(0, size - int(match[2] or 0))
            end = min(size - 1, int(match[2])) if match[1] and match[2] else size - 1
            if start > end:
                self.send_error(416)
                return
            self.send_response(206)
            self.send_header('Content-Type', self.guess_type(str(path)))
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            with open(path, 'rb') as handle:
                handle.seek(start)
                self.wfile.write(handle.read(end - start + 1))

        def do_POST(self):
            if urlsplit(self.path).path != '/demo-save':
                self.send_error(404)
                return
            record = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            if not isinstance(record, dict) or not re.fullmatch(r'demo-[0-9a-f]{12}', str(record.get('session'))):
                self.send_error(400)
                return
            if save_dir:
                name = f"{record['session']}.{'final' if record.get('finished') else 'progress'}.json"
                record['save_received_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                (save_dir / name).write_text(json.dumps(record))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
