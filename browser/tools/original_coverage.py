"""Witness browser/adapter RPCs and compare their names to the upstream native audit."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from contextvars import ContextVar
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import unittest
from unittest.mock import patch

from villagelife.protocol.original_client.community import CommunityRules
from villagelife.protocol.original_client.services import OriginalClientGame

from original_browser.__main__ import Server
from original_browser.assets import OriginalAssets
from original_browser.game import BrowserVillage
from original_browser.saves import import_save, read_key
from original_fixture import woodland_fixture


ROOT = Path(__file__).resolve().parents[1]
KINDS = {"client_rpc", "client_transport", "platform_service"}


def inventory(path):
    data = path.read_bytes()
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if not {"route", "operation_kind", "function_entry"}.issubset(reader.fieldnames or []):
        raise ValueError("Invalid native audit header.")
    records = list(reader)
    if not records or any(r["operation_kind"] not in KINDS or not r["route"].strip() for r in records):
        raise ValueError("Empty or invalid native operation audit.")
    kinds = {kind: {r["route"] for r in records if r["operation_kind"] == kind} for kind in KINDS}
    if any(not names for names in kinds.values()):
        raise ValueError("The audit does not contain all expected surface kinds.")
    return sha256(data).hexdigest(), len(records), kinds


class Witness:
    def __init__(self):
        self.phase = "adapter"
        self.active = ContextVar("original_browser_action", default=None)
        self.calls = defaultdict(Counter)
        self.lock = Lock()

    def instrument(self, stack):
        act = BrowserVillage.act
        process, community = OriginalClientGame.process, CommunityRules.process

        def action(browser, command):
            token = self.active.set(command.get("action") if isinstance(command, dict) else None)
            try:
                return act(browser, command)
            finally:
                self.active.reset(token)

        def record(kind, commands, replies, field):
            if not isinstance(self.active.get(), str):
                return
            with self.lock:
                for command, reply in zip(commands, replies, strict=True):
                    self.calls[self.phase, kind, command[field]][int(reply["code"])] += 1

        def rpc(engine, document):
            result = process(engine, document)
            record("client_rpc", document["data"]["calls"], result["data"]["calls"], "service")
            return result

        def platform(engine, document):
            result = community(engine, document)
            record("platform_service", document["Calls"], result["data"], "Service")
            return result

        stack.enter_context(patch.object(BrowserVillage, "act", action))
        stack.enter_context(patch.object(OriginalClientGame, "process", rpc))
        stack.enter_context(patch.object(CommunityRules, "process", platform))

    def summary(self, kinds, details):
        report = {}
        for surface in ("adapter", "browser"):
            observed = {(kind, route): codes for (phase, kind, route), codes in self.calls.items() if phase == surface}
            groups = {}
            for kind, names in sorted(kinds.items()):
                successful = sorted(name for name in names if observed.get((kind, name), {}).get(200))
                refused = sorted(name for name in names if (kind, name) in observed and name not in successful)
                groups[kind] = {"auditedDistinct": len(names), "observedWith200": successful,
                                "onlyObservedRefused": refused,
                                "unobserved": len(names) - len(successful) - len(refused)}
                if details:
                    groups[kind]["unobservedNames"] = sorted(names - set(successful) - set(refused))
            report[surface] = {"surfaces": groups, "observedOutsideInventory":
                               sorted(name for kind, name in observed if name not in kinds[kind])}
        return report


def browser_flow(assets):
    with TemporaryDirectory(prefix="village-operation-witness-") as name:
        root = Path(name)
        original = woodland_fixture(assets, root / "seed")
        backup = root / "source.sqlite3"
        original.repo.backup_to(backup)
        state = root / "play"
        import_save(backup, state, None)
        key = read_key(state)
        game = BrowserVillage(assets, state, key)
        with Server(("127.0.0.1", 0), game, key, static=True) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                subprocess.run(["node", str(ROOT / "tests/original-browser-e2e.mjs"),
                                f"http://127.0.0.1:{server.server_port}", str(state / "browser-key")],
                               check=True, timeout=160, stdout=sys.stderr)
            finally:
                server.shutdown()
                worker.join(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--details", action="store_true", help="Include names of unobserved audit entries")
    parser.add_argument("--adapter-only", action="store_true", help="Skip the Chrome surface entirely")
    args = parser.parse_args()
    digest, rows, kinds = inventory(args.inventory)
    witness = Witness()
    directory = args.assets.resolve(strict=True)
    assets = OriginalAssets(directory)
    with ExitStack() as stack:
        witness.instrument(stack)
        stack.enter_context(patch.dict(os.environ, {"VL_TEST_ORIGINAL_ASSETS": str(directory)}))
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_original_*.py")
        result = unittest.TextTestRunner(verbosity=0).run(suite)
        if not result.wasSuccessful() or result.skipped:
            raise SystemExit("Cannot report coverage from a failing or skipped integration suite.")
        if not args.adapter_only:
            witness.phase = "browser"
            browser_flow(assets)
    observed = witness.summary(kinds, args.details)
    if args.adapter_only:
        observed["browser"] = None
    print(json.dumps({"auditSha256": digest, "auditRows": rows, "distinctOperations": len(set.union(*kinds.values())),
                      "observed": observed, "wholeGameAccuracy": None,
                      "scope": "Only original service calls reached by tested browser actions. Setup, direct fixture RPCs, "
                               "and names in code are not counted. HTTP transport, visuals and native parity require separate evidence."},
                     indent=2))


if __name__ == "__main__":
    main()
