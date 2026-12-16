"""Short-lived, origin-bound tickets; the long-lived play-copy key stays out of browser storage."""
from hashlib import sha256
import hmac
import re
import secrets
import time


_TICKET = re.compile(rb"vl1\.([0-9]{1,12})\.([0-9a-f]{32})\.([0-9a-f]{64})")
LIFETIME = 3600


class BrowserAccess:
    def __init__(self, owner_key):
        self.owner = ("Bearer " + owner_key).encode("ascii")
        self.signing_key = hmac.digest(bytes.fromhex(owner_key), b"village-life/original/browser-ticket/v1", sha256)

    def _signature(self, host, body):
        return hmac.digest(self.signing_key, host.lower().encode("ascii") + b"\0" + body, sha256).hex().encode("ascii")

    def is_owner(self, header):
        return hmac.compare_digest(self.owner, header)

    def issue(self, host):
        expires = int(time.time()) + LIFETIME
        prefix = f"vl1.{expires}.{secrets.token_hex(16)}".encode("ascii")
        return {"ticket": (prefix + b"." + self._signature(host, prefix)).decode("ascii"), "expires": expires}

    def allows(self, header, host):
        if self.is_owner(header):
            return True
        if not header.startswith(b"Bearer "):
            return False
        token = header[7:]
        match = _TICKET.fullmatch(token)
        if not match:
            return False
        now = int(time.time())
        if not now < int(match[1]) <= now + LIFETIME:
            return False
        return hmac.compare_digest(self._signature(host, token.rsplit(b".", 1)[0]), match[3])
