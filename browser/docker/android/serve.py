"""Serve the browser phone on loopback or inside its unprivileged container."""
import argparse
from base64 import b64encode
from contextlib import ExitStack
from hashlib import file_digest
import os
from pathlib import Path
import secrets
import signal
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlencode


def nginx_path(path):
    value = str(path.resolve(strict=True))
    if any(c in value for c in '"\\$\r\n'):
        raise ValueError("Invalid NGINX file path.")
    return f'"{value}"'


def configuration(site, port, *, container=False, private=False):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid HTTP port.")
    template = Path(__file__).with_name("default.conf").read_text()
    if private:
        template = template.replace("# PRIVATE_INSTALL", "include private-install.conf;")
    listen = "8080" if container else f"127.0.0.1:{port}"
    servers = template.replace("listen 8080", f"listen {listen}").replace("/srv/android", nginx_path(site))
    return ("error_log stderr; pid nginx.pid; events {} http { access_log off; "
            "include /etc/nginx/mime.types; client_body_temp_path body; proxy_temp_path proxy; "
            "fastcgi_temp_path fastcgi; scgi_temp_path scgi; uwsgi_temp_path uwsgi;\n" + servers + "\n}\n")


def private_install(directory, site, apk, port):
    apk = apk.resolve(strict=True)
    if not apk.is_file() or apk.is_relative_to(site.resolve()) or apk.suffix.lower() != ".apk":
        raise ValueError("Select a regular .apk file outside the served site.")
    with apk.open("rb") as stream:
        if stream.read(4) != b"PK\x03\x04":
            raise ValueError("The supplied file is not an APK archive.")
        stream.seek(0)
        digest = b64encode(file_digest(stream, "sha256").digest()).decode("ascii")
    key = secrets.token_urlsafe(32)
    (directory / "private-install.conf").write_text(f"""
    location = /local-install.apk {{
        if ($request_method != GET) {{ return 405; }}
        if ($http_sec_fetch_site != same-origin) {{ return 404; }}
        if ($http_authorization != "Bearer {key}") {{ return 404; }}
        add_header Cache-Control "private, no-store" always;
        add_header Cross-Origin-Resource-Policy same-origin always;
        add_header X-Content-Type-Options nosniff always;
        default_type application/vnd.android.package-archive;
        alias {nginx_path(apk)};
    }}
""", encoding="utf-8")
    # The fragment is read once by the local page, never sent in an HTTP URL.
    fragment = urlencode({"install": key, "integrity": "sha256-" + digest})
    link = directory / "install-url"
    link.write_text(f"http://127.0.0.1:{port}/?landscape=1#{fragment}\n", encoding="ascii")
    return link


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, nargs="?", help="Runtime directory created by prepare.py")
    parser.add_argument("--container", action="store_true", help="Use the container cache and listen on port 8080")
    parser.add_argument("--apk", type=Path, help="Enable a private install link for this local APK")
    parser.add_argument("--port", type=int, default=8782)
    args = parser.parse_args()
    if args.container == bool(args.site):
        parser.error("Select a prepared site or --container, not both.")
    os.umask(0o077)
    with ExitStack() as stack:
        if args.container:
            from prepare import prepare
            if os.getuid() == 0:
                parser.error("The browser host must run as a non-root user.")
            cache = Path("/var/cache/wasmdroid") / str(os.getuid())
            cache.mkdir(exist_ok=True)
            site = Path(stack.enter_context(TemporaryDirectory(dir=cache))) / "site"
            prepare(site, cache=cache)
            directory = Path("/tmp/android-host")
            directory.mkdir(exist_ok=True)
            port = int(os.environ.get("VILLAGELIFE_ANDROID_PORT", "8782"))
        else:
            site, port = args.site, args.port
            if not (site / "_android/unkernel.wasm").is_file():
                parser.error("Run prepare.py first, and select its output directory.")
            directory = Path(stack.enter_context(TemporaryDirectory(prefix="android-web-host-")))

        config = directory / "nginx.conf"
        config.write_text(configuration(site, port, container=args.container, private=bool(args.apk)), encoding="utf-8")
        if args.apk:
            link = private_install(directory, site, args.apk, port)
            print(f"Private install link written to {link}", flush=True)
        command = ["nginx", "-p", str(directory) + "/", "-c", str(config), "-e", "stderr", "-g", "daemon off;"]
        with subprocess.Popen(command) as server:
            signal.signal(signal.SIGTERM, lambda *_: server.terminate())
            raise SystemExit(server.wait())


if __name__ == "__main__":
    main()
