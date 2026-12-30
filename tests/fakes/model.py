"""A model server of both API shapes that keeps what it was sent."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Model:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict, str]] = []  # path, body, Authorization
        self.answer = "{}"
        self.redirect = ""
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                auth = self.headers.get("Authorization", "")
                owner.requests.append((self.path, body, auth))
                if owner.redirect:
                    self.send_response(307)
                    self.send_header("Location", owner.redirect + self.path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                message = {"content": owner.answer}
                if self.path.endswith("/chat/completions"):
                    reply = {"choices": [{"message": message}]}
                else:
                    reply = {"message": message}
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
