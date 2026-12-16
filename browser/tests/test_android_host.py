from base64 import b64encode
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
import shutil
import socket
from tempfile import TemporaryDirectory
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from docker.android.prepare import fetch, prepare
from docker.android.serve import configuration, private_install
from smoke_deployment import running


class AndroidHostTests(unittest.TestCase):
    def test_unverified_download_cannot_publish_or_overwrite_a_runtime(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            site = root / "site"
            (root / "release.json").write_bytes(b"x" * 2522)
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                prepare(site, root)
            self.assertFalse(site.exists())
            site.mkdir()
            (site / "index.html").write_text("keep")
            with self.assertRaises(FileExistsError):
                prepare(site, root)
            self.assertEqual((site / "index.html").read_text(), "keep")

    def test_cache_reuses_only_verified_public_files(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "cache"
            cache.mkdir()
            source = root / "phone.gz"
            source.write_bytes(b"first")
            digest = sha256(source.read_bytes()).hexdigest()
            url = "https://example.invalid/phone.gz"
            fetch(url, root, root / "initial", 5, digest, cache)
            source.unlink()
            fetch(url, root, root / "offline", 5, digest, cache)
            self.assertEqual((root / "offline").read_bytes(), b"first")
            (cache / digest).write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "Cached SHA-256 mismatch"):
                fetch(url, root, root / "corrupt", 5, digest, cache)
            self.assertFalse((root / "corrupt").exists())

    @contextmanager
    def host(self, *, private=False):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            site = root / "site"
            (site / "_android").mkdir(parents=True)
            (site / "_android/unkernel.wasm").write_bytes(b"\0asm")
            disk = site / "files/distros/android-demo.erofs"
            disk.parent.mkdir(parents=True)
            disk.write_bytes(b"sample disk")
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            origin = f"http://127.0.0.1:{port}"
            config = root / "nginx.conf"
            config.write_text(configuration(site, port, private=private))
            link = None
            if private:
                app = root / "private.apk"
                app.write_bytes(b"PK\x03\x04private fixture")
                link = private_install(root, site, app, port)

            def request(path, method="GET", **headers):
                with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as http:
                    http.request(method, path, headers=headers)
                    reply = http.getresponse()
                    return reply.status, reply.headers, reply.read()

            with running(["nginx", "-p", folder + "/", "-c", str(config), "-g", "daemon off;"]) as nginx:
                for _ in range(50):
                    self.assertIsNone(nginx.poll(), "NGINX stopped during startup")
                    try:
                        request("/_android/unkernel.wasm")
                        break
                    except ConnectionRefusedError:
                        time.sleep(.1)
                else:
                    self.fail("NGINX did not start")
                yield request, origin, site, link

    @unittest.skipUnless(shutil.which("nginx"), "Requires system NGINX")
    def test_isolated_byte_ranges_and_no_upload_or_network_relay(self):
        with self.host() as (request, origin, site, _):
            status, headers, body = request("/_android/unkernel.wasm")
            self.assertEqual((status, headers["Content-Type"], body), (200, "application/wasm", b"\0asm"))
            self.assertEqual(headers["Cross-Origin-Opener-Policy"], "same-origin")
            self.assertEqual(headers["Cross-Origin-Embedder-Policy"], "require-corp")
            self.assertIn("connect-src 'self' blob: data:;", headers["Content-Security-Policy"])
            status, headers, body = request("/files/distros/android-demo.erofs", Range="bytes=2-5")
            self.assertEqual((status, headers["Content-Range"], body), (206, "bytes 2-5/11", b"mple"))
            self.assertEqual(request("/session", "POST", Origin=origin)[0], 204)
            self.assertEqual(request("/session", "POST", Origin="https://other.invalid")[0], 403)
            self.assertEqual(request("/", Host="other.invalid")[0], 403)
            self.assertEqual(request("/wisp/", Upgrade="websocket")[0], 404)
            self.assertEqual(request("/share/room")[0], 404)
            self.assertEqual(request("/api/village")[0], 404)
            self.assertEqual(request("/files/upload.apk", "POST")[0], 404)
            self.assertFalse((site / "files/upload.apk").exists())
            (site / "local-install.apk").write_bytes(b"never served from the web root")
            self.assertEqual(request("/local-install.apk")[0], 404)

    @unittest.skipUnless(shutil.which("nginx"), "Requires system NGINX")
    def test_private_link_only_serves_the_selected_package_on_same_origin(self):
        with self.host(private=True) as (request, origin, site, link):
            app = site.parent / "private.apk"
            url = urlsplit(link.read_text().strip())
            self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}?{url.query}", origin + "/?landscape=1")
            fields = parse_qs(url.fragment)
            digest = b64encode(sha256(app.read_bytes()).digest()).decode()
            self.assertEqual(fields["integrity"], ["sha256-" + digest])
            headers = {"Sec-Fetch-Site": "same-origin", "Authorization": "Bearer " + fields["install"][0]}
            status, reply, body = request("/local-install.apk", **headers)
            self.assertEqual((status, body), (200, app.read_bytes()))
            self.assertIn("no-store", reply["Cache-Control"])
            self.assertEqual(request("/local-install.apk", **{"Sec-Fetch-Site": "same-origin"})[0], 404)
            self.assertEqual(request("/local-install.apk", Authorization=headers["Authorization"])[0], 404)
            self.assertEqual(request("/local-install.apk", **{**headers, "Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(request("/local-install.apk", "POST", **headers)[0], 405)
            self.assertEqual(request("/private.apk", **headers)[0], 404)
            self.assertEqual(request("/install-url", **headers)[0], 404)
