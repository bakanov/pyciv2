from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from openciv3.research import available_technologies, select_research, remaining_research_cost, estimate_research_turns
from openciv3.rules import Technology, TechnologyEffect
from openciv3.diplomacy import Relationship
from openciv3.research import acquire_technology, claim_free_technology, advance_research
from openciv3.research import research_path, queue_research, start_queued_research
from openciv3.research import pick_ai_research, acquire_technologies
import test_game_state


class ResearchTests(unittest.TestCase):
    def test_ai_picks_cheapest_and_preserves_active_progress(self):
        game, player = self.fixture()
        pick_ai_research(game, player)
        self.assertIsNone(player.researching)
        player.human = False
        pick_ai_research(game, player)
        self.assertEqual((player.researching, player.research_queue), (3, [3]))
        player.beakers = 23
        pick_ai_research(game, player)
        self.assertEqual(player.beakers, 23)

    def test_ai_free_advances_and_discovery_select_next_target(self):
        game, player = self.fixture()
        player.human = False
        player.free_technologies = 1
        pick_ai_research(game, player)
        self.assertIn(3, player.known_technologies)
        self.assertEqual((player.free_technologies, player.researching), (0, 0))
        player.beakers, player.turns_researched = 1000, 3
        self.assertEqual(advance_research(game, player), 0)
        self.assertEqual(player.researching, 1)
        self.assertEqual(player.beakers, 0)

    def test_trade_batch_grants_before_ai_spends_free_advance(self):
        game, player = self.fixture()
        player.human = False
        player.free_technologies = 1
        acquire_technologies(game, player, [0, 3])
        self.assertTrue({0, 1, 3}.issubset(player.known_technologies))
        self.assertEqual(player.free_technologies, 0)
        self.assertIsNone(player.researching)
        previous = set(player.known_technologies)
        with self.assertRaises(ValueError):
            acquire_technologies(game, player, [2, 999])
        self.assertEqual(player.known_technologies, previous)

    def test_ai_recovers_stale_queue_and_keeps_unspendable_bonus(self):
        game, player = self.fixture()
        player.human = False
        player.research_queue = [2]
        pick_ai_research(game, player)
        self.assertEqual(player.researching, 3)
        player.known_technologies.update((0, 1, 3))
        player.free_technologies = 2
        pick_ai_research(game, player)
        self.assertIsNone(player.researching)
        self.assertEqual(player.free_technologies, 2)

    def test_queue_replaces_or_appends_without_losing_current_progress(self):
        game, player = self.fixture()
        queue_research(game, player, 1)
        self.assertEqual((player.research_queue, player.researching), ([0, 1], 0))
        player.beakers = 25
        queue_research(game, player, 3, append=True)
        queue_research(game, player, 1, append=True)
        self.assertEqual((player.research_queue, player.researching, player.beakers), ([0, 1, 3], 0, 25))
        queue_research(game, player, 3)
        self.assertEqual((player.research_queue, player.researching, player.beakers), ([3], 3, 0))

    def test_acquisition_prunes_queue_and_starts_next_but_completion_waits(self):
        game, player = self.fixture()
        queue_research(game, player, 1)
        acquire_technology(game, player, 0)
        self.assertEqual((player.research_queue, player.researching), ([1], 1))
        queue_research(game, player, 3, append=True)
        player.beakers, player.turns_researched = 1000, 3
        self.assertEqual(advance_research(game, player), 1)
        self.assertEqual((player.research_queue, player.researching), ([3], None))
        self.assertTrue(start_queued_research(game, player))
        self.assertEqual(player.researching, 3)

    def test_shared_dependencies_appear_once_before_dependents(self):
        game, player = self.fixture()
        tech = game.scenario.rules.technologies[0]
        game.scenario.rules = replace(game.scenario.rules, technologies=(tech,
            replace(tech, prerequisites=(0,)), replace(tech, prerequisites=(0,)),
            replace(tech, prerequisites=(1, 2))))
        path = research_path(game, player, 3)
        self.assertEqual(len(path), 4)
        self.assertEqual((path[0], path[-1]), (0, 3))
        player.known_technologies.add(0)
        self.assertNotIn(0, research_path(game, player, 3))

    def test_bad_prerequisites_reject_queue_without_mutation(self):
        game, player = self.fixture()
        queue_research(game, player, 3)
        player.beakers = 19
        techs = list(game.scenario.rules.technologies)
        techs[0] = replace(techs[0], prerequisites=(1,))
        game.scenario.rules = replace(game.scenario.rules, technologies=tuple(techs))
        with self.assertRaisesRegex(ValueError, 'Cyclic'):
            queue_research(game, player, 1)
        self.assertEqual((player.research_queue, player.researching, player.beakers), ([3], 3, 19))
        techs[0] = replace(techs[0], prerequisites=(999,))
        game.scenario.rules = replace(game.scenario.rules, technologies=tuple(techs))
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            queue_research(game, player, 0)

    def test_discovery_bonus_is_unique_and_unrelated_progress_survives(self):
        game, player = self.fixture()
        techs = list(game.scenario.rules.technologies)
        techs[0] = replace(techs[0], effects=TechnologyEffect.FIRST_DISCOVERY_BONUS)
        game.scenario.rules = replace(game.scenario.rules, technologies=tuple(techs))
        for other in game.players:
            other.known_technologies.discard(0)
        select_research(game, player, 3)
        player.beakers = 20
        self.assertTrue(acquire_technology(game, player, 0))
        self.assertEqual((player.free_technologies, player.beakers, player.researching), (1, 20, 3))
        self.assertFalse(acquire_technology(game, player, 0))
        acquire_technology(game, game.players[1], 0)
        self.assertEqual(game.players[1].free_technologies, 0)
        self.assertTrue(claim_free_technology(game, player, 3))
        self.assertEqual((player.free_technologies, player.beakers, player.researching), (0, 0, None))

    def test_research_completion_minimum_maximum_and_no_income(self):
        game, player = self.fixture()
        select_research(game, player, 0)
        player.beakers = 1000
        for _ in range(3):
            self.assertIsNone(advance_research(game, player))
        self.assertEqual(advance_research(game, player), 0)
        self.assertIn(0, player.known_technologies)
        self.assertEqual((player.beakers, player.turns_researched, player.researching), (0, 0, None))
        select_research(game, player, 1)
        player.turns_researched = 49
        game.scenario.world_size = replace(game.scenario.world_size, tech_rate=100000)
        player.science_rate = 0
        self.assertIsNone(advance_research(game, player))
        player.science_rate = 5
        self.assertEqual(advance_research(game, player), 1)

    def test_era_requires_all_mandatory_technologies(self):
        game, player = self.fixture()
        eras = game.scenario.scenario.sections.get('ERAS', game.scenario.defaults.sections.get('ERAS', []))
        game.scenario.scenario.sections['ERAS'] = eras[:1] * 2
        techs = list(game.scenario.rules.technologies)
        techs[3] = replace(techs[3], effects=TechnologyEffect.OPTIONAL_FOR_ERA)
        game.scenario.rules = replace(game.scenario.rules, technologies=tuple(techs))
        acquire_technology(game, player, 0)
        self.assertEqual(player.era, 0)
        acquire_technology(game, player, 1)
        self.assertEqual(player.era, 1)

    def test_road_technology_updates_map_and_visible_snapshot(self):
        from openciv3.rules import WorkerJob
        from openciv3.world import Overlay
        game, player = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            worker_jobs=(WorkerJob('Rail', '', 1, 0, (), 'BuildRailroad'),))
        city = (10, 10)
        overlays = {city: Overlay.ROAD, (12, 10): Overlay.RAILROAD}
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=overlays[(tile.x, tile.y)]) if (tile.x, tile.y) in overlays else tile
            for tile in game.world.tiles))
        rival = next(knowledge for owner, knowledge in game.visibility.items() if owner not in (0, player.civilization))
        rival.reveal(game.world, {city})
        rival.visible.discard(city)

        acquire_technology(game, player, 0)
        self.assertTrue(game.world.tile_at(*city).overlays & Overlay.RAILROAD)
        self.assertTrue(game.visibility[player.civilization].known_overlays[city] & Overlay.RAILROAD)
        self.assertEqual(rival.known_overlays[city], Overlay.ROAD)
        self.assertIs(game.scenario.world, game.world)

    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        player = game.players[game.human_player]
        tech = Technology('First', '', 10, 0, 0, 0, 0, (), TechnologyEffect(0), 0)
        game.scenario.rules = replace(game.scenario.rules, technologies=(tech,
            replace(tech, name='Second', prerequisites=(0,)), replace(tech, name='Future', era=1),
            replace(tech, name='Cheap', cost=5)), global_rules=(replace(game.scenario.rules.global_rules[0],
            minimum_research_time=4, maximum_research_time=50),))
        player.era = 0
        player.known_technologies.clear()
        game.diplomacy.relationships.clear()
        return game, player

    def test_eligibility_prerequisites_era_and_cost_order(self):
        game, player = self.fixture()
        self.assertEqual(available_technologies(game, player), [3, 0])
        player.known_technologies.add(0)
        self.assertEqual(available_technologies(game, player), [3, 1])
        player.era = 1
        self.assertEqual(available_technologies(game, player), [3, 1, 2])

    def test_selection_resets_progress_and_rejects_locked_target(self):
        game, player = self.fixture()
        select_research(game, player, 0)
        player.beakers, player.turns_researched = 30, 5
        with self.assertRaises(ValueError):
            select_research(game, player, 1)
        self.assertEqual((player.researching, player.beakers, player.turns_researched), (0, 30, 5))
        select_research(game, player, 3)
        self.assertEqual((player.researching, player.beakers, player.turns_researched), (3, 0, 0))
        select_research(game, player, None)
        self.assertIsNone(player.researching)

    def test_cost_contact_discount_progress_and_difficulty(self):
        game, player = self.fixture()
        self.assertEqual(remaining_research_cost(game, player, 0), 100)
        other = game.players[1]
        other.known_technologies.add(0)
        self.assertEqual(remaining_research_cost(game, player, 0), 100)
        game.diplomacy.relationships[player.civilization, 1] = Relationship()
        self.assertEqual(remaining_research_cost(game, player, 0), 71)
        select_research(game, player, 0)
        player.beakers = 20
        self.assertEqual(remaining_research_cost(game, player, 0), 51)
        self.assertEqual(remaining_research_cost(game, player, 3), 50)
        player.beakers = 200
        self.assertEqual(remaining_research_cost(game, player, 0), 0)
        game.diplomacy.relationships.clear()
        player.beakers = 0
        player.human = False
        game.scenario.difficulties = (replace(game.scenario.difficulties[0], ai_cost_factor=5),)
        self.assertEqual(remaining_research_cost(game, player, 0), 200)

    def test_estimate_respects_minimum_maximum_and_zero_income(self):
        game, player = self.fixture()
        select_research(game, player, 0)
        player.beakers = 100
        self.assertEqual(estimate_research_turns(game, player, 0), 4)
        player.turns_researched = 3
        self.assertEqual(estimate_research_turns(game, player, 0), 1)
        player.beakers = 0
        game.scenario.world_size = replace(game.scenario.world_size, tech_rate=100000)
        self.assertEqual(estimate_research_turns(game, player, 0), 47)
        player.science_rate = 0
        self.assertIsNone(estimate_research_turns(game, player, 0))
