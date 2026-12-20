"""Unwrap the original client's 1..999 rolling transport slots.

Local iOS only; session must begin with login. A replay window of 499 slots
supports reordering/retries across one wrap. A retry delayed by >=500 newly
issued calls cannot be distinguished from a new request by this wire format.
Never reuse the same operation key for different payloads within the window.
"""
from threading import Lock
import hashlib
import json

class SlotConflict(ValueError):
    pass

class RpcSlots:
    def __init__(self):
        self.lock = Lock()
        self.token = None
        self.high = None
        self.seen = {}

    def start(self, token):
        with self.lock:
            self.token = token
            self.high = None
            self.seen.clear()

    def claim(self, token, calls):
        with self.lock:
            if token != self.token or self.token is None:
                raise PermissionError("Fresh local login required")
            high = self.high
            staged = {}
            keys = []
            for call in calls:
                raw = call.get("id")
                if type(raw) not in (str, int):
                    raise SlotConflict("Invalid rolling RPC slot")
                label = str(raw)
                if not label.isascii() or not label.isdecimal() or len(label) > 3:
                    raise SlotConflict("Invalid rolling RPC slot")
                slot = int(label)
                if not 1 <= slot <= 999:
                    raise SlotConflict("RPC slot outside 1..999")
                seq = slot if high is None else high + ((slot - ((high - 1) % 999 + 1) + 499) % 999 - 499)
                # Fingerprint includes the original wire arguments, not changing
                # projections/IDs. Do not retain user data in this cache.
                digest = hashlib.sha256(json.dumps(
                    [call.get("service"), call.get("data", {})], sort_keys=True,
                    separators=(",", ":"), ensure_ascii=False, allow_nan=False
                ).encode("utf-8")).digest()
                prev = staged.get(seq, self.seen.get(seq))
                if prev is not None and prev != digest:
                    raise SlotConflict("RPC slot reused with different payload inside replay window")
                staged[seq] = digest
                keys.append(seq)
                high = seq if high is None else max(high, seq)
            # All-or-nothing reservation, before any gameplay mutation.
            if high is not None:
                self.seen.update(staged)
                cutoff = high - 499
                self.seen = {k:v for k,v in self.seen.items() if k >= cutoff}
            self.high = high
            return keys
