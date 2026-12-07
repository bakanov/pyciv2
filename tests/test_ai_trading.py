from random import Random
from dataclasses import replace
import unittest

from civ3_ai.civilization_ai import CivilizationAI, AITradePause
from openciv3.trading import TradeOffer
import test_trading


class TradeRoll(Random):
    def __init__(self,roll=0):
        super().__init__(0)
        self.roll=roll
        self.calls=0

    def randrange(self,*args):
        self.calls+=1
        return self.roll


class AITradingTests(unittest.TestCase):
    def fixture(self):
        game,human,ai=test_trading.TradingTests().fixture()
        ai.turns_until_priority_reevaluation=10
        return game,human,ai,CivilizationAI()

    def test_human_offer_pauses_until_acceptance_and_resumes_once(self):
        game,human,player,ai=self.fixture()
        rng=TradeRoll()
        before=(human.gold,player.gold,set(human.known_technologies),set(player.known_technologies))
        result=ai.play_turn(game,player.civilization,rng=rng)
        self.assertIsInstance(result,AITradePause)
        self.assertIs(result,ai.pending_trade)
        self.assertFalse(player.has_played_current_turn)
        self.assertEqual((human.gold,player.gold,human.known_technologies,player.known_technologies),before)
        with self.assertRaisesRegex(ValueError,'pending trade'):
            ai.play_turn(game,player.civilization,rng=rng)
        with self.assertRaisesRegex(ValueError,'pending trade'):
            ai.play_movement(game,player.civilization,rng=rng)
        completed=ai.respond_to_trade(game,accept=True)
        self.assertIsInstance(completed,tuple)
        self.assertTrue(player.has_played_current_turn)
        self.assertIsNone(ai.pending_trade)
        self.assertTrue({0,3} <= human.known_technologies)
        self.assertTrue({0,3} <= player.known_technologies)
        self.assertEqual(player.turns_until_priority_reevaluation,9)
        self.assertEqual(rng.calls,1)
        with self.assertRaisesRegex(ValueError,'No human'):
            ai.respond_to_trade(game,accept=True)

    def test_rejection_continues_without_exchange(self):
        game,human,player,ai=self.fixture()
        ai.play_turn(game,player.civilization,rng=TradeRoll())
        ai.respond_to_trade(game,accept=False)
        self.assertEqual((human.gold,player.gold),(10000,10000))
        self.assertEqual(human.known_technologies,{0})
        self.assertEqual(player.known_technologies,{3})
        self.assertTrue(player.has_played_current_turn)

    def test_counteroffer_only_commits_accepted_terms_and_resumes_once(self):
        game, human, player, ai = self.fixture()
        rng = TradeRoll()
        paused = ai.play_turn(game, player.civilization, rng=rng)
        self.assertIsInstance(paused, AITradePause)
        counteroffer = replace(paused.offer.reversed(), gives=TradeOffer(gold=5), receives=TradeOffer(gold=6))
        with self.assertRaisesRegex(ValueError, 'does not match'):
            ai.agree_to_trade(game, counteroffer=counteroffer.reversed())
        with self.assertRaisesRegex(ValueError, 'value your offer at 5 gold and want 6 gold'):
            ai.agree_to_trade(game, counteroffer=counteroffer)
        self.assertIs(ai.pending_trade, paused)
        self.assertFalse(player.has_played_current_turn)
        self.assertEqual((human.gold, player.gold), (10000, 10000))
        counteroffer = replace(counteroffer, receives=TradeOffer(gold=2))
        with self.assertRaisesRegex(ValueError, 'too one-sided'):
            ai.agree_to_trade(game, counteroffer=counteroffer)
        counteroffer = replace(counteroffer, receives=TradeOffer(gold=4))
        game = ai.agree_to_trade(game, counteroffer=counteroffer)
        self.assertIs(ai.pending_trade, paused)
        self.assertFalse(player.has_played_current_turn)
        with self.assertRaisesRegex(ValueError, 'already been accepted'):
            ai.agree_to_trade(game, counteroffer=counteroffer)
        self.assertEqual((human.gold, player.gold), (9999, 10001))
        self.assertIsInstance(ai.respond_to_trade(game, accept=False), tuple)
        self.assertTrue(player.has_played_current_turn)
        self.assertIsNone(ai.pending_trade)
        self.assertEqual((human.gold, player.gold), (9999, 10001))
        self.assertEqual((human.known_technologies, player.known_technologies), ({0}, {3}))
        self.assertEqual(rng.calls, 1)

    def test_stale_offer_remains_rejectable_after_failed_acceptance(self):
        game,human,player,ai=self.fixture()
        paused=ai.play_turn(game,player.civilization,rng=TradeRoll())
        human.known_technologies.update(paused.offer.gives.technologies)
        with self.assertRaisesRegex(ValueError,'already knows'):
            ai.respond_to_trade(game,accept=True)
        self.assertIsNotNone(ai.pending_trade)
        self.assertFalse(player.has_played_current_turn)
        ai.respond_to_trade(game,accept=False)
        self.assertTrue(player.has_played_current_turn)

    def test_no_trade_when_roll_is_at_threshold(self):
        game,human,player,ai=self.fixture()
        self.assertIsInstance(ai.play_turn(game,player.civilization,rng=TradeRoll(25)),tuple)
        self.assertIsNone(ai.pending_trade)
        self.assertEqual(human.known_technologies,{0})

    def test_ai_recipient_executes_without_pause(self):
        game,human,player,ai=self.fixture()
        human.human=False
        game.scenario.difficulties=tuple(replace(d,ai_trade_rate=200) for d in game.scenario.difficulties)
        result=ai.play_turn(game,player.civilization,rng=TradeRoll())
        self.assertIsInstance(result,tuple)
        self.assertTrue({0,3} <= human.known_technologies)
        self.assertTrue({0,3} <= player.known_technologies)
        self.assertIsNone(ai.pending_trade)

    def test_response_from_different_turn_is_rejected(self):
        game,human,player,ai=self.fixture()
        ai.play_turn(game,player.civilization,rng=TradeRoll())
        game.turn+=1
        with self.assertRaisesRegex(ValueError,'different game or turn'):
            ai.respond_to_trade(game,accept=True)
        self.assertIsNotNone(ai.pending_trade)
