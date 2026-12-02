from dataclasses import replace
from random import Random
import unittest

from openciv3.combat import CombatOutcome as O, fight, promote, retreat_chance, roll_promotion
from openciv3.bombardment import BombardKind, bombard_target, fire_bombardment
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.diplomacy import Relationship
from openciv3.scenario_model import CAPTURE_THE_UNIT, VICTORY_POINT_SCORING
from openciv3.unit_movement import MoveStatus, move_unit
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitStrategy
from openciv3.world import Overlay
import test_combat_strength
import test_production_eligibility


class FixedRandom(Random):
    def __init__(self, values):
        super().__init__(0)
        self.values = iter(values)

    def random(self):
        return next(self.values)


class CombatTests(unittest.TestCase):
    def fixture(self, attacker_speed=1, defender_speed=1):
        game,attacker = test_combat_strength.CombatStrengthTests().fixture()
        attacker.x,attacker.y = 10,10
        for city in game.cities:
            game.ownership[(city.x,city.y)] = city.id
            for resident in city.residents:
                if resident.tile_worked is not None:
                    game.ownership[resident.tile_worked] = city.id
        attacker.hit_points = 3
        kind = game.scenario.rules.units[0]
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(kind,movement=attacker_speed),replace(kind,movement=defender_speed)),
            experience_levels=tuple(replace(level,retreat_bonus=100) for level in game.scenario.rules.experience_levels))
        defender = replace(attacker,id=1,owner=1,prototype=1,x=12)
        game.units.append(defender)
        game.diplomacy.relationships[attacker.owner,defender.owner] = Relationship(at_war=True)
        return game,attacker,defender

    def test_protection_pact_only_triggers_when_defender_is_attacked_in_its_territory(self):
        for in_territory in (True, False):
            with self.subTest(in_territory=in_territory):
                game, attacker, defender = self.fixture()
                ally = 3
                game.players[ally].included = True
                game.diplomacy.relationships[defender.owner, ally] = Relationship(mutual_protection=True)
                city = replace(game.cities[0], id=3, owner=defender.owner, x=14, y=10)
                game.cities.append(city)
                point = (defender.x, defender.y)
                if in_territory:
                    game.ownership[point] = city.id
                else:
                    game.ownership.pop(point, None)

                result = fight(game, attacker, defender, rng=Random(0))

                self.assertEqual(game.diplomacy.at_war(ally, attacker.owner), in_territory)
                self.assertFalse(game.diplomacy.at_war(ally, defender.owner))
                expected = ((ally, attacker.owner),) if in_territory else ()
                self.assertEqual(tuple((war.aggressor, war.defender) for war in result.protection_wars), expected)

    def test_unique_unit_victory_triggers_one_golden_age(self):
        for previous_age in (None, 0, 3):
            with self.subTest(previous_age=previous_age):
                game, attacker, defender = self.fixture()
                rules = game.scenario.rules
                game.scenario.rules = replace(rules,
                    units=(replace(rules.units[0], abilities=UnitAbility.STARTS_GOLDEN_AGE), rules.units[1]),
                    global_rules=(replace(rules.global_rules[0], golden_age_duration=7),))
                player = game.players[attacker.owner]
                player.golden_age_turns = previous_age
                result = fight(game, attacker, defender, rng=FixedRandom([0, 0, 0.5, 0, 0]))
                self.assertEqual(result.golden_age_started, attacker.owner if previous_age is None else None)
                self.assertEqual(player.golden_age_turns, 7 if previous_age is None else previous_age)

    def test_combat_can_create_the_configured_foreign_unit(self):
        for capture_roll in (0.1, 0.5):
            with self.subTest(capture_roll=capture_roll):
                game, attacker, defender = self.fixture()
                defender.nationality = defender.owner
                rules = game.scenario.rules
                capture_kind = replace(rules.units[1], name='Captured Worker', hp_bonus=0)
                game.scenario.rules = replace(
                    rules, units=(replace(rules.units[0], enslave_result=2), rules.units[1], capture_kind))
                result = fight(game, attacker, defender, rng=FixedRandom([0, 0, 0.5, 0, 0, capture_roll]))
                self.assertEqual(result.outcome, O.DEFENDER_KILLED)
                self.assertNotIn(defender, game.units)
                if capture_roll < 1 / 3:
                    worker = next(unit for unit in game.units if unit.id == result.captured_unit)
                    self.assertEqual((worker.prototype, worker.name), (2, 'Captured Worker'))
                    self.assertEqual((worker.owner, worker.nationality), (attacker.owner, defender.nationality))
                    self.assertEqual((worker.x, worker.y), (attacker.x, attacker.y))
                    self.assertEqual(worker.movement_remaining, 0)
                else:
                    self.assertIsNone(result.captured_unit)
                    self.assertEqual(game.units, [attacker])

    def test_privateer_captures_treasure_ship_without_declaring_war(self):
        for capture_roll in (0.1, 0.5):
            with self.subTest(capture_roll=capture_roll):
                game, privateer, ship = self.fixture()
                game.diplomacy.relationships.clear()
                scenario = game.scenario
                scenario.options = replace(scenario.options, victory_flags=CAPTURE_THE_UNIT)
                rules = scenario.rules
                scenario.rules = replace(rules, units=(
                    replace(rules.units[0], domain=UnitDomain.SEA, abilities=UnitAbility.HIDDEN_NATIONALITY, enslave_result=0),
                    replace(rules.units[1], domain=UnitDomain.SEA, capacity=3, orders=UnitOrder.UNLOAD),
                    replace(rules.units[1], domain=UnitDomain.LAND),
                    replace(rules.units[1], domain=UnitDomain.LAND, strategies=UnitStrategy.FLAG),
                ))
                target = test_combat_strength.CombatStrengthTests().change(game, (ship.x, ship.y),
                                                                         base_terrain=11, overlay_terrain=11)
                ship.hit_points = 1
                escort = replace(ship, id=game.allocate_unit_id(), prototype=2, transported_by=ship.id)
                prize = replace(ship, id=game.allocate_unit_id(), prototype=3, transported_by=escort.id)
                game.units.extend((escort, prize))

                result = move_unit(game, privateer, target, rng=FixedRandom([0, 0.9, capture_roll]))
                self.assertEqual(result.status, MoveStatus.MOVED)
                battle = result.combat
                self.assertEqual(battle.outcome, O.DEFENDER_KILLED)
                self.assertFalse(game.diplomacy.at_war(privateer.owner, ship.owner))
                self.assertTrue({ship.id, escort.id, prize.id}.isdisjoint(unit.id for unit in game.units))
                if capture_roll >= 1 / 3:
                    self.assertIsNone(battle.captured_unit)
                    self.assertFalse(battle.captured_ship)
                    continue
                self.assertTrue(battle.captured_ship)
                captured = {unit.prototype: unit for unit in game.units}
                self.assertEqual((captured[1].id, captured[1].hit_points), (battle.captured_unit, 1))
                self.assertEqual(captured[2].transported_by, captured[1].id)
                self.assertEqual(captured[3].transported_by, captured[2].id)
                self.assertTrue(all(unit.owner == privateer.owner for unit in captured.values()))

    def test_attacker_victory_removes_defender_and_can_promote(self):
        game,attacker,defender = self.fixture()
        rank = attacker.experience
        result = fight(game,attacker,defender,rng=FixedRandom([0,0,0.5,0,0]))
        self.assertEqual(result.outcome,O.DEFENDER_KILLED)
        self.assertEqual(result.rounds,3)
        self.assertEqual(result.promoted,attacker.id)
        self.assertIsNotNone(result.promotion)
        self.assertEqual(result.promotion.owner, attacker.owner)
        self.assertEqual(result.promotion.unit_name, attacker.name)
        self.assertEqual(result.promotion.rank, game.scenario.rules.experience_levels[rank + 1].name)
        self.assertEqual(attacker.experience,rank+1)
        self.assertEqual(attacker.hit_points,4)
        self.assertNotIn(defender,game.units)
        self.assertEqual((attacker.x,attacker.y),(10,10))
        game.validate()

    def test_lethal_bombardment_removes_unit_promotes_and_awards_victory_points(self):
        game, attacker, defender = self.fixture()
        game.scenario.options = replace(game.scenario.options, victory_flags=VICTORY_POINT_SCORING)
        game.scenario.scenario.sections.pop('GAME', None)
        game.scenario.defaults.sections.pop('GAME', None)
        attacker.movement_remaining = 1
        defender.hit_points = 1
        units = game.scenario.rules.units
        artillery = replace(units[0], orders=units[0].orders | UnitOrder.BOMBARD,
                            abilities=units[0].abilities | UnitAbility.LETHAL_LAND_BOMBARDMENT,
                            bombard_strength=10, bombard_range=2, rate_of_fire=1)
        game.scenario.rules = replace(game.scenario.rules, units=(artillery, replace(units[1], shield_cost=35)))
        point = (defender.x, defender.y)
        game.visibility[attacker.owner].visible.add(point)
        result = fire_bombardment(game, attacker, game.world.tile_at(*point), FixedRandom([0, 0]))
        self.assertEqual(result.removal.removed, (defender.id,))
        self.assertEqual(result.promotion.unit_id, attacker.id)
        self.assertEqual(attacker.facing_override, 'E')
        self.assertEqual(game.players[attacker.owner].victory_points, 35)

    def test_bombardment_prioritizes_enemies_in_a_mixed_stack(self):
        game, attacker, enemy = self.fixture()
        neutral = replace(enemy, id=2, owner=3, hit_points=3)
        enemy.hit_points = 2
        game.units.append(neutral)
        kind, defender_kind = game.scenario.rules.units
        artillery = replace(kind, orders=UnitOrder.BOMBARD, bombard_strength=10, bombard_range=2, rate_of_fire=1)
        game.scenario.rules = replace(game.scenario.rules, units=(artillery, defender_kind))
        point = enemy.x, enemy.y
        game.visibility[attacker.owner].visible.add(point)
        target = bombard_target(game, attacker, game.world.tile_at(*point))
        self.assertIsNotNone(target)
        self.assertEqual((target.opponent, target.unit_id), (enemy.owner, enemy.id))

    def test_cruise_missile_is_expended_on_hit_or_miss(self):
        for roll, hits in ((0.0, 1), (0.999, 0)):
            with self.subTest(roll=roll):
                game, missile, defender = self.fixture()
                attacker, target = game.scenario.rules.units
                launcher = replace(attacker, orders=UnitOrder.BOMBARD, abilities=UnitAbility.CRUISE_MISSILE,
                                   bombard_strength=10, bombard_range=2, rate_of_fire=1)
                game.scenario.rules = replace(game.scenario.rules, units=(launcher, target))
                point = defender.x, defender.y
                game.visibility[missile.owner].visible.add(point)

                result = fire_bombardment(game, missile, game.world.tile_at(*point), FixedRandom([roll]))

                self.assertEqual(result.hits, hits)
                self.assertNotIn(missile, game.units)
                self.assertEqual(result.replay.health_after_rounds[0][0], 0)
                self.assertIsNone(result.promotion)

    def test_bombardment_checks_river_crossing_toward_the_gun(self):
        game, attacker, defender = self.fixture()
        rules = game.scenario.rules
        gun = replace(rules.units[0], orders=UnitOrder.BOMBARD, bombard_range=2, rate_of_fire=1)
        game.scenario.rules = replace(rules, units=(gun, rules.units[1]))
        point = (12, 12)
        defender.x, defender.y = point
        test_combat_strength.CombatStrengthTests().change(game, point, river_connections=1 << 7)
        game.visibility[attacker.owner].visible.add(point)
        target = game.world.tile_at(*point)
        attacker.movement_remaining = 2

        # A shot from across the northwestern river misses. The same roll
        # succeeds from the southeastern side of the same tile.
        self.assertEqual(fire_bombardment(game, attacker, target, FixedRandom([0.71])).hits, 0)
        attacker.x, attacker.y = 14, 14
        self.assertEqual(fire_bombardment(game, attacker, target, FixedRandom([0.71])).hits, 1)

    def test_bombardment_downgrades_imported_improvement_layers_one_step_at_a_time(self):
        for upgrade, base in ((Overlay.RAILROAD, Overlay.ROAD), (Overlay.BARRICADE, Overlay.FORTRESS)):
            with self.subTest(upgrade=upgrade):
                game, attacker, defender = self.fixture()
                game.units.remove(defender)
                attacker.movement_remaining = 2
                rules = game.scenario.rules
                artillery = replace(rules.units[0], orders=UnitOrder.BOMBARD, bombard_strength=100,
                                    bombard_range=2, rate_of_fire=3)
                game.scenario.rules = replace(rules, units=(artillery, rules.units[1]))
                point = (defender.x, defender.y)
                test_combat_strength.CombatStrengthTests().change(game, point, overlays=upgrade | base)
                game.visibility[attacker.owner].visible.add(point)

                for expected in (base, Overlay(0)):
                    tile = game.world.tile_at(*point)
                    result = fire_bombardment(game, attacker, tile, Random(1))
                    self.assertEqual(result.hits, 1)
                    self.assertEqual(game.world.tile_at(*point).overlays, expected)

    def test_bombing_uses_operational_range_and_consumes_the_aircraft_turn(self):
        game, aircraft, defender = self.fixture()
        aircraft.movement_remaining = 3
        aircraft.transported_by = 2
        carrier = replace(aircraft, id=2, prototype=2, transported_by=None)
        game.units.append(carrier)
        defender.x, defender.y = 14, 10
        target = game.world.tile_at(defender.x, defender.y)
        game.visibility[aircraft.owner].visible.add((defender.x, defender.y))
        rules = game.scenario.rules
        bomber = replace(rules.units[aircraft.prototype], domain=UnitDomain.AIR, orders=UnitOrder.BOMBING,
                         bombard_strength=10, bombard_range=0, operational_range=1, rate_of_fire=1)
        ship = replace(rules.units[0], domain=UnitDomain.SEA, capacity=1, abilities=UnitAbility.CAN_CARRY_AIRCRAFT)
        game.scenario.rules = replace(rules, units=(bomber, rules.units[1], ship))
        self.assertIsNone(bombard_target(game, aircraft, target))
        game.scenario.rules = replace(rules, units=(replace(bomber, operational_range=2), rules.units[1], ship))

        result = fire_bombardment(game, aircraft, target, FixedRandom([0]))

        self.assertEqual(result.hits, 1)
        self.assertEqual(aircraft.movement_remaining, 0)
        self.assertEqual((aircraft.x, aircraft.y), (10, 10))
        self.assertEqual(aircraft.transported_by, carrier.id)

    def test_bombardment_uses_wall_defense_and_clears_imported_wall_flag(self):
        game, attacker, defender = self.fixture()
        city = game.cities[0]
        city.owner, city.walls = defender.owner, True
        city.disorder = True
        city.buildings = [CityBuilding(0, city.owner)]
        attacker.x, defender.x = defender.x, city.x
        rules = game.scenario.rules
        artillery = replace(rules.units[0], orders=UnitOrder.BOMBARD, bombard_strength=10, bombard_range=2)
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        wall = replace(building, effects=BuildingEffect(0), bombard_defense=90)
        game.scenario.rules = replace(rules, units=(artillery, rules.units[1]), buildings=(wall,))
        point = (city.x, city.y)
        game.visibility[attacker.owner].visible.add(point)
        tile = game.world.tile_at(*point)

        attacker.movement_remaining = 2
        self.assertEqual(fire_bombardment(game, attacker, tile, FixedRandom([0.5])).hits, 0)
        self.assertTrue(city.walls)
        self.assertEqual(fire_bombardment(game, attacker, tile, FixedRandom([0.05])).hits, 1)
        self.assertEqual(city.buildings, [])
        self.assertFalse(city.walls)
        self.assertTrue(city.disorder)

    def test_bombardment_targets_existing_walls_after_a_town_grows(self):
        game, attacker, defender = self.fixture()
        city = game.cities[0]
        city.owner = defender.owner
        attacker.x, defender.x = defender.x, city.x
        rules = game.scenario.rules
        artillery = replace(rules.units[0], orders=UnitOrder.BOMBARD, bombard_strength=10, bombard_range=2)
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        walls = replace(building, name='Walls', effects=BuildingEffect(0), bombard_defense=8)
        game.scenario.rules = replace(rules, units=(artillery, rules.units[1]), buildings=(walls,))
        city.buildings = [CityBuilding(0, city.owner)]
        while city.size <= rules.global_rules[0].maximum_level1_city_size:
            city.residents.append(replace(city.residents[0], nationality=city.owner, tile_worked=None))
        point = (city.x, city.y)
        tile = game.world.tile_at(*point)
        knowledge = game.visibility[attacker.owner]
        knowledge.visible.discard(point)
        knowledge.known.discard(point)
        self.assertIsNone(bombard_target(game, attacker, tile))
        knowledge.reveal(game.world, {point})

        self.assertEqual(bombard_target(game, attacker, tile).kind, BombardKind.CITY)
        result = fire_bombardment(game, attacker, tile, FixedRandom([0]))
        self.assertEqual(result.description, f'{city.name} lost Walls')
        self.assertEqual(defender.hit_points, 3)
        self.assertEqual(bombard_target(game, attacker, tile).unit_id, defender.id)
        self.assertNotIn(point, knowledge.visible)

    def test_attacker_death_no_promotion_when_roll_fails(self):
        game,attacker,defender = self.fixture()
        result = fight(game,attacker,defender,rng=FixedRandom([0.99,0.99,0.99,0.99,0.99]))
        self.assertEqual(result.outcome,O.ATTACKER_KILLED)
        self.assertIsNone(result.promoted)
        self.assertNotIn(attacker,game.units)
        self.assertEqual(defender.hit_points,3)
        game.validate()

    def test_attacker_retreat_keeps_position_and_last_hit_point(self):
        game,attacker,defender = self.fixture(attacker_speed=2)
        attacker.hit_points = 1
        result = fight(game,attacker,defender,rng=FixedRandom([0.99,0]))
        self.assertEqual(result.outcome,O.ATTACKER_RETREATED)
        self.assertEqual((attacker.x,attacker.y,attacker.hit_points),(10,10,1))
        self.assertEqual(len(game.units),2)

    def test_defender_retreat_moves_away_and_exhausted_retreat_fails(self):
        game,attacker,defender = self.fixture(defender_speed=2)
        result = fight(game,attacker,defender,rng=FixedRandom([0,0,0,0]))
        self.assertEqual(result.outcome,O.DEFENDER_RETREATED)
        self.assertEqual((defender.x,defender.y,defender.hit_points),(14,10,1))
        game,attacker,defender = self.fixture(defender_speed=2)
        defender.movement_remaining = 0
        result = fight(game,attacker,defender,rng=FixedRandom([0,0,0,0,0.99]))
        self.assertEqual(result.outcome,O.DEFENDER_KILLED)
        self.assertEqual((defender.x,defender.y),(12,10))

    def test_defender_retreat_preserves_camp_reward_and_animation(self):
        game, attacker, defender = self.fixture(defender_speed=2)
        game.players[attacker.owner].human = False
        game.players[defender.owner].human = True
        game.human_player = defender.owner
        point = (14, 10)
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=tile.overlays | Overlay.BARBARIAN_CAMP)
            if (tile.x, tile.y) == point else tile for tile in game.world.tiles
        ))
        game.scenario.world = game.world
        before = game.players[defender.owner].gold

        result = fight(game, attacker, defender, rng=FixedRandom([0, 0, 0, 0]))

        self.assertEqual(result.outcome, O.DEFENDER_RETREATED)
        gold = game.scenario.rules.global_rules[0].barbarian_camp_gold
        self.assertEqual(result.retreat_camp_gold, gold)
        self.assertEqual(game.players[defender.owner].gold, before + gold)
        self.assertFalse(game.world.tile_at(*point).overlays & Overlay.BARBARIAN_CAMP)
        self.assertEqual(result.replay.retreat, point)
        self.assertEqual((result.retreat_camp_replay.point, result.retreat_camp_replay.action), (point, 'VICTORY'))

    def test_defensive_bombard_fires_once_and_never_at_one_hp(self):
        game,attacker,defender = self.fixture()
        shooter = replace(defender,id=2,defensive_bombards_remaining=1)
        game.units.append(shooter)
        defender.hit_points = 1
        result = fight(game,attacker,defender,rng=FixedRandom([0,0,0.99]))
        self.assertEqual(result.bombarder,shooter.id)
        self.assertTrue(result.bombard_hit)
        self.assertEqual(attacker.hit_points,2)
        self.assertEqual(shooter.defensive_bombards_remaining,0)
        game,attacker,defender = self.fixture()
        shooter = replace(defender,id=2,defensive_bombards_remaining=1)
        game.units.append(shooter)
        attacker.hit_points = defender.hit_points = 1
        # Give the defender a city so its death does not also remove the shooter.
        game.cities.append(replace(game.cities[0],id=1,owner=1,x=16))
        result = fight(game,attacker,defender,rng=FixedRandom([0,0.99]))
        self.assertIsNone(result.bombarder)
        self.assertEqual(shooter.defensive_bombards_remaining,1)

    def test_embarked_units_cannot_defend_or_fire_defensive_bombardment(self):
        game, attacker, defender = self.fixture()
        rules = game.scenario.rules
        ship_type = replace(rules.units[1], domain=UnitDomain.SEA, capacity=2, bombard_strength=0)
        game.scenario.rules = replace(rules, units=(*rules.units, ship_type))
        ship = replace(defender, id=2, prototype=2)
        cargo = replace(defender, id=3, transported_by=ship.id, defensive_bombards_remaining=1)
        game.units.extend((ship, cargo))
        game.cities.append(replace(game.cities[0], id=1, owner=defender.owner, x=16))
        self.assertEqual(fight(game, attacker, cargo, rng=FixedRandom([])).outcome, O.IMPOSSIBLE)
        defender.hit_points = 1
        result = fight(game, attacker, defender, rng=FixedRandom([0, 0.99]))
        self.assertIsNone(result.bombarder)
        self.assertEqual(cargo.defensive_bombards_remaining, 1)

    def test_peace_and_invalid_target_do_not_mutate(self):
        game,attacker,defender = self.fixture()
        game.diplomacy.relationships.clear()
        before = replace(attacker),replace(defender)
        self.assertEqual(fight(game,attacker,defender,rng=FixedRandom([])).outcome,O.IMPOSSIBLE)
        self.assertEqual((attacker,defender),before)

    def test_configured_promotion_probability_overrides_biq_default(self):
        game, attacker, defender = self.fixture()
        rules = game.scenario.rules
        levels = list(rules.experience_levels)
        levels[attacker.experience] = replace(levels[attacker.experience], promotion_chance=0.0)
        game.scenario.rules = replace(rules, experience_levels=tuple(levels))
        self.assertIsNone(roll_promotion(game, attacker, defender, FixedRandom([0.0])))

    def test_promotion_limits_barbarians_and_speed_based_retreat(self):
        game,attacker,defender = self.fixture(attacker_speed=2)
        self.assertEqual(retreat_chance(game,attacker,defender),1)
        self.assertEqual(retreat_chance(game,defender,attacker),0)
        attacker.experience = len(game.scenario.rules.experience_levels)-1
        self.assertFalse(promote(game,attacker))
        attacker.owner = 0
        self.assertFalse(roll_promotion(game,attacker,defender,FixedRandom([])))
