"""Serve web/ on this computer only. Browsers allow USB access on localhost."""

import functools
import http.server
import sys
import webbrowser
from pathlib import Path


def web_root() -> Path:
    # PyInstaller unpacks bundled files into sys._MEIPASS
    base = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)
    return Path(base) / "web"


class Handler(http.server.SimpleHTTPRequestHandler):
    # Windows sometimes maps .js to text/plain, which blocks ES modules.
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript"}

    def log_message(self, *args):
        """Stay quiet: the windowed .exe has no stderr to log to."""


class Server(http.server.ThreadingHTTPServer):
    # On Windows, address reuse would let two servers share one port.
    allow_reuse_address = False


def serve(port: int = 8142, open_browser: bool = True) -> None:
    handler = functools.partial(Handler, directory=str(web_root()))
    with Server(("127.0.0.1", port), handler) as server:
        url = f"http://localhost:{port}/"
        print(f"Open {url} in Chrome or Edge. Press Ctrl+C to stop.")
        if open_browser:
            webbrowser.open(url)
        if sys.stderr is None:  # windowed .exe: no console to press Ctrl+C in
            import threading
            from tkinter import Tk, messagebox

            threading.Thread(target=server.serve_forever, daemon=True).start()
            Tk().withdraw()
            messagebox.showinfo("Cairn 142 Flasher for M9",
                                f"Running at {url}\nPress OK to stop.")
            server.shutdown()
            return
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
