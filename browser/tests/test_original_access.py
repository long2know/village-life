import secrets
import unittest
from unittest.mock import patch

from original_browser.access import BrowserAccess, LIFETIME


class AccessTests(unittest.TestCase):
    def test_tab_ticket_is_bound_to_origin_owner_and_expiration(self):
        key = secrets.token_hex(32)
        owner = ("Bearer " + key).encode()
        access = BrowserAccess(key)
        host = "127.0.0.1:8781"
        with patch("time.time", return_value=1800000000):
            issued = access.issue(host)
            header = ("Bearer " + issued["ticket"]).encode()
            self.assertTrue(access.is_owner(owner))
            self.assertFalse(access.is_owner(header))
            self.assertTrue(access.allows(header, host))
            self.assertFalse(access.allows(header, "127.0.0.1:8780"))
            self.assertFalse(BrowserAccess(secrets.token_hex(32)).allows(header, host))
            self.assertFalse(access.allows(header[:-1] + (b"0" if header[-1:] != b"0" else b"1"), host))
        with patch("time.time", return_value=1800000000 + LIFETIME):
            self.assertFalse(access.allows(header, host))
            self.assertTrue(access.allows(owner, host))
