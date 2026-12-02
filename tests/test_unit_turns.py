from dataclasses import replace
from pathlib import Path
import unittest

from openciv3.building_rules import BuildingEffect as E
from openciv3.cities import CityBuilding
from openciv3.diplomacy import Relationship
from openciv3.json_rules import decode_global_rules, object_field
from openciv3.standalone import load_ruleset
from openciv3.unit_rules import UnitDomain
from openciv3.unit_turns import (HealingRates, begin_unit_turn, begin_player_unit_turn,
    healing_rate, max_hit_points, skip_unit_turn, fortify_unit, wake_unit)
from openciv3.unit_movement import move_unit
import test_unit_movement
import test_production_eligibility


class UnitTurnTests(unittest.TestCase):
    def fixture(self):
        game, unit = test_unit_movement.UnitMovementTests().fixture()
        game.cities[0].buildings.clear()
        unit.hit_points = 1
        return game, unit

    def building(self, game, effects):
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,
            buildings=(replace(building, effects=effects, rendered_obsolete_by=-1),))
        game.cities[0].buildings = [CityBuilding(0, game.cities[0].owner, game.year)]

    def test_rest_heals_city_and_resets_bombard_and_movement(self):
        game, unit = self.fixture()
        unit.defensive_bombards_remaining = 0
        fortify_unit(unit)
        self.assertEqual(begin_unit_turn(game,unit), 2)
        self.assertEqual(unit.hit_points,3)
        self.assertEqual(unit.defensive_bombards_remaining,1)
        self.assertEqual(unit.movement_remaining,2)
        self.assertTrue(unit.fortified)
        self.assertEqual(begin_unit_turn(game,unit),max_hit_points(game,unit)-3)
        self.assertEqual(unit.hit_points,max_hit_points(game,unit))

    def test_turn_healing_uses_the_json_city_rate(self):
        game, unit = self.fixture()
        catalog = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        object_field(catalog, 'healRates')['city'] = 0
        rules = decode_global_rules(catalog)
        game.scenario.rules = replace(game.scenario.rules, global_rules=(rules,))

        self.assertEqual(begin_unit_turn(game, unit), 0)
        self.assertEqual(unit.hit_points, 1)

    def test_skip_with_full_moves_heals_but_partial_skip_does_not(self):
        game, unit = self.fixture()
        skip_unit_turn(game,unit)
        skip_unit_turn(game,unit)
        self.assertTrue(unit.skipped_with_full_movement)
        self.assertEqual(unit.movement_remaining,0)
        self.assertEqual(begin_unit_turn(game,unit),2)
        self.assertFalse(unit.skipped_with_full_movement)
        unit.hit_points = 1
        unit.movement_remaining = 1
        skip_unit_turn(game,unit)
        self.assertEqual(begin_unit_turn(game,unit),0)
        self.assertEqual(unit.hit_points,1)

    def test_forced_skip_does_not_heal_or_carry_rest_flag(self):
        game, unit = self.fixture()
        skip_unit_turn(game,unit)
        self.assertEqual(begin_unit_turn(game,unit,skip=True),0)
        self.assertEqual(unit.movement_remaining,0)
        self.assertFalse(unit.skipped_with_full_movement)
        self.assertEqual(begin_unit_turn(game,unit),0)
        self.assertEqual(unit.movement_remaining,2)

    def test_repair_buildings_match_domain_and_obsolescence(self):
        game, unit = self.fixture()
        for domain, effect in ((UnitDomain.LAND,E.VETERAN_GROUND_UNITS),
                               (UnitDomain.SEA,E.VETERAN_SEA_UNITS),
                               (UnitDomain.AIR,E.VETERAN_AIR_UNITS)):
            game.scenario.rules = replace(game.scenario.rules,
                units=(replace(game.scenario.rules.units[0],domain=domain),))
            self.building(game,effect)
            self.assertEqual(healing_rate(game,unit),max_hit_points(game,unit)-1)
            game.scenario.rules = replace(game.scenario.rules,
                buildings=(replace(game.scenario.rules.buildings[0], rendered_obsolete_by=0),))
            game.players[unit.owner].known_technologies.add(0)
            self.assertEqual(healing_rate(game,unit),2)
        self.building(game,E.VETERAN_GROUND_UNITS)
        self.assertEqual(healing_rate(game,unit),2)  # air unit, wrong repair domain

    def test_territory_wonder_and_ships(self):
        game, unit = self.fixture()
        unit.x,unit.y = 12,10
        rates = HealingRates(friendly=3,neutral=2,hostile=0,city=4)
        self.assertEqual(healing_rate(game,unit,rates),2)
        game.ownership[(12,10)] = 0
        self.assertEqual(healing_rate(game,unit,rates),3)
        game.cities.append(replace(game.cities[0],id=1,owner=1,x=16))
        game.ownership[(12,10)] = 1
        self.assertEqual(healing_rate(game, unit, rates), 2)
        game.diplomacy.relationships[unit.owner, 1] = Relationship(at_war=True)
        self.assertEqual(healing_rate(game,unit,rates),0)
        self.building(game,E.ALLOWS_ENEMY_TERRITORY_HEALING)
        self.assertEqual(healing_rate(game,unit,rates),2)
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0],domain=UnitDomain.SEA),))
        self.assertEqual(healing_rate(game,unit,rates),0)
        with self.assertRaises(ValueError):
            HealingRates(hostile=-1)

    def test_ship_heals_at_city_rate_in_a_peaceful_foreign_port(self):
        game, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0], domain=UnitDomain.SEA),))
        game.cities[0].owner = 1
        self.building(game, E.VETERAN_SEA_UNITS)

        self.assertEqual(begin_unit_turn(game, unit), 2)
        self.assertEqual(unit.hit_points, 3)
        game.diplomacy.relationships[unit.owner, 1] = Relationship(at_war=True)
        self.assertEqual(begin_unit_turn(game, unit), 0)

    def test_naval_wonder_bonus_counts_for_turn_reset_and_resting(self):
        game, unit = self.fixture()
        self.building(game, E.SMALL_WONDER | E.INCREASED_SHIP_MOVEMENT)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,
            units=(replace(rules.units[0], domain=UnitDomain.SEA),),
            buildings=(replace(rules.buildings[0], extra_naval_movement=2, rendered_obsolete_by=0),))

        self.assertEqual(begin_unit_turn(game, unit), 0)
        self.assertEqual(unit.movement_remaining, 5)
        unit.movement_remaining -= 1
        skip_unit_turn(game, unit)
        self.assertEqual(begin_unit_turn(game, unit), 0)
        skip_unit_turn(game, unit)
        self.assertEqual(begin_unit_turn(game, unit), 2)

        game.players[unit.owner].known_technologies.add(0)
        begin_unit_turn(game, unit)
        self.assertEqual(unit.movement_remaining, 2)

    def test_player_boundary_only_changes_owned_units(self):
        game, unit = self.fixture()
        foreign = replace(unit,id=1,owner=1,movement_remaining=0)
        game.units.append(foreign)
        before = replace(foreign)
        self.assertEqual(begin_player_unit_turn(game,unit.owner),2)
        self.assertEqual(foreign,before)

    def test_move_wakes_and_prevents_rest_healing(self):
        game, unit = self.fixture()
        fortify_unit(unit)
        move_unit(game,unit,game.world.tile_at(12,10))
        self.assertFalse(unit.fortified)
        self.assertEqual(begin_unit_turn(game,unit),0)
        fortify_unit(unit)
        wake_unit(unit)
        self.assertFalse(unit.fortified)
