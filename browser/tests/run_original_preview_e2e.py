"""Play only on a new temporary copy of a generated original-format village."""
import argparse
from contextlib import ExitStack
from hashlib import file_digest
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from original_browser.assets import OriginalAssets
from original_browser.game import BrowserVillage
from original_browser.saves import import_save, read_key
from original_fixture import woodland_fixture
from smoke_deployment import request, running
from test_original_browser import startup_assets


def web_proxy(stack, root, backend):
    repo = Path(__file__).resolve().parents[1]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    api_port = int(backend.rsplit(":", 1)[1])
    assert request(api_port, "/")[0] == 404, "The API-only server must not serve the frontend"
    assert request(api_port, "/dotnet/_framework/VillageLife.Client.wasm")[0] == 404
    expected = json.loads(request(api_port, "/api/health")[2])
    site = (repo / "docker/original/default.conf").read_text()
    site = (site.replace("listen 8080", f"listen 127.0.0.1:{port}")
            .replace("http://127.0.0.1:8781", backend)
            .replace("/srv/original", f'"{repo / "src/original_browser/wwwroot"}"'))
    config = root / "nginx.conf"
    config.write_text("pid nginx.pid; error_log stderr; events {} http { access_log off; "
                      "include /etc/nginx/mime.types; proxy_temp_path proxy_tmp;\n" + site + "\n}\n")
    proxy = stack.enter_context(running(["nginx", "-p", f"{root}/", "-c", str(config), "-g", "daemon off;"]))
    for _ in range(50):
        if proxy.poll() is not None:
            raise RuntimeError(f"The original-browser NGINX frontend exited with {proxy.returncode}")
        try:
            status, _, reply = request(port, "/api/health")
        except ConnectionRefusedError:
            time.sleep(.1)
            continue
        if status != 200 or json.loads(reply) != expected:
            raise RuntimeError("The web frontend did not reach the disposable original-village server")
        assert request(port, "/api/village")[0] == 401
        assert request(port, "/browser-key")[0] == 404
        return f"http://127.0.0.1:{port}"
    raise RuntimeError("The original-browser NGINX frontend did not become ready")


def run_browser(root, assets, working, nginx, *scenario):
    cmd = [sys.executable, "-m", "original_browser", "serve", "--assets", str(assets),
           "--state", str(working), "--port", "0"]
    if nginx:
        cmd.append("--api-only")
    with ExitStack() as stack:
        host = stack.enter_context(running(cmd, stdout=subprocess.PIPE, text=True))
        address = re.fullmatch(r"Original browser listening on (http://127\.0\.0\.1:\d+)/\n",
                               host.stdout.readline())
        if not address:
            raise RuntimeError("The temporary original play copy did not start.")
        origin = web_proxy(stack, root, address[1]) if nginx else address[1]
        harness = Path(__file__).with_name("original-browser-e2e.mjs")
        subprocess.run(["node", str(harness), origin, str(working / "browser-key"), *scenario],
                       check=True, timeout=160)


def check_startup(root, assets, nginx):
    working = root / "new"
    subprocess.run([sys.executable, "-m", "original_browser", "new", str(working)], check=True)
    run_browser(root, assets, working, nginx, "--startup", "0")

    # Model a checkpoint saved by a separate client, never a browser advance.
    village = BrowserVillage(OriginalAssets(assets), working, read_key(working))
    checkpoint = min(step for step in village.game.tutorial.sequences() if step > 0)
    village.rpc("ClientUserHashService/SetActiveSequence", {"activeSequence": checkpoint}, str(uuid4()))
    before = village.repo.read_village(village.village_id).payload["originalSave"]
    if before["userHash"]["activeSequence"] != checkpoint or before.get("normal") is not None:
        raise RuntimeError("The in-progress fixture must not already have a village")
    run_browser(root, assets, working, nginx, "--startup", str(checkpoint))
    after = village.repo.read_village(village.village_id).payload["originalSave"]
    if after != before:
        raise RuntimeError("Opening the saved tutorial in the browser modified its progress")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="Prepared local assets; optional for --startup")
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument("--travel", action="store_true", help="Exercise visiting and returning using an eligible test backup")
    scenario.add_argument("--startup", action="store_true", help="Check a new profile and a saved tutorial after restart")
    parser.add_argument("--nginx", action="store_true", help="Use the web image's NGINX config and an API-only server")
    args = parser.parse_args()
    if not args.startup and not args.assets:
        parser.error("--assets is required for gameplay scenarios")
    assets = args.assets.resolve(strict=True) if args.assets else None
    with TemporaryDirectory(prefix="village-original-e2e-") as directory:
        root = Path(directory)
        if args.startup:
            check_startup(root, assets or startup_assets(root), args.nginx)
            return
        seed = woodland_fixture(OriginalAssets(assets), root / "seed")
        if args.travel:
            rules = seed.game.areas
            level = int(seed.defs.item("material_type", rules.MATERIAL_MARKERS[3])["unlockLevel"])

            def level_for_travel(payload):
                payload["originalSave"]["normal"]["user"].update(userLevel=level, userLevelID=level)
                return {}

            seed.repo.mutate(seed.village_id, operation_key="fixture:eligible-for-travel", request={}, change=level_for_travel)
        backup = root / "source.sqlite3"
        seed.repo.backup_to(backup)
        with backup.open("rb") as source:
            before = file_digest(source, "sha256").digest()
        working = root / "working"
        import_save(backup, working, None)
        run_browser(root, assets, working, args.nginx, *(["--travel"] if args.travel else []))
        with backup.open("rb") as source:
            if file_digest(source, "sha256").digest() != before:
                raise RuntimeError("The source backup changed during browser play.")


if __name__ == "__main__":
    main()
