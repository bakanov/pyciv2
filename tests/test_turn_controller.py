from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from openciv3.city_production import create_city_unit
from openciv3.turn_controller import TurnController, HumanTurn, CivilizationMoved, BarbariansMoved, RoundAdvanced
from civ3_ai.civilization_ai import AITradePause
from openciv3.diplomacy_actions import WarDeclaration
from civ3_ai.strategic_ai import StrategyUpdate
import test_turn_phases
import test_ai_trading


class TurnControllerTests(unittest.TestCase):
    def fixture(self):
        game,city=test_turn_phases.TurnPhaseTests().fixture()
        for player in game.players:
            player.turns_until_priority_reevaluation=10
        return game,TurnController(game,Random(0))

    def test_human_event_is_idempotent_and_end_is_guarded(self):
        game,controller=self.fixture()
        first=controller.advance()
        self.assertIsInstance(first,HumanTurn)
        self.assertIs(controller.advance(),first)
        self.assertFalse(game.players[game.human_player].has_played_current_turn)
        with self.assertRaisesRegex(ValueError,'matching'):
            controller.end_human_turn(turn=1)
        controller.end_human_turn(turn=0)
        with self.assertRaisesRegex(ValueError,'matching'):
            controller.end_human_turn(turn=0)

    def test_ai_turn_reports_only_a_new_war_declaration(self):
        game, controller = self.fixture()
        opponent = next(player for player in game.players if player.included
                        and not player.human and not player.barbarian and not player.skip_first_turn)
        owner = opponent.civilization
        declaration = WarDeclaration(owner, game.human_player, False, False, 5)
        update = StrategyUpdate(('war',), (('war', 1000.0),), declaration)
        controller.advance()
        controller.end_human_turn(turn=game.turn)
        with patch('civ3_ai.civilization_ai.reevaluate_priorities_state', return_value=(game, opponent, update)):
            first = controller.advance()
        self.assertIsInstance(first, CivilizationMoved)
        self.assertEqual(first.declaration, declaration)
        opponent.has_played_current_turn = False
        with patch('civ3_ai.civilization_ai.reevaluate_priorities_state', return_value=(game, opponent, None)):
            following = controller.advance()
        self.assertIsInstance(following, CivilizationMoved)
        self.assertIsNone(following.declaration)

    def test_player_order_round_and_next_human_turn(self):
        game,controller=self.fixture()
        self.assertIsInstance(controller.advance(),HumanTurn)
        controller.end_human_turn(turn=0)
        owners=[]
        for _ in range(len(game.players)+2):
            event=controller.advance()
            if isinstance(event,CivilizationMoved): owners.append(event.owner)
            if isinstance(event,RoundAdvanced): break
        self.assertIsInstance(event,RoundAdvanced)
        self.assertEqual(owners,[p.civilization for p in game.players if p.included and not p.human and not p.barbarian and not p.defeated])
        self.assertEqual(game.turn,1)
        self.assertIsInstance(controller.advance(),HumanTurn)
        with self.assertRaisesRegex(ValueError,'matching'):
            controller.end_human_turn(turn=0)
        game.validate()

    def test_barbarians_follow_civilizations_after_first_round(self):
        game,controller=self.fixture()
        game.turn=1
        for player in game.players: player.has_played_current_turn=False
        controller.advance(); controller.end_human_turn(turn=1)
        events=[]
        for _ in range(len(game.players)+2):
            event=controller.advance(); events.append(event)
            if isinstance(event,RoundAdvanced): break
        self.assertIsInstance(events[-2],BarbariansMoved)
        self.assertIsInstance(events[-1],RoundAdvanced)

    def test_defeated_human_still_gets_control(self):
        game,controller=self.fixture()
        game.players[game.human_player].defeated=True
        event=controller.advance()
        self.assertIsInstance(event,HumanTurn)
        self.assertTrue(event.defeated)

    def test_human_trade_pause_resumes_same_ai_phase(self):
        game,human,player,ai=test_ai_trading.AITradingTests().fixture()
        for p in game.players: p.skip_first_turn=False
        controller=TurnController(game,test_ai_trading.TradeRoll(),ai)
        self.assertIsInstance(controller.advance(),HumanTurn)
        controller.end_human_turn(turn=game.turn)
        paused=controller.advance()
        self.assertIsInstance(paused,AITradePause)
        self.assertIs(controller.advance(),paused)
        self.assertFalse(player.has_played_current_turn)
        self.assertEqual(game.turn,0)
        event=controller.respond_to_trade(accept=False)
        self.assertIsInstance(event,CivilizationMoved)
        self.assertEqual(event.owner,player.civilization)
        self.assertTrue(player.has_played_current_turn)
        with self.assertRaisesRegex(ValueError,'No human trade'):
            controller.respond_to_trade(accept=True)

    def test_observer_resolves_trade_with_the_controlling_civilization(self):
        for rate, traded in ((12, False), (140, True)):
            with self.subTest(ai_trade_rate=rate):
                game, human, rival, ai = test_ai_trading.AITradingTests().fixture()
                game.scenario.difficulties = (replace(game.scenario.difficulties[0], ai_trade_rate=rate),)
                for player in game.players:
                    player.skip_first_turn = False
                rng = test_ai_trading.TradeRoll(99)
                controller = TurnController(game, rng, ai)
                self.assertIsInstance(controller.advance(), HumanTurn)
                game.observer_mode = True
                controller.autoplay_human_turn(turn=game.turn)
                self.assertTrue(human.has_played_current_turn)
                self.assertEqual(human.known_technologies, {0})
                rng.roll = 0
                event = controller.advance()
                self.assertIsInstance(event, CivilizationMoved)
                self.assertEqual(event.owner, rival.civilization)
                self.assertTrue(rival.has_played_current_turn)
                self.assertIsNone(ai.pending_trade)
                self.assertEqual(3 in human.known_technologies, traded)
                self.assertEqual(0 in rival.known_technologies, traded)
                self.assertTrue(human.human)

    def test_initial_human_skip_reaches_next_round_without_looping(self):
        game,controller=self.fixture()
        for player in game.players: player.skip_first_turn=True
        # Older turn-zero saves can still have full movement on a skipped unit.
        unit = create_city_unit(game, game.cities[0], 0)
        unit.hit_points = 1
        self.assertIsInstance(controller.advance(),RoundAdvanced)
        self.assertEqual(unit.hit_points, 1)
        self.assertEqual(unit.movement_remaining, game.scenario.rules.units[unit.prototype].movement)
        self.assertEqual(unit.defensive_bombards_remaining, 1)
        event=controller.advance()
        self.assertIsInstance(event,HumanTurn)
        self.assertEqual(event.turn,1)
