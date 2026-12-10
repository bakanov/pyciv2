"""Trade AI decisions use the same production, city, venue, and payment rules as the player's exchange."""

from dataclasses import replace
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from civ3_ai.experimental_ai import enable_experimental_ai
from civ3_ai.policy_audit import Intervention, PolicyAuditState
from civ3_ai.production_ai import score_building
from openciv3.city_economy import CityFood
from openciv3.diplomacy import Loan
from openciv3.harbor_credit import credit_options
from openciv3.harbor_policy import HANDWRITTEN, HarborPolicy, learned_model, override_policy, policy_for
from openciv3.harbor_trade import HarborMarket
from openciv3.savegame import dumps, loads
from openciv3.turn_controller import HumanTurn, TurnController

from test_harbor_trade import city_chart


class HarborPolicyTests(unittest.TestCase):
    def test_pays_for_a_usable_lease_only_within_the_twenty_harvest_window(self):
        game = city_chart(home_market=True)
        game.players[2].human = False
        city = game.cities[0]
        city.select_unit(0)
        desk = HarborMarket(game)
        self.assertIn(0, desk.resource_wanted(city))
        with override_policy(game, {2: HarborPolicy(industry=65)}):
            desk.buy_for_ai(2)
        # All three seats here can agree to trade, so a peer can beat the vendor.
        self.assertEqual(len(game.harbor_trade.leases), 1)
        self.assertIsNotNone(game.harbor_trade.leases[0].cargo.seller)
        self.assertFalse(desk.resource_wanted(city))

        slow = city_chart()
        city = slow.cities[0].select_unit(0)
        rules = slow.scenario.rules
        slow.scenario.rules = replace(rules, units=(replace(rules.units[0], shield_cost=500), *rules.units[1:]))
        self.assertEqual(HarborMarket(slow).resource_wanted(city), {})
        city.shields_stored = 499
        self.assertIn(0, HarborMarket(slow).resource_wanted(city))
        slow.scenario.rules = replace(rules, units=(replace(rules.units[0], available_to=(1,)), *rules.units[1:]))
        self.assertEqual(HarborMarket(slow).resource_wanted(city), {})

    def test_industry_appetite_changes_the_decision_when_only_premium_imports_exist(self):
        def purchase(weight):
            game = city_chart()
            city = game.cities[0].select_unit(0)
            game.players[city.owner].human = False
            game.players[1].human = True   # seller has not offered any of its stock
            with override_policy(game, {city.owner: HarborPolicy(industry=weight, growth=45)}):
                HarborMarket(game).buy_for_ai(city.owner)
            return game.harbor_trade.leases

        self.assertEqual(purchase(45), [])
        leases = purchase(160)
        self.assertEqual(len(leases), 1)
        self.assertIsNone(leases[0].cargo.seller)

    def test_food_prefers_saving_a_harvest_and_never_buys_surplus_at_the_cap(self):
        game = city_chart(home_market=True)
        city = game.cities[0]
        game.players[city.owner].human = False
        city.food_stored = 15
        desk = HarborMarket(game)
        with override_policy(game, {2: HarborPolicy(growth=45)}):
            low = desk.food_options(city)
        with override_policy(game, {2: HarborPolicy(growth=175)}):
            high = desk.food_options(city)
            self.assertEqual(low, [])
            self.assertTrue(any(q.cargo.quantity == 3 for q in high))
            city.food_stored = 18
            self.assertEqual(desk.food_options(city), [])
            city.food_stored = 0
            desk._rations[city.id] = CityFood(produced=4, consumed=6, surplus=-2, food_box=20, turns=-1)
            with patch('openciv3.harbor_trade.can_grow', return_value=False):
                rescue = desk.food_options(city)
            self.assertTrue(any(q.cargo.quantity == 2 for q in rescue))

    def test_reserve_protects_debt_and_is_scoped_to_one_owner_and_evaluation(self):
        game = city_chart()
        desk = HarborMarket(game)
        owner = 3
        game.players[owner].gold = 60
        game.diplomacy.loans.append(Loan(owner, 1, 84, 12, 1))
        base = desk.cash(owner)
        with override_policy(game, {owner: HarborPolicy(reserve=45)}):
            self.assertIs(policy_for(game, 1), HANDWRITTEN)
            low = desk.cash(owner)
            with override_policy(game, {owner: HarborPolicy(reserve=180)}):
                self.assertLess(desk.cash(owner), base)
            self.assertEqual(desk.cash(owner), low)
        self.assertGreater(low, base)
        self.assertLessEqual(low, game.players[owner].gold - 7)
        self.assertIs(policy_for(game, owner), HANDWRITTEN)

    def test_broker_markup_can_price_a_shipment_out_of_the_sale(self):
        game = city_chart()
        buyer, farm, host = game.cities
        desk = HarborMarket(game)
        def cheapest(markup):
            with override_policy(game, {host.owner: HarborPolicy(markup=markup)}):
                return min(desk.options(buyer, 0, 100, sponsor=host.owner, broker=True), key=lambda q: q.rank())
        cheap, dear = cheapest(45), cheapest(175)
        self.assertLess(cheap.price.buyer_cost, dear.price.buyer_cost)
        cap = dear.price.buyer_cost
        with override_policy(game, {host.owner: HarborPolicy(markup=175)}):
            self.assertFalse(desk.options(buyer, 0, cap, sponsor=host.owner, broker=True))
        with override_policy(game, {host.owner: HarborPolicy(markup=45)}):
            self.assertTrue(desk.options(buyer, 0, cap, sponsor=host.owner, broker=True))

    def test_credit_limit_changes_principal_but_never_skips_repayment_capacity(self):
        game = city_chart()
        game.players[2].human = False
        game.players[2].gold = 5
        desk = HarborMarket(game)
        desk.book.pay(2, game.cities[2].id, 150)
        def exposure(weight, income):
            with (override_policy(game, {3: HarborPolicy(credit=weight)}),
                  patch.object(desk, 'income', return_value=income)):
                return [q.price.principal for q in credit_options(desk, 3)]
        self.assertLess(exposure(45, 20)[0], exposure(175, 20)[0])
        self.assertFalse(exposure(175, 1))

    def test_building_priority_responds_to_investment_and_corruption(self):
        game = city_chart()
        city = game.cities[2]
        city.buildings = []
        def preference(amount, corruption):
            with override_policy(game, {city.owner: HarborPolicy(investment=amount)}):
                return score_building(game, city, 0, corruption, expanding=False)
        self.assertLess(preference(50, 0), preference(190, 0))
        self.assertLess(preference(100, 0.6), preference(100, 0))

    def test_fitted_artifact_is_validated_and_loaded_for_actual_roster_seats_after_restore(self):
        model_id, learned = learned_model()
        self.assertTrue(model_id)
        self.assertNotEqual(learned, HANDWRITTEN)
        game = city_chart()
        human = game.human_player
        game.players[human].has_played_current_turn = False
        controller = TurnController(game, Random(5))
        controller._human_turn = HumanTurn(human, game.turn, False)
        self.assertTrue(all(policy_for(game, p.civilization) == HANDWRITTEN for p in game.players))
        enable_experimental_ai(controller)
        learned_seats = set(controller.ai.policies)
        self.assertTrue(learned_seats)
        self.assertNotIn(human, learned_seats)
        self.assertEqual(learned_seats, game.harbor_learned_owners)
        for p in game.players:
            self.assertEqual(policy_for(game, p.civilization), learned if p.civilization in learned_seats else HANDWRITTEN)
        restored = loads(dumps(controller), allow_experimental=True)
        self.assertEqual(restored.game.harbor_learned_owners, learned_seats)
        owner = min(learned_seats)
        self.assertEqual(policy_for(restored.game, owner), learned)
        restored.game.turn = 100
        restored.ai.policy_audit.state = PolicyAuditState(100, {owner: Intervention(100, 50.0, 1)})
        restored.ai.bind_harbor_policies(restored.game)
        self.assertEqual(policy_for(restored.game, owner), HANDWRITTEN)
        with TemporaryDirectory() as tmp:
            path = Path(tmp, 'bad.json')
            path.write_text(json.dumps({'version': 1, 'model_id': 'invalid', 'weights': {'reserve': 100}}))
            with self.assertRaises(ValueError):
                learned_model(path)
        with self.assertRaises(ValueError):
            HarborPolicy(markup=True)


if __name__ == '__main__':
    unittest.main()
