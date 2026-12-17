"""Serve the browser phone on loopback or inside its unprivileged container."""
import argparse
from base64 import b64encode
from contextlib import ExitStack
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from zipfile import BadZipFile, ZipFile


def base_path(value):
    if value == "/":
        return ""
    if not re.fullmatch(r"(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+/?", value) or ".." in value:
        raise ValueError("BASE_URL must be an absolute path, e.g. /village-life or /.")
    return value.rstrip("/")


def mount_rules(prefix):
    if not prefix:
        return ""
    pattern = prefix.replace(".", r"\.")
    # Only rewrite the pinned page's web URLs, not guest filesystem paths,
    # inline boot scripts, binary images or byte-range responses.
    refs = ('"/assets/', "url(/assets/", "`/assets/", "`/_android/", "`/files/", "`/lineage/", "`/distros/",
            "`/session`", "`/licenses.md`", "`/releases.json`", "return`/`+",
            "location.pathname!==`/`", "href:`/`", "base:`/`")
    filters = "\n    ".join(f"sub_filter '{ref}' '{ref.replace('/', prefix + '/', 1)}';" for ref in refs)
    return f"""
    if ($uri = {prefix}) {{ return 308 {prefix}/$is_args$args; }}
    if ($uri !~ ^{pattern}/) {{ return 404; }}
    rewrite ^{pattern}/(.*)$ /$1 last;
    sub_filter_once off;
    sub_filter_types application/javascript text/css;
    {filters}
"""


def hosted_apk(data):
    directory = data / "apk"
    if directory.is_symlink():
        raise ValueError("The apk directory must not be a symlink.")
    if not directory.exists():
        return None
    if not directory.is_dir():
        raise ValueError("Expected an apk directory under the data volume.")
    files = [p for p in directory.iterdir() if not p.name.startswith(".") and p.suffix.lower() == ".apk"]
    if not files:
        return None
    if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
        raise ValueError("Place exactly one regular APK file in the apk directory.")
    try:
        with ZipFile(files[0]) as archive:
            archive.getinfo("AndroidManifest.xml")
    except (BadZipFile, KeyError) as error:
        raise ValueError("The hosted APK must be a ZIP archive with an AndroidManifest.xml.") from error
    return files[0]


def nginx_path(path):
    value = str(path.resolve(strict=True))
    if any(c in value for c in '"\\$\r\n'):
        raise ValueError("Invalid NGINX file path.")
    return f'"{value}"'


def configuration(site, port, *, container=False, private=False, base_url="/", game=None):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid HTTP port.")
    prefix = base_path(base_url)
    template = Path(__file__).with_name("default.conf").read_text()
    origin = '""'
    if prefix and not private:
        origin = "$android_https_origin"
        # Shared links may navigate to the page, never to a package or session endpoint.
        entry = prefix.replace(".", r"\.")
        template = template.replace("# PORTAL_ENTRY", f"~^(same-site|cross-site):GET:navigate:document:{entry}/?$ 0;")
    template = template.replace("__PROXY_ORIGIN__", origin).replace("# BASE_URL", mount_rules(prefix))
    game_config = {}
    if private:
        template = template.replace("# APK_ROUTE", "include private-install.conf;")
    elif game:
        template = template.replace("# APK_ROUTE", apk_route(site, game))
        game_config["integrity"] = apk_integrity(game)
    template = template.replace("__GAME_CONFIG__", json.dumps(game_config))
    listen = "8080" if container else f"127.0.0.1:{port}"
    servers = template.replace("listen 8080", f"listen {listen}").replace("/srv/android", nginx_path(site))
    return ("error_log stderr; pid nginx.pid; events {} http { access_log off; "
            "include /etc/nginx/mime.types; client_body_temp_path body; proxy_temp_path proxy; "
            "fastcgi_temp_path fastcgi; scgi_temp_path scgi; uwsgi_temp_path uwsgi;\n" + servers + "\n}\n")


def apk_integrity(apk):
    with apk.open("rb") as stream:
        if stream.read(4) != b"PK\x03\x04":
            raise ValueError("The supplied file is not an APK archive.")
        stream.seek(0)
        digest = b64encode(file_digest(stream, "sha256").digest()).decode("ascii")
    return "sha256-" + digest


def apk_route(site, apk, key=None):
    apk = apk.resolve(strict=True)
    if not apk.is_file() or apk.is_relative_to(site.resolve()) or apk.suffix.lower() != ".apk":
        raise ValueError("Select a regular .apk file outside the served site.")
    endpoint = "local-install.apk" if key else "game.apk"
    auth = f'if ($http_authorization != "Bearer {key}") {{ return 404; }}' if key else ""
    return f"""
    location = /{endpoint} {{
        if ($request_method != GET) {{ return 405; }}
        if ($http_sec_fetch_site != same-origin) {{ return 404; }}
        {auth}
        add_header Cache-Control "private, no-store" always;
        add_header Cross-Origin-Resource-Policy same-origin always;
        add_header X-Content-Type-Options nosniff always;
        default_type application/vnd.android.package-archive;
        alias {nginx_path(apk)};
    }}
"""


def private_install(directory, site, apk, port, base_url="/"):
    prefix = base_path(base_url)
    key = secrets.token_urlsafe(32)
    route = apk_route(site, apk, key)
    fragment = urlencode({"install": key, "integrity": apk_integrity(apk)})
    (directory / "private-install.conf").write_text(route, encoding="utf-8")
    # The fragment is read once by the local page, never sent in an HTTP URL.
    link = directory / "install-url"
    link.write_text(f"http://127.0.0.1:{port}{prefix}/?landscape=1#{fragment}\n", encoding="ascii")
    return link


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, nargs="?", help="Runtime directory created by prepare.py")
    parser.add_argument("--container", action="store_true", help="Use the container cache and listen on port 8080")
    parser.add_argument("--apk", type=Path, help="Enable a private install link for this local APK")
    parser.add_argument("--data", type=Path, help="Data volume; a single APK under apk/ is offered to visitors")
    parser.add_argument("--port", type=int, default=8782)
    args = parser.parse_args()
    if args.container == bool(args.site):
        parser.error("Select a prepared site or --container, not both.")
    base_url = os.environ.get("BASE_URL", "/")
    base_path(base_url)
    data = args.data or (Path("/app/data") if args.container else None)
    game = hosted_apk(data) if data and not args.apk else None
    os.umask(0o077)
    with ExitStack() as stack:
        if args.container:
            from prepare import prepare
            if os.getuid() == 0:
                parser.error("The browser host must run as a non-root user.")
            cache = data / str(os.getuid())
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
        config.write_text(configuration(site, port, container=args.container, private=bool(args.apk),
                                        base_url=base_url, game=game), encoding="utf-8")
        if args.apk:
            link = private_install(directory, site, args.apk, port, base_url)
            print(f"Private install link written to {link}", flush=True)
        elif game:
            print("Hosted APK enabled: visitors can download the selected APK.", flush=True)
        command = ["nginx", "-p", str(directory) + "/", "-c", str(config), "-e", "stderr", "-g", "daemon off;"]
        with subprocess.Popen(command) as server:
            signal.signal(signal.SIGTERM, lambda *_: server.terminate())
            raise SystemExit(server.wait())


if __name__ == "__main__":
    main()
