from dataclasses import replace
from random import Random
import unittest
from openciv3.government_transition import available_governments, anarchy_duration
import test_player_economy


class GovernmentTransitionTests(unittest.TestCase):
    def fixture(self):
        game, player = test_player_economy.PlayerEconomyTests().fixture()
        source = game.scenario.rules.governments[0]
        game.scenario.rules = replace(game.scenario.rules, governments=(
            replace(source, transition_type=False, prerequisite=-1),
            replace(source, transition_type=True, corruption=4),
            replace(source, transition_type=False, prerequisite=999)))
        civilizations = list(game.scenario.civilizations)
        civilizations[player.civilization] = replace(civilizations[player.civilization], traits=())
        game.scenario.civilizations = tuple(civilizations)
        return game, player

    def test_eligibility_excludes_anarchy_and_unknown_technology(self):
        game, player = self.fixture()
        self.assertEqual(available_governments(game, player.civilization), (0,))
        player.known_technologies.add(999)
        self.assertEqual(available_governments(game, player.civilization), (0, 2))

    def test_religious_returns_two_without_rng_or_ai_cap(self):
        game, player = self.fixture()
        civilizations = list(game.scenario.civilizations)
        civilizations[player.civilization] = replace(civilizations[player.civilization], traits=('Religious',))
        game.scenario.civilizations = tuple(civilizations)
        player.human = False
        game.scenario.difficulties = tuple(replace(d, max_ai_anarchy_turns=1) for d in game.scenario.difficulties)
        rng = Random(4)
        before = rng.getstate()
        self.assertEqual(anarchy_duration(game, player.civilization, rng=rng), 2)
        self.assertEqual(rng.getstate(), before)

    def test_draws_city_factor_cap_and_no_government_mutation(self):
        game, player = self.fixture()
        game.scenario.world_size = replace(game.scenario.world_size, optimal_cities=1)
        game.scenario.difficulties = tuple(replace(d, optimal_cities_percent=100, max_ai_anarchy_turns=1) for d in game.scenario.difficulties)
        expected_rng = Random(8)
        expected = 2 + expected_rng.randrange(3) + expected_rng.randrange(3) + 3
        rng = Random(8)
        before = player.government
        self.assertEqual(anarchy_duration(game, player.civilization, rng=rng), expected)
        self.assertEqual(rng.getstate(), expected_rng.getstate())
        self.assertEqual(player.government, before)
        player.human = False
        self.assertEqual(anarchy_duration(game, player.civilization, rng=Random(8)), 1)
