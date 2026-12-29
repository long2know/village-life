"""Gem sale records must stay inside the client's signed 32-bit range.

Script_1925 filters sale records with signed comparisons, so an EndEpoch above
2**31-1 turns negative on the client and silently hides every record.  That
leaves the gem purchase index at -1, which is what produced the crash and the
missing gem-screen sprites.

Every gem pack is free on the local server, so the server always serves the
authored non-payer/HUD set.  It is the only GemPurchaseSet that carries the
HUDSaleTag/HeaderSubtitleBanner layout keys, and local purchases never create
Google Play payments, so the payer split is meaningless here.
"""
import unittest

from villagelife.protocol.original_client.services import (
    GEM_SALE_END_EPOCH, OriginalClientGame,
)


class _Definitions:
    def __init__(self, items=None, sets=None):
        self.items = items or [
            {'GemPurchaseSet': '1', 'PanelOrder': '1'},
            {'GemPurchaseSet': '1', 'PanelOrder': '2'},
        ]
        self.sets = sets or [
            {'id': '1', 'PayerType': '2', 'IsSale': '1'},
            {'id': '2', 'PayerType': '1', 'IsSale': '0'},
            {'id': '3', 'PayerType': '1', 'IsSale': '1'},
        ]

    def rows(self, table):
        if table == 'GemPurchaseSet':
            return [dict(row) for row in self.sets]
        raise AssertionError(table)

    def matching(self, table, field, value):
        if table == 'GemPurchaseSet':
            return [dict(row) for row in self.sets
                    if str(row.get(field)) == str(value)]
        if table == 'GemPurchaseSetItem':
            return [dict(item, GemPurchaseSet=value) for item in self.items]
        raise AssertionError((table, field, value))


def _read(payments, items=None, sets=None):
    game = object.__new__(OriginalClientGame)
    game.defs = _Definitions(items, sets)
    result = game._normal_read(
        {'normal': {'payments': payments}}, 'ClientData/GetGemSaleData', {}, None)
    return result['result']['GemSaleBehaviours']


class GemSaleWindowTests(unittest.TestCase):
    def test_every_player_gets_the_hud_set(self):
        for payments in ([], [{'id': 'payment'}]):
            records = _read(payments)
            self.assertTrue(records)
            self.assertTrue(all(r['GemPurchaseSetId'] == '1' for r in records))

    def test_non_payer_set_wins_even_when_other_sets_exist(self):
        sets = [
            {'id': '2', 'PayerType': '1', 'IsSale': '0'},
            {'id': '1', 'PayerType': '2', 'IsSale': '1'},
        ]
        records = _read([{'id': 'payment'}], sets=sets, items=[
            {'GemPurchaseSet': '1', 'PanelOrder': '4'},
        ])
        self.assertEqual([r['GemPurchaseSetId'] for r in records], ['1'])

    def test_missing_hud_set_falls_back_to_the_first_available_set(self):
        sets = [
            {'id': '3', 'PayerType': '1', 'IsSale': '1'},
        ]
        records = _read([], sets=sets, items=[
            {'GemPurchaseSet': '3', 'PanelOrder': '1'},
        ])
        self.assertEqual([r['GemPurchaseSetId'] for r in records], ['3'])

    def test_end_epoch_is_positive_when_read_as_signed_int32(self):
        for record in _read([]):
            end = int(record['EndEpoch'])
            self.assertGreater(end, 0)
            self.assertLess(end, 2**31)

    def test_oversized_end_epoch_is_clamped(self):
        records = _read([], items=[{
            'GemPurchaseSet': '1', 'PanelOrder': '3',
            'StartEpoch': '-5', 'EndEpoch': '4102444800',
        }])
        self.assertEqual(records[0]['Priority'], '3')
        self.assertEqual(records[0]['StartEpoch'], '0')
        self.assertEqual(records[0]['EndEpoch'], str(GEM_SALE_END_EPOCH))
        self.assertLess(int(records[0]['EndEpoch']), 2**31)


if __name__ == '__main__':
    unittest.main()
