"""Open the workspace in its own desktop window, or in the default browser when no window toolkit is installed."""

from pathlib import Path
from threading import Thread
import webbrowser

from .workspace import workspace_server


TITLE = "Windforma"
WINDOW = (1440, 920)
SMALLEST = (960, 640)


def window_toolkit():
    try:
        import webview
    except ImportError:
        return None
    return webview


def open_app(root: Path, port: int = 0, launcher: str | None = None, *, browser: bool = False, toolkit=None) -> str:
    if toolkit is None and not browser:
        toolkit = window_toolkit()
    with workspace_server(root, port, launcher) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        if toolkit is None or browser:
            print(f"Windforma: {url}", flush=True)
            webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            return "browser"
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            settings = getattr(toolkit, "settings", None)
            if settings is not None:
                settings["ALLOW_DOWNLOADS"] = True
            toolkit.create_window(TITLE, url, width=WINDOW[0], height=WINDOW[1], min_size=SMALLEST)
            toolkit.start()
        finally:
            server.shutdown()
            worker.join(timeout=5)
        return "window"
