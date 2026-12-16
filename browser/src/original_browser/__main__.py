import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import re
import secrets
import sqlite3
from threading import BoundedSemaphore
from urllib.parse import urlsplit
import zipfile
import zlib

from .access import BrowserAccess
from .assets import OriginalAssets, prepare_assets
from .game import ActionError, BrowserVillage
from .saves import import_save, new_directory, read_key, write_state


LOG = logging.getLogger("original_browser")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/music.js": ("music.js", "text/javascript; charset=utf-8"),
    "/dotnet/client.js": ("dotnet/client.js", "text/javascript; charset=utf-8"),
    "/terrain.js": ("terrain.js", "text/javascript; charset=utf-8"),
    "/workmenu.js": ("workmenu.js", "text/javascript; charset=utf-8"),
    "/care.js": ("care.js", "text/javascript; charset=utf-8"),
    "/housing.js": ("housing.js", "text/javascript; charset=utf-8"),
    "/relationships.js": ("relationships.js", "text/javascript; charset=utf-8"),
    "/settlement.js": ("settlement.js", "text/javascript; charset=utf-8"),
    "/inventory.js": ("inventory.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
STATIC_ROOT = Path(__file__).with_name("wwwroot")
FRAMEWORK = re.compile(r"/dotnet/_framework/([A-Za-z0-9][A-Za-z0-9_.-]*\.(js|wasm|dat))")
FRAMEWORK_MIME = {"js": "text/javascript; charset=utf-8", "wasm": "application/wasm",
                  "dat": "application/octet-stream"}
TILE = re.compile(r"/api/terrain/([1-9][0-9]?)/([0-9])/([0-9])")
SPRITE = re.compile(r"/api/sprite/([0-9a-f]{32})")
FRAME = re.compile(r"/api/frame/([0-9a-f]{32})")
AVATAR = re.compile(r"/api/avatar/([0-9a-f]{32})")
HOST = re.compile(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", re.IGNORECASE)
MAX_ACTION = 4096
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; media-src 'self' blob:; frame-ancestors 'none'; "
       "object-src 'none'; base-uri 'none'; form-action 'none'")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, village, key, *, static):
        self.village = village
        self.access = BrowserAccess(key)
        self.instance = secrets.token_hex(8)
        self.static = static
        self.slots = BoundedSemaphore(16)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    timeout = 8
    server: Server

    def log_message(self, _format, *_args):
        pass

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Village-Instance", self.server.instance)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, body):
        self._send(status, json.dumps(body, separators=(",", ":"), allow_nan=False).encode(), "application/json")

    def _validate_browser(self):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or not HOST.fullmatch(hosts[0]):
            raise ActionError("Use the local Village Life host.", 403)
        origin = self.headers.get_all("Origin", [])
        if (origin and origin != ["http://" + hosts[0]]
                or self.headers.get("Sec-Fetch-Site") not in {None, "none", "same-origin"}):
            raise ActionError("Cross-origin requests are not allowed.", 403)

    def _route(self, write):
        self._validate_browser()
        path = urlsplit(self.path).path
        if not write and path == "/api/health":
            self._json(200, {"service": "villagelife-original-browser", "instance": self.server.instance})
            return
        if not write and self.server.static and path in STATIC:
            name, mime = STATIC[path]
            if path == "/dotnet/client.js" and not (STATIC_ROOT / name).is_file():
                raise ActionError("Publish src/VillageLife.Client before opening a village.", 503)
            self._send(200, (STATIC_ROOT / name).read_bytes(), mime)
            return
        if not write and self.server.static and (match := FRAMEWORK.fullmatch(path)):
            file = STATIC_ROOT / "dotnet" / "_framework" / match[1]
            if file.is_symlink() or not file.is_file():
                raise ActionError("Missing .NET browser resource.", 404)
            self._send(200, file.read_bytes(), FRAMEWORK_MIME[match[2]])
            return
        if not path.startswith("/api/"):
            raise ActionError("Not found.", 404)

        auth = self.headers.get_all("Authorization", [])
        header = auth[0].encode("latin-1") if len(auth) == 1 else b""
        host = self.headers["Host"]
        if not self.server.access.allows(header, host):
            raise ActionError("Enter the play copy's access key to unlock this browser tab.", 401)
        village = self.server.village
        if not write and path == "/api/village":
            self._json(200, village.snapshot())
        elif not write and (match := TILE.fullmatch(path)):
            self._send(200, village.assets.tile(*(int(i) for i in match.groups())), "application/octet-stream")
        elif not write and (match := SPRITE.fullmatch(path)):
            self._send(200, village.sprites.rgba(match[1]), "application/octet-stream")
        elif not write and (match := FRAME.fullmatch(path)):
            self._send(200, village.sprites.frame(match[1]), "application/octet-stream")
        elif not write and (match := AVATAR.fullmatch(path)):
            self._json(200, village.avatars.load(match[1]))
        elif not write and path == "/api/environment/river":
            self._send(200, village.river, "application/octet-stream")
        elif not write and path == "/api/music":
            self._send(200, village.music(), "audio/mpeg")
        elif write and path in {"/api/action", "/api/recipes", "/api/materials", "/api/unlock"}:
            lengths = self.headers.get_all("Content-Length", [])
            if (self.headers.get("Transfer-Encoding") is not None or len(lengths) != 1
                    or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 1 <= int(lengths[0]) <= MAX_ACTION):
                raise ActionError("Invalid action length or framing.")
            if self.headers.get_content_type() != "application/json":
                raise ActionError("An action requires application/json.", 415)
            body = self.rfile.read(int(lengths[0]))
            if len(body) != int(lengths[0]):
                raise ActionError("Truncated action.")
            request = json.loads(body)
            if path == "/api/unlock":
                if not self.server.access.is_owner(header):
                    raise ActionError("Only the play-copy key can unlock a new session.", 403)
                if request != {}:
                    raise ActionError("Unlock does not accept additional fields.")
                self._json(200, self.server.access.issue(host))
            else:
                endpoint = {"/api/recipes": village.recipes, "/api/materials": village.materials, "/api/action": village.act}
                self._json(200, endpoint[path](request))
        else:
            raise ActionError("Not found.", 404)

    def _handle(self, write):
        try:
            self._route(write)
        except ActionError as exc:
            self._json(exc.status, {"error": str(exc)})
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            self._json(400, {"error": "Invalid action JSON."})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except KeyError:
            LOG.warning("An original asset or definition requested by the browser is missing.")
            self._json(404, {"error": "An original asset or definition is missing."})
        except (OSError, sqlite3.Error, ValueError, zlib.error):
            LOG.error("An original village or asset could not be read.")
            self._json(500, {"error": "The original village or asset could not be read."})

    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Play a local copy of Village Life (original assets and save format).")
    commands = parser.add_subparsers(dest="command", required=True)
    assets = commands.add_parser("prepare-assets", help="Prepare a private asset directory from the test APK, XAPK or OBB")
    assets.add_argument("source", type=Path)
    assets.add_argument("output", type=Path)
    restore = commands.add_parser("import-save", help="Copy a standalone Revival SQLite backup or legacy private_state")
    restore.add_argument("source", type=Path)
    restore.add_argument("state", type=Path)
    restore.add_argument("--village", help="Select a particular village ID or legacy profile filename stem")
    fresh = commands.add_parser("new", help="Prepare a new profile at the start of the tutorial (requires the native client to play)")
    fresh.add_argument("state", type=Path)
    serve = commands.add_parser("serve")
    serve.add_argument("--assets", required=True, type=Path)
    serve.add_argument("--state", required=True, type=Path)
    serve.add_argument("--port", type=int, default=8781)
    serve.add_argument("--api-only", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        if args.command == "prepare-assets":
            with new_directory(args.output) as directory:
                prepare_assets(args.source, directory)
            print("Original assets prepared. No executable or capability key was copied.")
        elif args.command == "import-save":
            import_save(args.source, args.state, args.village)
            print("Original save copied. Source files were not changed.")
        elif args.command == "new":
            with new_directory(args.state) as directory:
                write_state(directory, "fresh")
            print("New profile prepared. First launch starts at the initial checkpoint. "
                  "The browser cannot play the native tutorial yet.")
        elif args.command == "serve":
            if not 0 <= args.port <= 65535:
                raise ValueError("Invalid local port.")
            key = read_key(args.state)
            village = BrowserVillage(OriginalAssets(args.assets), args.state, key)
            with Server(("127.0.0.1", args.port), village, key, static=not args.api_only) as server:
                print(f"Original browser listening on http://127.0.0.1:{server.server_port}/", flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except FileExistsError:
        parser.exit(2, "Choose a new output directory; an existing play copy will not be overwritten.\n")
    except (OSError, sqlite3.Error, zipfile.BadZipFile, zlib.error):
        parser.exit(2, "Could not read the selected game files or start the local server.\n")
    except (ValueError, KeyError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
