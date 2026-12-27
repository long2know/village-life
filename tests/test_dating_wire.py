"""Wire contract tests for the community-date candidate payload.

The native client's date list resolves each portrait from the authored
genetics/equipment pair, so `candidate()` must keep those fields in the
villager data that is embedded in the `data` JSON.
"""
from pathlib import Path
import unittest

from villagelife.protocol.original_client.relationships import candidate, OriginalDatingRules

ROOT = Path(__file__).resolve().parents[1]


def person(**overrides):
    base = {
        'id': 'Villager_8000000000000001_1',
        'ownerUserId': '8000000000000001',
        'ownerKind': 'npc',
        'name': 'Harry',
        'equipment': '12,4,3,68,67,1,2,34',
        'startAge': 21,
        'bornAt': 1_800_000_000,
        'gender': 0,
        'skills': [],
        'templateId': 1,
        'rarity': 1,
        'genetics': '4,10,3,24,23',
    }
    base.update(overrides)
    return base


class DatingCandidateWireTests(unittest.TestCase):
    def test_candidate_keeps_the_authored_genetics(self):
        data = candidate(person())
        self.assertEqual(data['villager']['genetics'], '4,10,3,24,23')
        self.assertEqual(data['villager']['equipment'], '12,4,3,68,67,1,2,34')

    def test_candidate_without_genetics_omits_it(self):
        data = candidate(person(genetics=None))
        self.assertNotIn('genetics', data['villager'])


class AuthoredDatingSettingTests(unittest.TestCase):
    """The authored global table is authoritative for the date list size."""

    class _World:
        def global_value(self, key):
            values = {'communityDatesAvailable': '4', 'communityDatesExpiry': '259200'}
            return values[key]

    def test_setting_uses_authored_global(self):
        rules = OriginalDatingRules(self._World(), None)
        self.assertEqual(rules.setting('communityDatesAvailable'), 4)
        self.assertEqual(rules.setting('communityDatesExpiry'), 259200)


if __name__ == '__main__':
    unittest.main()
