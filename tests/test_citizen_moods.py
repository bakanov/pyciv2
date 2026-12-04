from dataclasses import replace
from random import Random
import unittest

from openciv3.citizen_moods import first_unhappy_city, luxury_happiness, recalculate_moods, recalculate_all_moods, resolve_moods
from openciv3.cities import CitizenMood as M
from openciv3.city_economy import city_food, city_production
from openciv3.city_governor import first_ungovernable_city, govern_human_cities_state
from openciv3.game_state import GameState
from openciv3.turn_phases import advance_economic_round
import test_game_state


class CitizenMoodTests(unittest.TestCase):
    def unhappy_definition(self):
        definition = test_game_state.GameStateTests().definition()
        definition.difficulties = (replace(definition.difficulties[0], content_citizens=0),)
        definition.rules = replace(definition.rules, governments=tuple(
            replace(government, military_police_limit=0) for government in definition.rules.governments))
        definition.world = replace(definition.world, tiles=tuple(
            replace(tile, resource=-1) for tile in definition.world.tiles))
        return definition

    def test_initialization_sets_moods_without_entering_disorder(self):
        game = GameState.from_scenario(self.unhappy_definition())
        city = game.cities[0]
        self.assertEqual([resident.mood for resident in city.residents], [M.UNHAPPY] * 3)
        self.assertFalse(city.disorder)
        recalculate_all_moods(game, enter_disorder=True)
        self.assertTrue(city.disorder)
        game.scenario.difficulties = (replace(game.scenario.difficulties[0], content_citizens=3),)
        recalculate_all_moods(game, enter_disorder=True)
        self.assertEqual([resident.mood for resident in city.residents], [M.CONTENT] * 3)
        self.assertFalse(city.disorder)

    def test_end_turn_warning_rechecks_current_moods_without_starting_disorder(self):
        game = GameState.from_scenario(self.unhappy_definition())
        city = game.cities[0]
        self.assertIsNone(first_unhappy_city(game, 0))
        city.residents[0].mood = M.HAPPY
        self.assertIs(first_unhappy_city(game, city.owner), city)
        self.assertFalse(city.disorder)
        game.scenario.difficulties = (replace(game.scenario.difficulties[0], content_citizens=3),)
        self.assertIsNone(first_unhappy_city(game, city.owner))

    def test_governor_makes_one_assignment_to_reach_a_safe_tie(self):
        definition = self.unhappy_definition()
        definition.difficulties = (replace(definition.difficulties[0], content_citizens=1),)
        game = GameState.from_scenario(definition)
        city = game.cities[0]
        before = [(resident.citizen_type, resident.tile_worked) for resident in city.residents]
        player = game.players[city.owner]
        rates = (player.tax_rate, player.science_rate, player.luxury_rate)

        self.assertIsNone(first_ungovernable_city(game, city.owner))
        self.assertEqual([(resident.citizen_type, resident.tile_worked) for resident in city.residents], before)
        for participant in game.players:
            participant.has_played_current_turn = True
        advance_economic_round(game, rng=Random(1))

        city = game.cities[0]
        after = [(resident.citizen_type, resident.tile_worked) for resident in city.residents]
        self.assertEqual(sum(first != second for first, second in zip(before, after, strict=True)), 1)
        self.assertEqual([resident.mood for resident in city.residents if resident.tile_worked is not None],
                         [M.HAPPY, M.UNHAPPY])
        self.assertFalse(city.disorder)
        self.assertEqual(city_food(game, city).surplus, 0)
        player = game.players[city.owner]
        self.assertEqual((player.tax_rate, player.science_rate, player.luxury_rate), rates)
        govern_human_cities_state(game, city.owner)
        self.assertEqual([(resident.citizen_type, resident.tile_worked) for resident in game.cities[0].residents], after)
        game.validate()

    def test_governor_leaves_assignments_when_the_city_cannot_spare_enough_food(self):
        game = GameState.from_scenario(self.unhappy_definition())
        city = game.cities[0]
        before = [(resident.citizen_type, resident.tile_worked) for resident in city.residents]
        self.assertIs(first_ungovernable_city(game, city.owner), city)
        govern_human_cities_state(game, city.owner)
        self.assertEqual([(resident.citizen_type, resident.tile_worked) for resident in game.cities[0].residents], before)

    def test_initialization_uses_connected_luxury(self):
        from openciv3.rules import Resource, ResourceKind, WorkerJob, Yield
        from openciv3.world import Overlay
        definition = self.unhappy_definition()
        definition.rules = replace(definition.rules,
            resources=(Resource('Silks', '', ResourceKind.LUXURY, 0, 0, 0, -1, Yield(0, 0, 0)),),
            worker_jobs=(WorkerJob('Road', '', 1, -1, (), 'BuildRoad'),))
        definition.world = replace(definition.world, tiles=tuple(
            replace(tile, resource=0, overlays=Overlay.ROAD) if (tile.x, tile.y) == (12, 10) else tile
            for tile in definition.world.tiles))
        city = GameState.from_scenario(definition).cities[0]
        self.assertEqual([resident.mood for resident in city.residents], [M.CONTENT, M.UNHAPPY, M.UNHAPPY])
        self.assertFalse(city.disorder)

    def test_positive_content_then_happiness_and_odd_remainder(self):
        self.assertEqual(resolve_moods(4, 1, 1, 3), [M.HAPPY, M.HAPPY, M.CONTENT, M.UNHAPPY])
        self.assertEqual(resolve_moods(3, 0, 0, 3), [M.HAPPY, M.CONTENT, M.UNHAPPY])
        self.assertEqual(resolve_moods(2, 0, 100, 0), [M.CONTENT, M.CONTENT])

    def test_negative_points_neutralize_before_mood_changes(self):
        self.assertEqual(resolve_moods(3, 2, -2, 3), [M.HAPPY, M.CONTENT, M.UNHAPPY])
        self.assertEqual(resolve_moods(3, 2, 1, -3), [M.UNHAPPY] * 3)
        self.assertEqual(resolve_moods(3, 2, 4, -1), [M.CONTENT] * 3)
        self.assertEqual(resolve_moods(3, 2, -2, -1), [M.UNHAPPY, M.CONTENT, M.UNHAPPY])

    def test_marketplace_luxury_curve(self):
        self.assertEqual([luxury_happiness(i, True) for i in range(9)], [0, 1, 2, 4, 6, 9, 12, 16, 20])
        self.assertEqual(luxury_happiness(8, False), 8)

    def test_disorder_entry_is_explicit_and_luxuries_restore_order(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        game.scenario.difficulties = (replace(game.scenario.difficulties[0], content_citizens=0),)
        city.buildings.clear()
        game.units.clear()
        self.assertTrue(recalculate_moods(game, city, 0, 0))
        self.assertFalse(city.disorder)
        self.assertTrue(recalculate_moods(game, city, 0, 0, enter_disorder=True))
        self.assertTrue(city.disorder)
        recalculate_all_moods(game)
        self.assertTrue(city.disorder)
        self.assertFalse(recalculate_moods(game, city, 0, 8))
        self.assertTrue(city.disorder)
        self.assertEqual(city_production(game, city, 0).useful, 0)
        self.assertFalse(recalculate_moods(game, city, 0, 8, enter_disorder=True))
        self.assertFalse(city.disorder)

    def test_specialist_mood_is_preserved_and_excluded(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        specialist = next(i for i, citizen in enumerate(game.scenario.rules.citizens) if not citizen.default_citizen)
        for resident in city.residents:
            resident.citizen_type = specialist
            resident.mood = M.UNHAPPY
        self.assertFalse(recalculate_moods(game, city, 0, 0, enter_disorder=True))
        self.assertTrue(all(resident.mood == M.UNHAPPY for resident in city.residents))

    def test_wonder_doubles_the_linked_building_in_other_cities_until_obsolete(self):
        from openciv3.building_rules import BuildingEffect
        from openciv3.cities import CityBuilding
        import test_cities

        game = GameState.from_scenario(self.unhappy_definition())
        city = game.cities[0]
        player = game.players[city.owner]
        game.units.clear()
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        temple = replace(source, effects=BuildingEffect(0), content_faces=1, unhappy_faces=0,
                         rendered_obsolete_by=-1)
        wonder = replace(source, effects=BuildingEffect.WONDER, doubles_happiness=0,
                         content_faces=0, content_faces_all_cities=0, unhappy_faces_all_cities=0,
                         gain_in_every_city=-1, gain_in_every_city_on_continent=-1, rendered_obsolete_by=3)
        game.scenario.rules = replace(game.scenario.rules, buildings=(temple, wonder))
        city.buildings = [CityBuilding(0, city.owner)]
        wonder_city = replace(city, id=city.id + 1, x=city.x + 2,
                              buildings=[CityBuilding(1, city.owner)], residents=[])
        game.cities.append(wonder_city)
        player.known_technologies.discard(3)

        recalculate_moods(game, city, 0, 0)
        self.assertEqual([resident.mood for resident in city.residents], [M.CONTENT, M.CONTENT, M.UNHAPPY])
        player.known_technologies.add(3)
        recalculate_moods(game, city, 0, 0)
        self.assertEqual([resident.mood for resident in city.residents], [M.CONTENT, M.UNHAPPY, M.UNHAPPY])

    def test_building_content_and_hurry_penalty(self):
        from openciv3.cities import CityBuilding
        from openciv3.building_rules import BuildingEffect
        import test_cities
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        game.scenario.difficulties = (replace(game.scenario.difficulties[0], content_citizens=0),)
        game.units.clear()
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        building = replace(source, effects=BuildingEffect(0), content_faces=3, unhappy_faces=0, rendered_obsolete_by=3)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,),
            global_rules=(replace(game.scenario.rules.global_rules[0], turn_penalty_for_each_hurry_sacrifice=20),))
        city.buildings = [CityBuilding(0, city.owner)]
        game.players[city.owner].known_technologies.discard(3)
        self.assertFalse(recalculate_moods(game, city, 0, 0))
        city.pop_rush_unhappiness_turns = 41
        self.assertTrue(recalculate_moods(game, city, 0, 0))
        city.pop_rush_unhappiness_turns = 0
        game.players[city.owner].known_technologies.add(3)
        self.assertTrue(recalculate_moods(game, city, 0, 0))
