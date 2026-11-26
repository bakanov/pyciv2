from dataclasses import replace
from random import Random
import unittest

from civ3_ai.strategic_ai import reevaluate_priorities,rank_priorities,military_strength,opponent_scores
from openciv3.diplomacy import Relationship
from civ3_ai.civilization_ai import CivilizationAI
import test_combat_ai


class StrategicAITests(unittest.TestCase):
    def fixture(self):
        game,unit,enemy = test_combat_ai.CombatAITests().fixture()
        player=game.players[unit.owner]
        return game,unit,enemy,player

    def test_early_expansion_priority_and_reevaluation_timer(self):
        game,unit,enemy,player=self.fixture()
        unit.fortified=True
        result=reevaluate_priorities(game,player,rng=Random(0))
        self.assertEqual(dict(result.weights)['expansion'],1000)
        self.assertEqual(dict(result.weights)['war'],0)
        self.assertEqual(set(player.strategic_priorities),{'war','exploration','expansion'})
        self.assertFalse(unit.fortified)
        timer=player.turns_until_priority_reevaluation
        self.assertTrue(15<=timer<=24)
        unit.fortified=True
        self.assertIsNone(reevaluate_priorities(game,player,rng=Random(0)))
        self.assertEqual(player.turns_until_priority_reevaluation,timer-1)
        self.assertTrue(unit.fortified)

    def test_existing_war_gets_high_priority_with_two_cities(self):
        game,unit,enemy,player=self.fixture()
        game.cities.append(replace(game.cities[0],id=1,x=16))
        result=reevaluate_priorities(game,player,rng=Random(0))
        self.assertEqual(dict(result.weights)['war'],1000)
        self.assertIsNone(result.declaration)

    def test_military_strength_uses_maximum_not_current_hp(self):
        game,unit,enemy,player=self.fixture()
        before=military_strength(game,unit.owner)
        unit.hit_points=1
        self.assertEqual(military_strength(game,unit.owner),before)
        self.assertEqual(military_strength(game,0),4)

    def test_expansion_pressure_can_declare_war(self):
        game,unit,enemy,player=self.fixture()
        game.cities.extend((replace(game.cities[0],id=1,x=16),replace(game.cities[0],id=2,owner=enemy.owner,y=14)))
        game.visibility[unit.owner].known.clear()
        game.diplomacy.relationships.clear()
        governments=list(game.scenario.rules.governments)
        governments[player.government]=replace(governments[player.government],free_units=0,free_units_per_town=0,
            free_units_per_city=0,free_units_per_metropolis=0,unit_cost=1)
        game.scenario.rules=replace(game.scenario.rules,governments=tuple(governments))
        game.scenario.difficulties=tuple(replace(d,additional_free_support=0,support_per_settlement=0) for d in game.scenario.difficulties)
        result=reevaluate_priorities(game,player,rng=Random(0))
        self.assertIsNotNone(result.declaration)
        self.assertTrue(game.diplomacy.at_war(unit.owner,enemy.owner))

    def test_defeated_and_locked_allies_excluded(self):
        game,unit,enemy,player=self.fixture()
        game.players[enemy.owner].defeated=True
        self.assertNotIn(enemy.owner,opponent_scores(game,unit.owner))
        game.players[enemy.owner].defeated=False
        # Existing diplomacy tests establish the alliance representation.
        game.diplomacy.membership[unit.owner]=1
        game.diplomacy.membership[enemy.owner]=1
        self.assertNotIn(enemy.owner,opponent_scores(game,unit.owner))

    def test_zero_and_negative_weights_remain_unique(self):
        result=rank_priorities((('expansion',0),('exploration',-100),('war',0)),Random(0))
        self.assertEqual(len(result),3)
        self.assertEqual(len(set(result)),3)
