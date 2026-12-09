from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from openciv3.production_eligibility import can_train, select_unit
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
import test_game_state
import test_cities


class UnitProductionTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        source = test_cities.CityInitializationTests().definition().rules.units[0]
        unit = replace(source, shield_cost=10, abilities=UnitAbility(0), available_to=(city.owner,),
                       prerequisite=-1, required_resources=(), domain=UnitDomain.LAND, upgrade_to=-1)
        game.scenario.rules = replace(game.scenario.rules, units=(unit,))
        return game, city, unit

    def test_requirements_and_rejected_selection(self):
        game, city, unit = self.fixture()
        self.assertTrue(can_train(game, city, 0))
        for change in ({'shield_cost': 0}, {'abilities': UnitAbility.ARMY}, {'available_to': (1,)},
                       {'prerequisite': 99}, {'required_resources': (0,)}):
            game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, **change),))
            self.assertFalse(can_train(game, city, 0))
            with self.assertRaises(ValueError):
                select_unit(game, city, 0)

    def test_naval_units_accept_adjacent_water_including_lakes(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, domain=UnitDomain.SEA),))
        self.assertFalse(can_train(game, city, 0))
        game.world = replace(game.world, tiles=tuple(replace(tile, base_terrain=11)
            if (tile.x,tile.y)==(12,10) else tile for tile in game.world.tiles))
        self.assertTrue(can_train(game, city, 0))

    def test_upgrade_skips_unavailable_civilizations_and_respects_tech(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, upgrade_to=1),
            replace(unit, available_to=(1,), upgrade_to=2), replace(unit, prerequisite=99)))
        self.assertTrue(can_train(game, city, 0))
        game.players[city.owner].known_technologies.add(99)
        self.assertFalse(can_train(game, city, 0))
        self.assertTrue(can_train(game, city, 0, allow_lesser_units=True))

    def test_unique_sibling_obsoletes_earlier_unit(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, name='Old', upgrade_to=1),
            replace(unit, name='Middle', prerequisite=98, upgrade_to=2),
            replace(unit, name='Future', prerequisite=99), replace(unit, name='Unique', upgrade_to=2)))
        self.assertFalse(can_train(game, city, 0))
        self.assertTrue(can_train(game, city, 3))

    def test_writing_replaces_nomad_with_settler_when_the_worker_line_later_merges(self):
        game, city, unit = self.fixture()
        common = replace(unit, available_to=(city.owner, city.owner + 1), orders=UnitOrder.BUILD_CITY)
        game.scenario.rules = replace(game.scenario.rules, units=(
            replace(common, name='Settler', prerequisite=99, upgrade_to=2),
            replace(common, name='Worker', prerequisite=99, orders=UnitOrder.BUILD_ROAD, upgrade_to=3),
            replace(common, name='Engineer', prerequisite=100, upgrade_to=3),
            replace(common, name='Droid', prerequisite=101),
            replace(common, name='Nomad', upgrade_to=0),
            replace(common, name='Settler Wagon', prerequisite=102, upgrade_to=2),
        ))
        self.assertTrue(can_train(game, city, 4))
        self.assertFalse(can_train(game, city, 0))
        game.players[city.owner].known_technologies.add(99)
        self.assertTrue(can_train(game, city, 1))
        self.assertTrue(can_train(game, city, 0))
        self.assertFalse(can_train(game, city, 4))
        game.players[city.owner].known_technologies.add(102)
        self.assertTrue(can_train(game, city, 5))
        self.assertTrue(can_train(game, city, 0))

    def test_untrainable_upgrades_do_not_hide_the_founder(self):
        game, city, unit = self.fixture()
        founder = replace(unit, orders=UnitOrder.BUILD_CITY, upgrade_to=1)
        for change in ({'unproducible': True}, {'shield_cost': 0}, {'orders': UnitOrder.BUILD_ROAD}):
            successor = replace(unit, orders=UnitOrder.BUILD_CITY)
            game.scenario.rules = replace(game.scenario.rules, units=(founder, replace(successor, **change)))
            self.assertTrue(can_train(game, city, 0), change)

    def test_upgrade_cycles_fail_without_hanging(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, upgrade_to=1), replace(unit, upgrade_to=0)))
        with self.assertRaisesRegex(ValueError, 'Cyclic'):
            can_train(game, city, 0)
