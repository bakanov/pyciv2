"""Settlement limits and the village lifecycle through ordinary game rules."""

from dataclasses import replace
import json
from random import Random
from unittest import TestCase
from unittest.mock import patch

from civ3_ai.civilization_ai import CivilizationAI
from civ3_ai.production_ai import choose_production, worker_production_types
from civ3_console.harbor_exchange import exchange
from civ3_console.native_api import city_interface_data, city_plot_data, confirm_unit_order, execute, unit_order_quote
from civ3_console.session import ConsoleSession
from openciv3.cities import CITY_FOUNDING_LIMIT, VILLAGE_POPULATION_LIMIT, CitizenMood
from openciv3.citizen_moods import first_unhappy_city, recalculate_moods_state
from openciv3.citizen_orders import known_specialists
from openciv3.city_culture import refresh_ownership
from openciv3.city_economy import CityFood, city_commerce, city_food, city_production, worked_tile_yields
from openciv3.city_founding import can_found_city, found_city
from openciv3.city_governor import first_ungovernable_city, plan_city_happiness
from openciv3.city_growth import advance_city_growth_result, can_grow, can_join_city
from openciv3.city_lifecycle import capture_city_state, destroy_city, transfer_city_state
from openciv3.city_production import create_city_unit
from openciv3.extended_deals import plan_city_cession
from openciv3.harbor_trade import HarborMarket, clear_harbor_markets
from openciv3.human_cities import CityRequest, ProductionOption
from openciv3.hydrology import Hydrology
from openciv3.inflows import Inflow
from openciv3.player_economy import player_commerce
from openciv3.production_eligibility import can_build, can_train
from openciv3.savegame import dumps, load, loads
from openciv3.turn_controller import HumanTurn, TurnController
from openciv3.turn_phases import advance_economic_round_state
from openciv3.unit_missions import SettlerMission
from openciv3.unit_rules import UnitOrder
from openciv3.visibility import update_visibility
from openciv3.world_grid import within_rank

from harbor_shop_play import BOARD
from test_harbor_trade import city_chart


def add_settler(game, home, *, away_from=None):
    prototype = next(i for i, unit in enumerate(game.scenario.rules.units)
                     if unit.orders & UnitOrder.BUILD_CITY and home.owner in unit.available_to)
    settler = create_city_unit(game, home, prototype)
    for tile in game.world.tiles:
        if (tile.x, tile.y) in game.ownership:
            continue
        if away_from is not None and ((tile.x, tile.y) == away_from or any(
                (n.x, n.y) == away_from for n in game.world.neighbors(tile))):
            continue
        settler.x, settler.y = tile.x, tile.y
        if can_found_city(game, settler):
            return settler
    raise AssertionError('The test map has no free settlement site')


class VillageTests(TestCase):
    def setUp(self):
        self.controller = load(BOARD)
        self.game = self.controller.game
        self.home = self.game.cities[0]
        self.owner = self.home.owner

    def settle(self, name):
        return found_city(self.game, add_settler(self.game, self.home), name, rng=Random(72))

    def fill_city_quota(self):
        while self.game.city_foundings[self.owner] < CITY_FOUNDING_LIMIT:
            city = self.settle(f'Colony {self.game.city_foundings[self.owner]}')
            self.assertFalse(city.is_village)

    def test_sixth_foundation_claims_a_second_ring_immediately(self):
        self.settle('Third')
        self.settle('Fourth')
        for name, point, rank, tile_count in (
            ('Fifth City', (21, 3), 1, 9),
            ('First Village', (31, 3), 2, 21),
        ):
            with self.subTest(settlement=name):
                settler = add_settler(self.game, self.home)
                settler.x, settler.y = point
                city = found_city(self.game, settler, name, rng=Random(72))
                center = self.game.world.tile_at(*point)
                assert center is not None
                expected = {(tile.x, tile.y) for tile in within_rank(self.game.world, center, rank)}
                owned = {plot for plot, city_id in self.game.ownership.items() if city_id == city.id}
                self.assertEqual(len(owned), tile_count)
                self.assertEqual(owned, expected)
                self.assertEqual(city.culture[self.owner], 0)
                self.assertLessEqual(owned, self.game.visibility[self.owner].visible)

    def test_player_quote_and_production_options_change_at_the_sixth_foundation(self):
        self.assertEqual(self.game.city_foundings[self.owner], 2)
        self.settle('Third')
        self.settle('Fourth')
        sixth = add_settler(self.game, self.home)
        fifth = add_settler(self.game, self.home, away_from=(sixth.x, sixth.y))
        game = self.game
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility)
        session, _ = execute(ConsoleSession(self.controller), f'select {sixth.id}')
        city_token, fifth_terms = unit_order_quote(session, 'found', -1)
        self.assertFalse(fifth_terms['is_village'])
        city = found_city(game, fifth, 'Fifth', rng=Random(5))
        self.assertFalse(city.is_village)
        with self.assertRaisesRegex(ValueError, 'changed'):
            confirm_unit_order(session, 'found', -1, city_token, 'Stale')
        token, terms = unit_order_quote(session, 'found', -1)
        self.assertEqual((terms['is_village'], terms['population_limit']), (True, 3))
        message, _ = confirm_unit_order(session, 'found', -1, token, 'Village Six')
        self.assertIn('Founded village Village Six', message)
        village = next(c for c in game.cities if c.name == 'Village Six')
        request = CityRequest(village.id, game.turn)
        self.assertEqual(session.cities.options(request), (ProductionOption('wealth', -1, 'Wealth'),))
        with self.assertRaises(ValueError):
            session.cities.choose(request, ProductionOption('unit', 0, game.scenario.rules.units[0].name))
        self.assertFalse(can_train(game, village, 0))
        self.assertFalse(can_build(game, village, 0))
        self.assertEqual(choose_production(game, village, 0, rng=Random(6),
                                           worker_types=worker_production_types(game)).kind, 'wealth')
        self.assertGreater(city_commerce(game, village, 0).wealth, 0)
        ui = json.loads(city_interface_data(session, village.id))
        self.assertTrue(ui['is_village'])
        self.assertEqual(ui['production']['name'], 'Wealth')
        self.assertEqual(ui['production_choices'][0]['details'], 'Wealth · 1 gold per turn')
        self.assertEqual(game.city_foundings[self.owner], CITY_FOUNDING_LIMIT)
        game.validate()

    def test_conquest_can_take_a_civilization_above_five_cities(self):
        self.fill_city_quota()
        normal = next(c for c in self.game.cities if c.owner != self.owner)
        foreign = normal.owner
        self.game, _ = capture_city_state(self.game, normal, self.owner)
        acquired = next(c for c in self.game.cities if c.id == normal.id)
        self.assertFalse(acquired.is_village)
        self.assertEqual(sum(c.owner == self.owner and not c.is_village for c in self.game.cities), 6)
        self.assertEqual(self.game.city_foundings[foreign], 1)
        self.assertEqual(self.game.city_foundings[self.owner], 5)
        self.assertTrue(self.settle('Next Village').is_village)

    def test_ai_founds_and_runs_a_village_after_using_its_city_slots(self):
        self.fill_city_quota()
        game = self.game
        rival = next(c.owner for c in game.cities if c.owner != self.owner)
        game.human_player = rival
        game.players[self.owner].human = False
        game.players[rival].human = True
        game.players[self.owner].has_played_current_turn = False
        settler = add_settler(game, self.home)
        settler.settler_mission = SettlerMission('build_city', (settler.x, settler.y))

        rng = Random(1)
        engine = CivilizationAI()
        self.assertIsInstance(engine.play_turn(game, self.owner, rng=rng), tuple)
        game = engine.last_game
        assert game is not None
        village = next(c for c in game.cities if c.owner == self.owner and c.is_village)
        self.assertNotIn(settler.id, [unit.id for unit in game.units])
        self.assertEqual((village.border_level, village.producing_inflow), (2, Inflow.WEALTH))
        self.assertEqual(game.city_foundings[self.owner], CITY_FOUNDING_LIMIT)
        for player in game.players:
            player.has_played_current_turn = True
        game, _ = advance_economic_round_state(game, rng=rng)
        village = next(c for c in game.cities if c.id == village.id)
        self.assertEqual(city_production(game, village, 0).gross, 0)
        commerce = city_commerce(game, village, 0)
        self.assertEqual((commerce.beakers, commerce.wealth), (0, 1))
        game.validate()

    def test_villages_cannot_be_ceded_and_keep_their_type_when_captured(self):
        self.fill_city_quota()
        village = self.settle('Hillside')
        other = next(c.owner for c in self.game.cities if c.owner != self.owner)
        self.assertIsNone(plan_city_cession(self.game, village, other))
        with self.assertRaisesRegex(ValueError, 'allegiance'):
            transfer_city_state(self.game, village, other)
        self.assertEqual(village.owner, self.owner)

        self.game, _ = capture_city_state(self.game, village, other)
        seized = next(c for c in self.game.cities if c.id == village.id)
        self.assertTrue(seized.is_village)
        self.assertEqual((seized.owner, seized.producing_inflow), (other, Inflow.WEALTH))
        self.assertEqual(self.game.city_foundings[other], 1)

    def test_population_cap_applies_to_harvests_and_joining_units(self):
        self.fill_city_quota()
        village = self.settle('Flourishing')
        for expected in (2, 3, 3):
            village.food_stored = city_food(self.game, village).food_box + 10
            village, _ = advance_city_growth_result(self.game, village)
            self.assertEqual(village.size, expected)
        self.assertFalse(can_grow(self.game, village))
        rules = self.game.scenario.rules
        worker_index = next(i for i, unit in enumerate(rules.units) if unit.name == 'Worker')
        workers = tuple(replace(p, orders=p.orders | UnitOrder.JOIN_CITY, population_cost=1)
                        if i == worker_index else p for i, p in enumerate(rules.units))
        self.game.scenario.rules = replace(rules, units=workers)
        worker = create_city_unit(self.game, village, worker_index)
        self.assertFalse(can_join_city(self.game, worker, village))
        with self.assertRaisesRegex(ValueError, 'only produce Wealth'):
            village.select_building(0)
        self.assertEqual(village.size, VILLAGE_POPULATION_LIMIT)

    def test_village_tiles_keep_food_and_turn_all_commerce_into_gold_at_full_science(self):
        self.fill_city_quota()
        village = self.settle('Market Garden')
        player = self.game.players[self.owner]
        player.science_rate, player.luxury_rate = 10, 0
        self.game.legacy_village_yields = True
        old_yields = worked_tile_yields(self.game, village)
        old_budget = player_commerce(self.game, player).beakers
        self.assertTrue(any(value.shields > 0 for _, value in old_yields))
        gross_commerce = sum(value.commerce for _, value in old_yields)
        self.assertGreater(gross_commerce, 0)
        self.game.legacy_village_yields = False

        table = worked_tile_yields(self.game, village)
        self.assertEqual([(t, y.food, y.commerce) for t, y in table],
                         [(t, y.food, y.commerce) for t, y in old_yields])
        self.assertTrue(all(value.shields == 0 for _, value in table))
        production = city_production(self.game, village, 0)
        self.assertEqual((production.gross, production.useful, production.lost), (0, 0, 0))
        commerce = city_commerce(self.game, village, 0)
        self.assertEqual((commerce.taxes, commerce.beakers, commerce.wealth), (gross_commerce, 0, 1))
        self.assertLess(player_commerce(self.game, player).beakers, old_budget)
        session = ConsoleSession(self.controller)
        _, _, _, _, plots = json.loads(city_plot_data(session, village.id))
        self.assertTrue(all(values[1] == values[4] == 0 for *_, values in plots if values))

    def test_existing_village_scientists_and_engineers_contribute_no_research_or_shields(self):
        self.fill_city_quota()
        village = self.settle('Old Assignment')
        rules = self.game.scenario.rules
        specialist = next(kind for kind in rules.citizens if not kind.default_citizen)
        self.game.scenario.rules = replace(rules, citizens=(*rules.citizens,
            replace(specialist, prerequisite=-1, taxes=0, luxuries=0, research=8, construction=24)))
        index = len(rules.citizens)
        resident = village.residents[0]
        resident.citizen_type, resident.tile_worked = index, None
        session = ConsoleSession(loads(dumps(self.controller)))
        game = session.game
        restored = next(city for city in game.cities if city.id == village.id)
        self.assertNotIn(index, known_specialists(game, restored))
        self.assertEqual(city_commerce(game, restored, 0).beakers, 0)
        data = json.loads(city_interface_data(session, village.id))
        self.assertEqual(data['production']['stored'], 0)
        self.assertEqual(data['residents'][0]['effects'][2::2], [0, 0])

    def test_unhappy_villagers_keep_working_without_riot_warnings(self):
        self.fill_city_quota()
        village = self.settle('Unrest')
        with patch('openciv3.citizen_moods.laborer_moods', return_value=[CitizenMood.UNHAPPY]):
            city, unhappy = recalculate_moods_state(self.game, village, 0, enter_disorder=True)
            self.assertTrue(unhappy)
            self.assertEqual(city.residents[0].mood, CitizenMood.UNHAPPY)
            self.assertFalse(city.disorder)
        hydro = Hydrology.from_world(self.game.world)
        with patch('openciv3.city_governor._unhappy_margin', return_value=2) as margin:
            planned, riot = plan_city_happiness(self.game, village, 0, 0, hydro)
            self.assertIs(planned, village)
            self.assertFalse(riot)
            margin.assert_not_called()
        with patch('openciv3.citizen_moods.laborer_moods',
                   side_effect=lambda state, city, *args: [CitizenMood.UNHAPPY if city.is_village else CitizenMood.CONTENT]
                   * city.size):
            self.assertIsNone(first_unhappy_city(self.game, self.owner))
        with patch('openciv3.city_governor.laborer_moods',
                   side_effect=lambda state, city, *args: [CitizenMood.UNHAPPY if city.is_village else CitizenMood.CONTENT]
                   * city.size):
            self.assertIsNone(first_ungovernable_city(self.game, self.owner))

    def test_founding_limit_and_village_state_survive_destruction_and_save(self):
        self.fill_city_quota()
        village = self.settle('Persistent Village')
        lost = next(c for c in self.game.cities if c.owner == self.owner and not c.capital and not c.is_village)
        destroy_city(self.game, lost)
        restored = loads(dumps(self.controller))
        restored_village = next(c for c in restored.game.cities if c.id == village.id)
        self.assertTrue(restored_village.is_village)
        self.assertEqual(restored_village.border_level, 2)
        refresh_ownership(restored.game)
        self.assertEqual(restored.game.ownership, self.game.ownership)
        self.assertEqual(restored_village.producing_inflow, Inflow.WEALTH)
        self.assertEqual(restored.game.city_foundings[self.owner], 5)
        self.assertEqual(sum(c.owner == self.owner and not c.is_village for c in restored.game.cities), 4)
        home = next(c for c in restored.game.cities if c.id == self.home.id)
        settler = add_settler(restored.game, home)
        self.assertTrue(found_city(restored.game, settler, 'Replacement Village', rng=Random(3)).is_village)

    def test_old_saves_recover_quota_from_initial_and_surviving_foundations(self):
        self.fill_city_quota()
        old = json.loads(dumps(self.controller))
        fields = old['snapshot']['fields']['game']['fields']
        fields.pop('city_foundings')
        for city in fields['cities']:
            city['fields'].pop('is_village')
        restored = loads(json.dumps(old).encode())
        self.assertEqual(restored.game.city_foundings[self.owner], 5)
        self.assertTrue(all(not city.is_village for city in restored.game.cities))


class VillageTradeTests(TestCase):
    def test_merchants_sell_village_food_to_another_civilization(self):
        game = city_chart()
        buyer, village, host = game.cities
        village.is_village = True
        village.select_inflow(Inflow.WEALTH)
        village.food_stored = 9
        self.assertGreater(city_commerce(game, village, 0).wealth, 0)
        buyer.food_stored = city_food(game, buyer).food_box - city_food(game, buyer).surplus - 2
        surplus = CityFood(produced=8, consumed=6, surplus=2, food_box=20, turns=None)
        with patch('openciv3.harbor_trade.city_food', side_effect=lambda state, site, hydro: (
                surplus if site.id == village.id else city_food(state, site, hydro))):
            desk = HarborMarket(game)
            self.assertEqual(desk.exportable_food(village), 0)
            self.assertFalse(any(q.cargo.source_city == village.id for q in desk.food_options(buyer, sponsor=buyer.owner)))
            self.assertFalse(any(b.order.source_city == village.id for b in desk.vendor_bids(village.owner)))
            game.harbor_trade.merchants = frozenset({village.owner, host.owner})
            game.players[buyer.owner].skip_first_turn = False
            game.player_order = (buyer.owner,)
            controller = TurnController(game, Random(0))
            self.assertIsInstance(controller.advance(), HumanTurn)
            session = ConsoleSession(controller)
            desk = HarborMarket(game)
            self.assertEqual(desk.exportable_food(village), 2)
            self.assertTrue(any(b.order.source_city == village.id for b in desk.vendor_bids(village.owner)))
            storefront = exchange(session, 'food', buyer.id, venue=host.id)
            offer = next(row for row in storefront['rows'] if row['source'].startswith(village.name) and row['quantity'] == 2)
            balance = desk.book.balance(village.owner, host.id)
            exchange(session, 'food', buyer.id, offer['id'], host.id)
            clear_harbor_markets(game)
            self.assertEqual(desk.book.food_delta(buyer.id, buyer.owner, game.turn), 2)
            self.assertEqual(desk.book.food_delta(village.id, village.owner, game.turn), -2)
            self.assertGreater(desk.book.balance(village.owner, host.id), balance)
