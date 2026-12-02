from dataclasses import replace
from pathlib import Path
import unittest

from openciv3.building_rules import BuildingEffect
from openciv3.combat_strength import CombatRole as R, combat_strength, strength_bonuses, top_defender
from openciv3.cities import CityBuilding
from openciv3.diplomacy import Relationship
from openciv3.json_rules import decode_global_rules, object_field, records
from openciv3.standalone import load_ruleset
from openciv3.unit_rules import UnitDomain
from openciv3.world import Overlay
import test_pathfinding
import test_production_eligibility


class CombatStrengthTests(unittest.TestCase):
    def fixture(self):
        game,unit = test_pathfinding.PathfindingTests().fixture()
        game.cities[0].buildings.clear()
        unit.x,unit.y = 12,10
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,
            units=(replace(rules.units[0],attack=4,defense=2,bombard_strength=6),),
            terrains=tuple(replace(t,defense_bonus=10) for t in rules.terrains),
            global_rules=(replace(rules.global_rules[0],fortifications_defensive_bonus=25,
                river_defensive_bonus=25,town_defense_bonus=0,city_defense_bonus=50,
                metropolis_defense_bonus=100,maximum_level1_city_size=6,maximum_level2_city_size=12),))
        return game,unit

    def change(self,game,point,**fields):
        return test_pathfinding.PathfindingTests().change(game,point,**fields)

    def test_additive_fortification_terrain_and_holdings(self):
        game,unit = self.fixture()
        unit.fortified = True
        self.change(game,(12,10),overlays=Overlay.FORTRESS)
        self.assertAlmostEqual(combat_strength(game,unit,R.DEFENSE),2*1.85)
        self.change(game,(12,10),overlays=Overlay.FORTRESS|Overlay.BARRICADE)
        self.assertAlmostEqual(combat_strength(game,unit,R.DEFENSE),2*2.35)
        self.assertEqual(combat_strength(game,unit,R.ATTACK),4)
        self.assertEqual(strength_bonuses(game,unit,R.ATTACK),())

    def test_radar_towers_buff_builder_without_stacking(self):
        game, unit = self.fixture()
        for point in ((10, 10), (16, 10)):
            self.change(game, point, overlays=Overlay.RADAR_TOWER, installation_owner=unit.owner)
        self.assertAlmostEqual(combat_strength(game, unit, R.ATTACK), 5)
        self.assertAlmostEqual(combat_strength(game, unit, R.DEFENSE), 2.7)
        self.assertAlmostEqual(combat_strength(game, unit, R.BOMBARD), 6)
        rival = replace(unit, owner=1)
        self.assertAlmostEqual(combat_strength(game, rival, R.ATTACK), 4)
        unit.x, unit.y = 2, 2
        self.assertAlmostEqual(combat_strength(game, unit, R.ATTACK), 4)

    def test_holdings_use_json_defense_amounts(self):
        game, unit = self.fixture()
        catalog = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        improvements = {row['key']: row for row in records(catalog, 'terrainImprovements')}
        object_field(improvements['fortress'], 'defenseBonus')['amount'] = 0.25
        object_field(improvements['barricade'], 'defenseBonus')['amount'] = 0.75
        rules = decode_global_rules(catalog)
        game.scenario.rules = replace(game.scenario.rules, global_rules=(rules,))

        self.change(game, (12, 10), overlays=Overlay.FORTRESS)
        self.assertAlmostEqual(combat_strength(game, unit, R.DEFENSE), 2 * 1.35)
        self.change(game, (12, 10), overlays=Overlay.FORTRESS | Overlay.BARRICADE)
        self.assertAlmostEqual(combat_strength(game, unit, R.DEFENSE), 2 * 1.85)

    def test_great_wall_doubles_direct_combat_only_against_barbarians_until_obsolete(self):
        game, unit = self.fixture()
        city = game.cities[0]
        _, _, template = test_production_eligibility.BuildingEligibilityTests().fixture()
        wall = replace(template, effects=BuildingEffect.WONDER | BuildingEffect.DOUBLE_COMBAT_VS_BARBARIANS,
                       rendered_obsolete_by=6)
        game.scenario.rules = replace(game.scenario.rules, buildings=(wall,))
        city.buildings.append(CityBuilding(0, city.owner, game.year))
        barbarian = replace(unit, owner=0)
        rival = replace(unit, owner=1)

        self.assertEqual(combat_strength(game, unit, R.ATTACK, opponent=barbarian), 8)
        self.assertAlmostEqual(combat_strength(game, unit, R.DEFENSE, opponent=barbarian), 4.4)
        self.assertEqual(combat_strength(game, unit, R.BOMBARD, opponent=barbarian), 6)
        self.assertEqual(combat_strength(game, unit, R.ATTACK, opponent=rival), 4)
        game.players[unit.owner].known_technologies.add(6)
        self.assertEqual(combat_strength(game, unit, R.ATTACK, opponent=barbarian), 4)

    def test_river_direction_and_combat_role_base_values(self):
        game,unit = self.fixture()
        self.change(game,(12,10),river_connections=1<<7)
        across = game.world.tile_at(11,9)
        for role in (R.DEFENSE,R.BOMBARD_DEFENSE,R.DEFENSIVE_BOMBARD_DEFENSE):
            self.assertAlmostEqual(combat_strength(game,unit,role,attack_from=across),2*1.35)
            self.assertAlmostEqual(combat_strength(game,unit,role),2*1.1)
        for role in (R.BOMBARD,R.DEFENSIVE_BOMBARD):
            self.assertEqual(combat_strength(game,unit,role),6)

    def test_city_size_and_town_only_buildings(self):
        game,unit = self.fixture()
        city = game.cities[0]
        unit.x,unit.y = city.x,city.y
        _,_,building = test_production_eligibility.BuildingEligibilityTests().fixture()
        walls = replace(building,defense_bonus=50,bombard_defense=8,rendered_obsolete_by=0)
        game.scenario.rules = replace(game.scenario.rules,buildings=(walls,))
        game.players[unit.owner].known_technologies.add(0)
        city.buildings = [CityBuilding(0,city.owner,game.year)]
        city.residents = [replace(city.residents[0]) for _ in range(6)]
        self.assertAlmostEqual(combat_strength(game,unit,R.DEFENSE),2*1.6)
        city.residents.append(replace(city.residents[0]))
        self.assertNotIn(walls.name,[b.description for b in strength_bonuses(game,unit,R.DEFENSE)])
        self.assertAlmostEqual(combat_strength(game,unit,R.DEFENSE),2*1.6)
        city.residents = [replace(city.residents[0]) for _ in range(13)]
        self.assertAlmostEqual(combat_strength(game,unit,R.DEFENSE),2*2.1)

    def test_defender_prefers_hostility_then_hp_and_stable_ties(self):
        game,attacker = self.fixture()
        attacker.x,attacker.y = 10,10
        friendly = replace(attacker,id=1,x=12,hit_points=100)
        enemy = replace(friendly,id=2,owner=1,hit_points=1)
        enemy2 = replace(enemy,id=3,hit_points=3)
        game.units.extend((friendly,enemy,enemy2))
        game.diplomacy.relationships[attacker.owner,1] = Relationship(at_war=True)
        target = game.world.tile_at(12,10)
        self.assertIs(top_defender(game,attacker,target),enemy2)
        enemy.hit_points = 3
        self.assertIs(top_defender(game,attacker,target),enemy)
        game.scenario.rules = replace(game.scenario.rules,
            units=(*game.scenario.rules.units,replace(game.scenario.rules.units[0],domain=UnitDomain.SEA)))
        enemy.prototype = 1
        self.assertIs(top_defender(game,attacker,target),enemy2)
        enemy2.transported_by = enemy.id
        self.assertIs(top_defender(game,attacker,target),friendly)
        self.assertIsNone(top_defender(game,attacker,game.world.tile_at(14,10)))

    def test_negative_bonus_multiplier_is_clamped(self):
        game,unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            terrains=tuple(replace(t,defense_bonus=-200) for t in game.scenario.rules.terrains))
        self.assertEqual(combat_strength(game,unit,R.DEFENSE),0)
