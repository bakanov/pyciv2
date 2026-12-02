from dataclasses import replace
import unittest

from openciv3.building_rules import BuildingEffect as E
from openciv3.city_production import create_city_unit
from openciv3.inflows import Inflow
from openciv3.unit_lifecycle import remove_unit, disband_unit
from openciv3.unit_missions import SettlerMission, assign_escort
from openciv3.unit_rules import UnitAbility, UnitOrder
from openciv3.scenario_model import MASS_REGICIDE
from openciv3.victory_report import victory_report
from openciv3.victory import VictoryKind, check_victory
import test_city_production
import test_production_eligibility


class UnitLifecycleTests(unittest.TestCase):
    def fixture(self):
        game, city = test_city_production.CityProductionTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0],orders=UnitOrder.LOAD,defense=1),))
        unit = create_city_unit(game,city,0)
        return game,city,unit

    def test_removed_ids_are_not_reused_and_survivors_not_renumbered(self):
        game,city,unit = self.fixture()
        second = create_city_unit(game,city,0)
        third = create_city_unit(game,city,0)
        remove_unit(game,second)
        game.validate()
        self.assertEqual([u.id for u in game.units],[0,2])
        remove_unit(game,third)
        new = create_city_unit(game,city,0)
        self.assertEqual(new.id,3)
        game.validate()
        self.assertEqual((second.hit_points,second.movement_remaining),(0,0))
        with self.assertRaises(ValueError):
            remove_unit(game,second)

    def test_cargo_and_escort_references_are_removed(self):
        game,city,unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0],capacity=2,orders=UnitOrder.LOAD|UnitOrder.UNLOAD),))
        cargo = create_city_unit(game,city,0)
        escort = create_city_unit(game,city,0)
        cargo.transported_by = unit.id
        cargo.settler_mission = SettlerMission('build_city',(2,2))
        assign_escort(game,cargo,escort)
        game.validate()
        result = remove_unit(game,unit)
        self.assertEqual(set(result.removed),{unit.id,cargo.id})
        self.assertIsNone(escort.escorting)
        self.assertIsNone(cargo.transported_by)
        game.validate()

    def test_mass_regicide_eliminates_the_civilization_when_its_last_king_is_removed(self):
        game, city, ordinary = self.fixture()
        rules = game.scenario.rules
        king = replace(rules.units[0], abilities=rules.units[0].abilities | UnitAbility.KING)
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], abilities=UnitAbility(0)), king))
        game.scenario.options = replace(game.scenario.options, victory_flags=MASS_REGICIDE)
        rival = next(player for player in game.players if not player.barbarian and player.civilization != city.owner)
        rival.included = True
        first = create_city_unit(game, city, 1)
        last = create_city_unit(game, city, 1)

        self.assertEqual(remove_unit(game, first).defeated, ())
        self.assertIn(city, game.cities)
        report = victory_report(game, city.owner)
        rulers, = (section for section in report.sections if section.title == 'Mass Regicide')
        self.assertEqual(rulers.rows[0][2:4], ('Your rulers remaining', '1'))
        result = remove_unit(game, last)
        self.assertEqual(result.defeated, (city.owner,))
        self.assertCountEqual(result.removed, (last.id, ordinary.id))
        self.assertNotIn(city, game.cities)
        self.assertTrue(game.players[city.owner].defeated)
        self.assertEqual(check_victory(game).kind, VictoryKind.REGICIDE)
        game.validate()

    def test_disband_floor_reward_uses_base_cost(self):
        game,city,unit = self.fixture()
        city.shields_stored = 7
        result = disband_unit(game,unit)
        self.assertEqual(result.shields,2)
        self.assertEqual(city.shields_stored,9)
        game.validate()

    def test_wealth_and_great_wonder_block_reward_small_wonder_does_not(self):
        for effect, reward in ((E.WONDER,0),(E.SMALL_WONDER,2)):
            game,city,unit = self.fixture()
            _,_,building = test_production_eligibility.BuildingEligibilityTests().fixture()
            game.scenario.rules = replace(game.scenario.rules,buildings=(replace(building,effects=effect),))
            city.select_building(0)
            self.assertEqual(disband_unit(game,unit).shields,reward)
        game,city,unit = self.fixture()
        city.select_inflow(Inflow.WEALTH)
        self.assertEqual(disband_unit(game,unit).shields,0)

    def test_last_settler_loss_eliminates_cityless_civilization(self):
        game,city,unit = self.fixture()
        game.cities.clear()
        game.ownership.clear()
        soldier = create_city_unit(game,city,0)
        settler_kind = replace(game.scenario.rules.units[0],orders=UnitOrder.BUILD_CITY)
        game.scenario.rules = replace(game.scenario.rules,units=(*game.scenario.rules.units,settler_kind))
        settler = create_city_unit(game,city,1)
        self.assertEqual(remove_unit(game,unit).defeated,())
        self.assertFalse(game.players[unit.owner].defeated)
        result = remove_unit(game,settler)
        self.assertEqual(result.defeated,(unit.owner,))
        self.assertIn(soldier.id,result.removed)
        self.assertEqual(game.units,[])
        self.assertFalse(game.visibility[unit.owner].visible)
        game.validate()

    def test_validation_rejects_dangling_transport_and_escort(self):
        game,city,unit = self.fixture()
        unit.transported_by = 42
        with self.assertRaisesRegex(ValueError,'transport'):
            game.validate()
        unit.transported_by = None
        unit.escorting = 42
        with self.assertRaisesRegex(ValueError,'escort'):
            game.validate()
