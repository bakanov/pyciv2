from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from civ3_ai.production_ai import UNAVAILABLE_SCORE, choose_naval_reinforcement, choose_production, score_unit
from openciv3.cities import CITY_FOUNDING_LIMIT
from openciv3.city_production import create_city_unit
from openciv3.unit_rules import UnitAbility, UnitOrder, UnitDomain, UnitStrategy
from openciv3.hydrology import Hydrology
from openciv3.inflows import Inflow, WealthRule
from openciv3.diplomacy import Relationship
from openciv3.turn_phases import advance_economic_round
from openciv3.world import Overlay
import test_city_production


class UnitProductionAITests(unittest.TestCase):
    def fixture(self):
        game, city = test_city_production.CityProductionTests().fixture()
        unit = replace(game.scenario.rules.units[0], attack=2, defense=2, population_cost=0,
                       orders=UnitOrder(0), domain=UnitDomain.LAND)
        game.scenario.rules = replace(game.scenario.rules, units=(unit,))
        return game, city, unit

    def score(self, game, city, **changes):
        inputs = dict(best_attack=2, best_defense=2, open_city_spots=4, expanding=True,
                      unescorted_settler=False, worker_types=frozenset())
        inputs.update(changes)
        return score_unit(game, city, 0, 0, **inputs)

    def test_wartime_combat_weight(self):
        game, city, _ = self.fixture()
        peace = self.score(game, city)
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertEqual(self.score(game, city) - peace, 10)

    def test_unprotected_city_rejects_defenseless_units(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, defense=0),))
        self.assertEqual(self.score(game, city), UNAVAILABLE_SCORE)

    def test_rejected_unit_is_never_chosen(self):
        game, city, unit = self.fixture()
        rules = game.scenario.rules
        unit = replace(unit, defense=0, abilities=UnitAbility(0), required_resources=(),
                       prerequisite=-1, available_to=(city.owner,), upgrade_to=-1,
                       upgrade_branches=(), unproducible=False)
        settings = replace(rules.global_rules[0], wealth=WealthRule.UNAVAILABLE)
        game.scenario.rules = replace(rules, units=(unit,), buildings=(), global_rules=(settings,))
        city.buildings.clear()
        game.units.clear()

        def choose():
            return choose_production(game, city, 0, rng=Random(1), worker_types=frozenset())

        self.assertEqual(choose().kind, 'idle')
        game.scenario.rules = replace(game.scenario.rules, units=(unit, replace(unit, defense=2)))
        defender = choose()
        self.assertEqual((defender.kind, defender.index), ('unit', 1))
        game.scenario.rules = replace(game.scenario.rules, units=(unit,),
                                      global_rules=(replace(settings, wealth=WealthRule.COMMERCE),))
        self.assertEqual(choose().kind, 'wealth')

    def test_chooser_excludes_unneeded_settler_and_inland_ship(self):
        game, city, unit = self.fixture()
        rules = game.scenario.rules
        unit = replace(unit, required_resources=(), prerequisite=-1,
                       available_to=(city.owner,), upgrade_to=-1, upgrade_branches=(), unproducible=False)
        settings = replace(rules.global_rules[0], wealth=WealthRule.UNAVAILABLE)
        city.buildings.clear()
        for candidate in (replace(unit, orders=UnitOrder.BUILD_CITY), replace(unit, domain=UnitDomain.SEA)):
            with self.subTest(candidate=candidate.domain):
                game.scenario.rules = replace(rules, units=(candidate,), buildings=(), global_rules=(settings,))
                with patch('civ3_ai.production_ai.count_open_sites', return_value=0):
                    choice = choose_production(game, city, 0, rng=Random(1), worker_types=frozenset())
                self.assertEqual(choice.kind, 'idle')

    def test_review_can_keep_a_queued_unit_through_a_temporary_budget_shortfall(self):
        game, city, unit = self.fixture()
        game.autopilot_mode = True
        game.units.clear()
        city.buildings.clear()
        rules = game.scenario.rules
        player = game.players[city.owner]
        player.gold = 250
        governments = tuple(
            replace(gov, free_units=0, free_units_per_town=0, free_units_per_city=0, unit_cost=50)
            if index == player.government else gov for index, gov in enumerate(rules.governments)
        )
        unit = replace(unit, shield_cost=100, require_support=True, prerequisite=-1,
                       abilities=UnitAbility(0), available_to=(city.owner,), required_resources=(),
                       upgrade_to=-1, upgrade_branches=(), unproducible=False)
        game.scenario.rules = replace(rules, units=(unit,), buildings=(), governments=governments)
        game.scenario.difficulties = tuple(replace(level, additional_free_support=0, support_per_settlement=0)
                                          for level in game.scenario.difficulties)
        city.select_unit(0)
        city.shields_stored = 20

        fresh = choose_production(game, city, 0, rng=Random(1), worker_types=frozenset())
        review = choose_production(game, city, 0, rng=Random(1), worker_types=frozenset(), reviewing=True)
        self.assertEqual(fresh.kind, 'wealth')
        self.assertEqual((review.kind, review.index), ('unit', 0))

    def test_settlers_require_open_sites_and_worker_boost_uses_unimproved_tiles(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, orders=UnitOrder.BUILD_CITY, population_cost=1),))
        self.assertEqual(self.score(game, city, open_city_spots=0), UNAVAILABLE_SCORE)
        self.assertGreater(self.score(game, city, open_city_spots=4), self.score(game, city, open_city_spots=2))
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, population_cost=1),))
        game.world = replace(game.world, tiles=tuple(replace(tile, overlays=Overlay(0)) for tile in game.world.tiles))
        game.scenario.world = game.world
        self.assertGreater(self.score(game, city, worker_types=frozenset({0})), self.score(game, city))

    def test_first_colony_takes_priority_over_a_faster_military_unit_at_peace(self):
        game, city, unit = self.fixture()
        game.players[city.owner].human = False
        game.players[city.owner].gold = 1000
        game.units.clear()
        city.buildings.clear()
        rules = game.scenario.rules
        guard = replace(unit, abilities=UnitAbility(0), required_resources=(), prerequisite=-1,
                        available_to=(city.owner,), upgrade_to=-1, upgrade_branches=(), unproducible=False)
        settler = replace(guard, attack=0, defense=0, population_cost=2, shield_cost=200,
                          orders=UnitOrder.BUILD_CITY)
        game.scenario.rules = replace(rules, units=(guard, settler), buildings=())
        create_city_unit(game, city, 0)

        with patch('civ3_ai.production_ai.count_open_sites', return_value=4):
            choice = choose_production(game, city, 0, rng=Random(1), worker_types=frozenset())

        self.assertEqual((choice.kind, choice.index), ('unit', 1))

        # A civilization can be down to one city after using all five slots.
        # A village no longer gets the first-colony override in that position.
        game.city_foundings[city.owner] = CITY_FOUNDING_LIMIT
        with patch('civ3_ai.production_ai.count_open_sites', return_value=4):
            choice = choose_production(game, city, 0, rng=Random(1), worker_types=frozenset())
        self.assertEqual((choice.kind, choice.index), ('unit', 0))

    def test_completed_settler_counts_once_before_it_has_a_destination(self):
        for sites, next_unit in ((1, None), (2, 0)):
            with self.subTest(sites=sites):
                game, city, unit = self.fixture()
                human = next(player for player in game.players
                             if player.included and not player.barbarian and player.civilization != city.owner)
                game.human_player = human.civilization
                game.players[city.owner].human = False
                human.human = True
                rules = game.scenario.rules
                settler = replace(unit, name='Settler', orders=UnitOrder.BUILD_CITY,
                                  abilities=UnitAbility(0), defense=0, population_cost=1,
                                  available_to=(city.owner,), prerequisite=-1, required_resources=(),
                                  upgrade_to=-1, upgrade_branches=())
                garrison = replace(unit, unproducible=True)
                settings = replace(rules.global_rules[0], wealth=WealthRule.UNAVAILABLE)
                city.buildings.clear()
                game.scenario.rules = replace(rules, units=(settler, garrison), buildings=(), global_rules=(settings,))
                second_id = game.allocate_city_id()
                second = replace(city, id=second_id, name='Second', x=16, capital=False, producing_unit=None,
                                 food_stored=10, residents=[replace(resident, city=second_id, tile_worked=None)
                                                            for resident in city.residents[:2]])
                game.cities.append(second)
                create_city_unit(game, city, 1)
                create_city_unit(game, second, 1)
                city.shields_stored = settler.shield_cost

                with patch('civ3_ai.production_ai.count_open_sites', return_value=sites):
                    advance_economic_round(game, rng=Random(1))

                completed, = [unit for unit in game.units if unit.prototype == 0]
                self.assertIsNone(completed.settler_mission)
                city = next(other for other in game.cities if other.id == city.id)
                self.assertEqual(city.producing_unit, next_unit)
                second = next(other for other in game.cities if other.id == second_id)
                self.assertIsNone(second.producing_unit)

    def test_full_population_cost_requires_real_growth_before_completion(self):
        game, city, unit = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(unit, population_cost=city.size),))
        city.food_stored = 18
        self.assertGreater(self.score(game, city), UNAVAILABLE_SCORE)

        limits = replace(rules.global_rules[0], maximum_level1_city_size=city.size)
        game.scenario.rules = replace(game.scenario.rules, global_rules=(limits,))
        self.assertEqual(self.score(game, city), UNAVAILABLE_SCORE)

        game.scenario.rules = replace(game.scenario.rules, global_rules=rules.global_rules)
        for resident in city.residents:
            resident.tile_worked = None
        self.assertEqual(self.score(game, city), UNAVAILABLE_SCORE)

    def test_naval_policy_requires_ocean_and_reachable_frontier(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, domain=UnitDomain.SEA),))
        self.assertEqual(self.score(game, city), UNAVAILABLE_SCORE)
        center = game.world.tile_at(city.x, city.y)
        ocean = next(tile for tile in game.world.neighbors(center)
                     if all((other.x, other.y) != (tile.x, tile.y) for other in game.units))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=11, overlay_terrain=11, freshwater=False) if tile is ocean else tile
            for tile in game.world.tiles))
        game.scenario.world = game.world
        knowledge = game.visibility[city.owner]
        knowledge.frontier.clear()
        self.assertEqual(self.score(game, city), UNAVAILABLE_SCORE)
        self.assertFalse(knowledge.fully_explored_oceans)
        knowledge.known.clear()
        knowledge.frontier.add((ocean.x, ocean.y))
        self.assertGreater(self.score(game, city), UNAVAILABLE_SCORE)
        self.assertEqual(knowledge.exploration_targets, {})
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertEqual(self.score(game, city), UNAVAILABLE_SCORE)

    def test_wartime_port_replaces_local_fleet_losses(self):
        game, city, land = self.fixture()
        game.players[city.owner].human = False
        rules = game.scenario.rules
        warship = replace(land, name='Warship', domain=UnitDomain.SEA, strategies=UnitStrategy.NAVAL_POWER,
                          available_to=(city.owner,), prerequisite=-1, required_resources=(),
                          upgrade_branches=(), upgrade_to=-1)
        transport = replace(warship, strategies=UnitStrategy.NAVAL_TRANSPORT, capacity=2, shield_cost=1)
        wealth_rules = replace(rules.global_rules[0], shields_cost_per_gold=8)
        game.scenario.rules = replace(rules, units=(land, warship, transport), global_rules=(wealth_rules,))
        create_city_unit(game, city, 0)
        center = game.world.tile_at(city.x, city.y)
        coast = game.world.neighbors(center)[0]
        point = coast.x, coast.y
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=11, overlay_terrain=11, freshwater=False) if tile == coast else tile
            for tile in game.world.tiles))
        game.scenario.world = game.world
        hydro = Hydrology.from_world(game.world)
        enemy = create_city_unit(game, city, 1)
        enemy.owner = enemy.nationality = 1
        enemy.x, enemy.y = point
        game.visibility[city.owner].visible.add(point)
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        city.select_inflow(Inflow.WEALTH)

        choice = choose_production(game, city, 0, rng=Random(1), worker_types=frozenset(), hydro=hydro)
        self.assertEqual((choice.kind, choice.index), ('unit', 1))

        friendly = create_city_unit(game, city, 1)
        self.assertIsNone(choose_naval_reinforcement(game, city, 0, hydro=hydro))
        game.units.remove(friendly)
        game.visibility[city.owner].visible.discard(point)
        self.assertIsNone(choose_naval_reinforcement(game, city, 0, hydro=hydro))

    def test_zero_attack_maximum_is_finite(self):
        import math
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, attack=0),))
        self.assertTrue(math.isfinite(self.score(game, city, best_attack=0)))
