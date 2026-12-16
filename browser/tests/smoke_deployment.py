"""Exercise the web configuration and upstream server without a Docker daemon."""

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


SITE = Path(__file__).resolve().parents[1] / "docker/web/default.conf"
WASM = bytes.fromhex("0061736d010000000105016000017f03020100070a0106616e7377657200000a06010400412a0b")
PAGE = """<!doctype html>
<canvas width="1" height="1"></canvas>
<script type="module">
const { instance } = await WebAssembly.instantiateStreaming(fetch("/smoke.wasm"));
const health = await (await fetch("/health")).json();
const gl = document.querySelector("canvas").getContext("webgl2");
gl.clearColor(1, 0, 0, 1);
gl.clear(gl.COLOR_BUFFER_BIT);
const pixel = new Uint8Array(4);
gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
if (instance.exports.answer() === 42 && pixel.join() === "255,0,0,255" &&
    crossOriginIsolated && health.service === "villagelife-revival-server") {
    document.body.dataset.smoke = "passed";
}
</script>
"""


@contextmanager
def running(command, **kwargs):
    with subprocess.Popen(command, **kwargs) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def request(port, path, *, method="GET", headers=None, body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()
    finally:
        connection.close()


def wait_for_health(process, port):
    for _ in range(50):
        if process.poll() is not None:
            raise RuntimeError(f"Service on port {port} exited with {process.returncode}")
        try:
            status, _, body = request(port, "/health")
        except OSError:
            time.sleep(0.1)
            continue
        if status == 200 and json.loads(body)["service"] == "villagelife-revival-server":
            return
        time.sleep(0.1)
    raise RuntimeError(f"Service on port {port} did not return upstream health")


def smoke(upstream, chrome):
    with TemporaryDirectory(prefix="village-docker-smoke-") as directory:
        root = Path(directory)
        web = root / "client"
        web.mkdir()
        (web / "index.html").write_text(PAGE)
        (web / "smoke.wasm").write_bytes(WASM)
        with socket.socket() as backend_socket, socket.socket() as web_socket:
            backend_socket.bind(("127.0.0.1", 0))
            web_socket.bind(("127.0.0.1", 0))
            backend_port, web_port = (sock.getsockname()[1] for sock in (backend_socket, web_socket))

        env = {
            **os.environ,
            "PYTHONPATH": str(upstream / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "VILLAGELIFE_DB": str(root / "saves/worlds.sqlite3"),
        }
        cli = [sys.executable, "-m", "villagelife"]
        account = subprocess.check_output([*cli, "create-account"], env=env, text=True).split(": ", 1)[1].strip()
        token = subprocess.check_output([*cli, "issue-token", account], env=env, text=True).split(": ", 1)[1].strip()
        serve = [*cli, "serve", "--port", str(backend_port)]
        site = (SITE.read_text().replace("listen 8080", f"listen 127.0.0.1:{web_port}")
                .replace(":8765", f":{backend_port}").replace("/srv/client", str(web)))
        config = root / "nginx.conf"
        config.write_text(
            "error_log stderr; pid nginx.pid; events {} http { include /etc/nginx/mime.types;\n"
            + site + "\n}\n"
        )
        nginx = ["nginx", "-c", str(config), "-p", f"{root}/", "-g", "daemon off;"]
        endpoint = "/v1/villages"
        origin = f"http://127.0.0.1:{web_port}"
        auth = {"Authorization": f"Bearer {token}"}
        with running(serve, env=env) as backend, running(nginx) as proxy:
            wait_for_health(backend, backend_port)
            wait_for_health(proxy, web_port)
            assert request(web_port, "/smoke.wasm") == (200, "application/wasm", WASM)
            assert request(web_port, "/missing.wasm")[0] == 404
            assert request(web_port, "/web/ClientService/Process", method="POST", body=b"fixture")[0] in (404, 405)
            assert request(web_port, endpoint)[0] == 401
            assert request(web_port, endpoint, headers={**auth, "Host": "example.test"})[0] == 403
            assert request(web_port, endpoint, headers={**auth, "Origin": "http://127.0.0.1:1"})[0] == 403
            assert request(web_port, endpoint, headers={**auth, "Sec-Fetch-Site": "same-site"})[0] == 403
            headers = {**auth, "Origin": origin, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
            assert request(backend_port, endpoint, headers=headers)[0] == 403
            status, _, data = request(web_port, endpoint, method="POST", headers=headers, body=b"{}")
            created = json.loads(data)
            assert status == 201 and created["developmentOnly"] is True and created["villageId"], data
            rendered = subprocess.check_output([
                chrome, "--headless", "--disable-background-networking", "--no-first-run",
                "--no-default-browser-check", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                f"--user-data-dir={root / 'chrome'}", "--dump-dom", "--virtual-time-budget=8000", origin,
            ], text=True, stderr=subprocess.PIPE, timeout=30)
            assert 'data-smoke="passed"' in rendered, "Browser did not execute WASM and render the WebGL fixture"

        with running(serve, env=env) as backend:
            wait_for_health(backend, backend_port)
            status, _, body = request(backend_port, endpoint, headers=auth)
            assert status == 200 and json.loads(body)["villages"][0]["id"] == created["villageId"], body


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="Path to the v0.4.1 upstream checkout")
    parser.add_argument("--chrome", default="google-chrome")
    args = parser.parse_args()
    smoke(args.upstream.resolve(strict=True), args.chrome)
    print("PASS: upstream health, persistent save, same-origin API, and browser WASM/WebGL fixture")
