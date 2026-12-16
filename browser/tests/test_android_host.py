from base64 import b64encode
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import socket
from tempfile import TemporaryDirectory
import time
import unittest
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from docker.android.prepare import fetch, prepare
from docker.android.serve import configuration, hosted_apk, private_install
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

    def test_invalid_mounts_are_rejected_before_nginx_configuration(self):
        for path in ("example", "https://other.invalid", "//bad", "/a//b", "/../test",
                     "/a/.", "/a%2fb", "/a?b", "/a#b", "/app;", "/app\nroot"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "BASE_URL"):
                configuration(Path.cwd(), 8080, base_url=path)

    def test_volume_rejects_ambiguous_or_indirect_packages(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            self.assertIsNone(hosted_apk(data))
            directory = data / "apk"
            directory.mkdir()
            (directory / "unfinished.apk.part").touch()
            self.assertIsNone(hosted_apk(data))
            app = directory / "game.apk"
            app.write_bytes(b"not an APK")
            with self.assertRaisesRegex(ValueError, "AndroidManifest"):
                hosted_apk(data)
            (directory / "another.APK").touch()
            with self.assertRaisesRegex(ValueError, "exactly one"):
                hosted_apk(data)
            (directory / "another.APK").unlink()
            app.unlink()
            app.symlink_to(data / "unrelated")
            with self.assertRaisesRegex(ValueError, "regular APK"):
                hosted_apk(data)

    @contextmanager
    def host(self, *, private=False, base_url="/", data=None):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            site = root / "site"
            site.mkdir()
            (site / "index.html").write_text('<script src="/assets/android.js"></script>')
            (site / "assets").mkdir()
            (site / "assets/android.js").write_text(
                "new URL(`/assets/worker.js`,import.meta.url);fetch(`/session`);"
                "const target=`/lineage/v6/1080/set.json`, disk=`/files/distros/phone.erofs`, guest=`/data/app`;"
            )
            (site / "assets/android.css").write_text("body{background:url(/assets/icon.svg)}")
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
            config.write_text(configuration(site, port, private=private, base_url=base_url,
                                            game=hosted_apk(data) if data else None))
            link = None
            if private:
                app = root / "private.apk"
                app.write_bytes(b"PK\x03\x04private fixture")
                link = private_install(root, site, app, port, base_url)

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
            self.assertEqual(json.loads(request("/game.json")[2]), {})
            self.assertEqual(request("/files/upload.apk", "POST")[0], 404)
            self.assertFalse((site / "files/upload.apk").exists())
            (site / "local-install.apk").write_bytes(b"never served from the web root")
            self.assertEqual(request("/local-install.apk")[0], 404)

    @unittest.skipUnless(shutil.which("nginx"), "Requires system NGINX")
    def test_prefixed_site_behind_tls_proxy(self):
        prefix = "/games/village-life"
        with self.host(base_url=prefix + "/") as (request, _, _, _):
            proxy = {"Host": "games.example.test", "X-Forwarded-Proto": "https"}
            referral = {**proxy, "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
            status, headers, _ = request(prefix + "?landscape=1", **referral)
            self.assertEqual((status, headers["Location"]), (308, prefix + "/?landscape=1"))
            status, headers, body = request(prefix + "/", **referral)
            self.assertEqual(status, 200)
            self.assertEqual(request(prefix + "/assets/android.js", **referral)[0], 403)
            self.assertEqual(request(prefix + "/session", "POST", Origin="https://games.example.test", **referral)[0], 403)
            self.assertIn(b'src="/games/village-life/assets/android.js"', body)
            self.assertEqual(headers["Cross-Origin-Embedder-Policy"], "require-corp")
            self.assertEqual(headers["Cross-Origin-Opener-Policy"], "same-origin")
            self.assertEqual(request(prefix + "/healthz", **proxy)[0], 200)
            script = request(prefix + "/assets/android.js", **proxy)[2]
            for url in ("/assets/worker.js", "/session", "/lineage/v6/1080/set.json", "/files/distros/phone.erofs"):
                self.assertIn((prefix + url).encode(), script)
            self.assertIn(b"`/data/app`", script)
            self.assertIn(b"url(/games/village-life/assets/icon.svg)",
                          request(prefix + "/assets/android.css", **proxy)[2])
            status, headers, body = request(prefix + "/files/distros/android-demo.erofs", Range="bytes=2-5", **proxy)
            self.assertEqual((status, headers["Content-Range"], body), (206, "bytes 2-5/11", b"mple"))
            self.assertEqual(request(prefix + "/_android/unkernel.wasm", **proxy)[2], b"\0asm")
            self.assertEqual(request(prefix + "/session", "POST", Origin="https://games.example.test", **proxy)[0], 204)
            self.assertEqual(request(prefix + "/session", "POST", Origin="https://other.invalid", **proxy)[0], 403)
            for outside in ("/", "/healthz", "/session", "/assets/android.js", prefix + "-other/", prefix + "/wisp/"):
                self.assertEqual(request(outside, **proxy)[0], 404, outside)

    @unittest.skipUnless(shutil.which("nginx"), "Requires system NGINX")
    def test_only_the_selected_volume_app_is_available_to_the_browser(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            (data / "apk").mkdir()
            app = data / "apk/Village Life v2.apk"
            with ZipFile(app, "w") as archive:
                archive.writestr("AndroidManifest.xml", "<manifest/>")
            (data / "apk/something.txt").write_text("not web content")
            prefix = "/village-life"
            with self.host(base_url=prefix, data=data) as (request, _, _, _):
                same = {"Sec-Fetch-Site": "same-origin"}
                config = json.loads(request(prefix + "/game.json")[2])
                self.assertEqual(config, {"integrity": "sha256-" + b64encode(sha256(app.read_bytes()).digest()).decode()})
                status, headers, body = request(prefix + "/game.apk", **same)
                self.assertEqual((status, body), (200, app.read_bytes()))
                self.assertIn("no-store", headers["Cache-Control"])
                self.assertEqual(request(prefix + "/game.apk", "POST", **same)[0], 405)
                self.assertEqual(request(prefix + "/game.apk")[0], 404)
                for path in ("/game.apk", prefix + "/apk/something.txt", prefix + "/local-install.apk"):
                    self.assertEqual(request(path, **same)[0], 404)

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
