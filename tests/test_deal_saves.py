import json
import unittest
from openciv3.diplomacy import Relationship
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
from openciv3.savegame import VERSION, dumps, loads
import test_savegame


class DealSaveTests(unittest.TestCase):
    def fixture(self):
        game, controller = test_savegame.SaveGameTests().fixture()
        left, right = 1, 2
        game.diplomacy.relationships[left, right] = Relationship()
        game.diplomacy.relationships[right, left] = Relationship()
        return game, controller, left, right

    def relationships(self, data):
        return data['snapshot']['fields']['game']['fields']['diplomacy']['fields']['relationships']

    def test_current_save_preserves_direction_and_independent_lists(self):
        game, controller, left, right = self.fixture()
        deal = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.OUTBOUND, gold=7, start=4)
        game.diplomacy.relationships[left, right].deals.append(deal)
        game.diplomacy.relationships[right, left].deals.append(deal.counterpart())
        raw = dumps(controller)
        self.assertEqual(json.loads(raw)['version'], VERSION)
        restored = loads(raw).game
        self.assertEqual(restored, game)
        restored.diplomacy.relationships[left, right].deals.clear()
        self.assertEqual(game.diplomacy.relationships[left, right].deals, [deal])
        self.assertEqual(restored.diplomacy.relationships[right, left].deals, [deal.counterpart()])

    def test_v1_upgrades_without_changing_turn_or_rng(self):
        game, controller, left, right = self.fixture()
        old = json.loads(dumps(controller))
        old['version'] = 1
        for player in old['snapshot']['fields']['game']['fields']['players']:
            del player['fields']['anarchy_until']
        for _, relationship in self.relationships(old):
            del relationship['fields']['deals']
        restored = loads(json.dumps(old).encode())
        self.assertEqual(restored.game, game)
        self.assertEqual(restored.human_turn, controller.human_turn)
        self.assertEqual(restored.rng.getstate(), controller.rng.getstate())
        self.assertEqual(json.loads(dumps(restored))['version'], VERSION)

    def test_version_field_shapes_remain_strict(self):
        _, controller, _, _ = self.fixture()
        for version, remove in ((1, False), (2, True)):
            data = json.loads(dumps(controller))
            data['version'] = version
            if remove:
                for _, relationship in self.relationships(data):
                    del relationship['fields']['deals']
            with self.subTest(version=version), self.assertRaises(ValueError):
                loads(json.dumps(data).encode())
