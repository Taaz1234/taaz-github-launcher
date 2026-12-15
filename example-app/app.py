"""Copy this file and Dockerfile to the root of your new public repository."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import html

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/health':
            body = b'ok'
            content_type = 'text/plain'
        else:
            path = Path('/data/first-start.txt')
            if not path.exists():
                from datetime import datetime, timezone
                path.write_text(datetime.now(timezone.utc).isoformat())
            title = html.escape(os.environ.get('APP_TITLE', 'Mi proyecto ya funciona'))
            body = f'<!doctype html><html lang="es"><meta charset="utf-8"><title>{title}</title><body style="background:#101210;color:#d2f883;font:24px system-ui;padding:10vw"><h1>{title}</h1><p>Desplegado con Taaz GitHub Launcher.</p><small>Datos conservados desde: {html.escape(path.read_text())}</small></body></html>'.encode()
            content_type = 'text/html; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

HTTPServer(('0.0.0.0', 8000), Handler).serve_forever()
