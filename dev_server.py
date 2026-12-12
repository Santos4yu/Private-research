"""
The whole site on one computer: the built pages (dist/, `npm run build`) and
every /api/* route on the REAL serverless handlers in api/, with the same
address rules as vercel.json (Nov 23, the owner: "how can i just deploy it
local rn", after Vercel paused the account). Run: `python dev_server.py 8080`
with the settings in a .env file beside it, then open http://localhost:8080.

Originally the local-only dev server for predictions-site.
Serves the static files AND proxies every /api/* route to the REAL Vercel
serverless handlers in api/ (BaseHTTPRequestHandler subclasses) -- so local
testing reflects exactly what's deployed, including the auth gate. Not used
in production; Vercel runs api/*.py directly. Dev tooling only.

(Previously routed prediction/players/team-insights through the
netlify/functions/*.py dict-shaped wrappers instead -- those never carried
the auth gate added to api/*.py, so local testing silently diverged from
production. netlify/functions/ is kept only as non-functional reference,
per this project's established note that Netlify doesn't support Python
functions at all.)
"""

import importlib.util as _ilu
import socketserver
import sys
import traceback
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

API_DIR = Path(__file__).parent / "api"

# The settings: one .env (or .env.local) beside this file, read before any
# handler loads. The site's modules look for theirs in different places
# (some one folder up), so a single file here covers them all.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
    load_dotenv(Path(__file__).parent / ".env.local")
except ImportError:
    pass


def _load_handler(rel_path: str, file_path: Path | None = None):
    """Import an api/*.py handler module by file path -- needed because
    "team-insights.py" has a hyphen, not a valid `import` module name."""
    file_path = file_path or API_DIR / rel_path
    mod_name = "api_" + rel_path.replace("/", "_").replace("-", "_").replace(".py", "")
    spec = _ilu.spec_from_file_location(mod_name, file_path)
    mod = _ilu.module_from_spec(spec)
    # Registered, so a handler that reads another's code (kova_data.py reads
    # api/wnba.py) shares its caches instead of loading a second copy.
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod.handler


# All routes are Vercel-style: the handler classes ARE BaseHTTPRequestHandler
# subclasses with the identical do_GET(self) signature (self.path/headers/
# wfile/send_response, etc.), so calling the unbound method with OUR request
# instance as self works directly -- no need for a second real socket/request.
ROUTES = {
    "/api/prediction": _load_handler("prediction.py"),
    "/api/game-log-filters": _load_handler("game-log-filters.py"),
    "/api/players": _load_handler("players.py"),
    "/api/team-insights": _load_handler("team-insights.py"),
    "/api/slate": _load_handler("slate.py"),
    "/api/board": _load_handler("board.py"),
    "/api/v2-board": _load_handler("v2-board.py"),
    "/api/v2-admin": _load_handler("v2-admin.py"),
    "/api/nfl": _load_handler("nfl.py"),
    "/api/wnba": _load_handler("wnba.py"),
    "/api/session": _load_handler("session.py"),
    "/api/mlb-logo": _load_handler("mlb-logo.py"),
    # Kova (santos4yu/kova), the new research site: read-only, no login.
    "/api/kova": _load_handler("kova.py", Path(__file__).parent / "kova_data.py"),
}


def _rewrite(path: str) -> str:
    """vercel.json's API rewrites, so links work the same as on the live site."""
    parsed = urlparse(path)
    query = ("&" + parsed.query) if parsed.query else ""
    parts = parsed.path.strip("/").split("/")
    if parsed.path.startswith("/api/auth/") and len(parts) == 3:
        return f"/api/session?action={parts[2]}{query}"
    if parsed.path == "/api/whop/webhook":
        return f"/api/session?action=whop-webhook{query}"
    if parsed.path.startswith("/api/nfl/") and len(parts) == 3:
        return f"/api/nfl?resource={parts[2]}{query}"
    return path


class ThreadingHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # Production hardening. These headers do not pretend browser code can
        # be hidden, but they prevent framing, MIME sniffing, referrer leaks,
        # unnecessary browser capabilities, and accidental source caching.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        # Kova's pages live on another address and read /api/kova.
        kova = urlparse(self.path).path == "/api/kova"
        self.send_header("Cross-Origin-Resource-Policy", "cross-origin" if kova else "same-site")
        if urlparse(self.path).path == "/index.html" or urlparse(self.path).path == "/":
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def _page_path(self):
        """A page address with no file behind it is the app (index.html), as
        vercel.json's last rewrite does; /results is its own page."""
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            return
        local = Path(self.translate_path(parsed.path))
        if parsed.path != "/" and not local.exists():
            self.path = "/results.html" if parsed.path == "/results" else "/index.html"

    def do_GET(self):
        try:
            self.path = _rewrite(self.path)
            request_path = urlparse(self.path).path
            route_cls = ROUTES.get(request_path)
            if not route_cls:
                self._page_path()
            if route_cls:
                # Naively calling route_cls.do_GET(self) breaks the moment
                # a handler uses its own helper methods (every api/*.py
                # handler has a `_send` method dev_server's own Handler
                # class doesn't define) -- AttributeError. Instead, merge
                # route_cls's methods onto this already-initialized
                # instance by swapping __class__ to a combined type (route
                # methods take priority via MRO); safe here since both are
                # BaseHTTPRequestHandler subclasses sharing the same
                # request-time attributes (wfile, rfile, path, headers...).
                self.__class__ = type("_DispatchHandler", (route_cls, self.__class__), {})
                route_cls.do_GET(self)
                return
            super().do_GET()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass  # client disconnected mid-response — not a server problem
        except Exception:
            traceback.print_exc()
            try:
                self.send_response(500)
                self.end_headers()
            except Exception:
                pass

    def do_POST(self):
        try:
            self.path = _rewrite(self.path)
            route_cls = ROUTES.get(urlparse(self.path).path)
            if route_cls:
                self.__class__ = type("_DispatchHandler", (route_cls, self.__class__), {})
                route_cls.do_POST(self)
                return
            self.send_response(404)
            self.end_headers()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self.send_response(500)
                self.end_headers()
            except Exception:
                pass

    def do_OPTIONS(self):
        try:
            self.path = _rewrite(self.path)
            route_cls = ROUTES.get(urlparse(self.path).path)
            if route_cls and hasattr(route_cls, "do_OPTIONS"):
                self.__class__ = type("_DispatchHandler", (route_cls, self.__class__), {})
                route_cls.do_OPTIONS(self)
                return
            self.send_response(204)
            self.end_headers()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()

    def list_directory(self, path):
        # No folder listings: a folder with no page is the app, like the live site.
        self.path = "/index.html"
        return super().send_head()

    def log_message(self, fmt, *args):
        # Don't let logging itself blow up on a dead connection.
        try:
            super().log_message(fmt, *args)
        except Exception:
            pass


def daily_jobs(config_path: Path | None = None) -> list:
    """vercel.json's daily jobs ("crons") as (hour, minute, path), UTC."""
    import json
    crons = json.loads((config_path or Path(__file__).parent / "vercel.json").read_text())["crons"]
    jobs = []
    for cron in crons:
        minute, hour, *rest = cron["schedule"].split()
        if rest == ["*", "*", "*"] and minute.isdigit() and hour.isdigit():
            jobs.append((int(hour), int(minute), cron["path"]))
    return jobs


def due_jobs(jobs: list, now, done: set) -> list:
    """The paths due at `now` (a UTC datetime) that haven't run in this
    minute yet; marks them run in `done`."""
    due = []
    for hour, minute, path in jobs:
        slot = (now.date(), hour, minute, path)
        if now.hour == hour and now.minute == minute and slot not in done:
            done.add(slot)
            due.append(path)
    return due


def _run_daily_jobs(port: int) -> None:
    """The daily jobs, run by this server's own clock when it is the hosted
    copy (PROPSCOUT_CRONS=1, set in the Dockerfile): each at its UTC hour and
    minute, sent to this server as Vercel's scheduler sent them (CRON_SECRET
    as a Bearer token; Vercel's cron markers when it isn't set)."""
    import os
    import threading
    import time
    import urllib.request
    from datetime import datetime, timezone
    try:
        jobs = daily_jobs()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return
    def call(path):
        headers = {"User-Agent": "vercel-cron/1.0 (PropScout server)", "x-vercel-cron": "1"}
        secret = os.getenv("CRON_SECRET", "")
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
            with urllib.request.urlopen(request, timeout=900) as response:
                print(f"daily job {path}: {response.status}", flush=True)
        except Exception as error:  # noqa: BLE001
            print(f"daily job {path}: {error}", flush=True)
    def loop():
        done = set()
        while True:
            now = datetime.now(timezone.utc)
            for path in due_jobs(jobs, now, done):
                threading.Thread(target=call, args=(path,), daemon=True).start()
            done = {slot for slot in done if slot[0] == now.date()}
            time.sleep(20)
    threading.Thread(target=loop, daemon=True).start()
    print(f"daily jobs: {len(jobs)} scheduled", flush=True)


if __name__ == "__main__":
    import functools
    import os
    project_root = Path(__file__).parent
    # The built site (npm run build) when there is one, as the live site
    # serves; the working folder stays the project, as on Vercel.
    static_root = project_root / "dist" if (project_root / "dist").is_dir() else project_root
    port = int(os.getenv("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8793))
    if os.getenv("PROPSCOUT_CRONS") == "1":
        _run_daily_jobs(port)
    # Kova's saved answers and minute-by-minute PrizePicks lines, kept
    # current in the background (kova_data.start_background) on the hosted
    # copy; KOVA_BACKGROUND=1 or 0 turns it on or off anywhere.
    if os.getenv("KOVA_BACKGROUND", os.getenv("PROPSCOUT_CRONS", "0")) == "1":
        sys.modules["api_kova"].start_background()
    print(f"PropScout running: open http://localhost:{port}", flush=True)
    ThreadingHTTPServer(("", port), functools.partial(Handler, directory=str(static_root))).serve_forever()
