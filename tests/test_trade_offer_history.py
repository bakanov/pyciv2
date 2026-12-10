"""Remember actual declined offers and silently resume the proposing civilization."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from civ3_ai.civilization_ai import AITradePause
from civ3_console.harbor_advice import advice_summary
from civ3_console.session import ConsoleSession
from openciv3.savegame import dumps, load, loads
from openciv3.trade_offer_history import TradeOfferHistory, trade_terms
from openciv3.trading import TradeDeal, TradeOffer
from openciv3.turn_controller import CivilizationMoved, HumanTurn

from harbor_shop_play import BOARD, advisor


class OfferHistoryTests(TestCase):
    def setUp(self):
        self.controller = load(BOARD)
        self.game = self.controller.game
        self.human = self.game.human_player
        self.first, self.second, *_ = (p.civilization for p in self.game.players
                                       if p.included and not p.human and not p.barbarian)
        self.technology = next(i for i, t in enumerate(self.game.scenario.rules.technologies) if t.name == 'Writing')

    def deal(self, proposer, price=100, *, sell=False):
        technology = TradeOffer(technologies=(self.technology,))
        payment = TradeOffer(gold=price)
        return TradeDeal(proposer, self.human, payment if sell else technology, technology if sell else payment)

    def propose(self, offer, turn, *, agree_first=False):
        game, controller = self.game, self.controller
        game.turn = turn
        controller._human_turn = None
        for player in game.players:
            player.has_played_current_turn = player.civilization != offer.proposer
            player.skip_first_turn = False
        player = game.players[offer.proposer]
        def finish(game, owner, rng, **kwargs):
            game.players[owner].has_played_current_turn = True
            controller.ai.last_game = game
            return ()
        with (patch.object(controller.rng, 'randrange', return_value=0),
              patch.object(controller.ai, 'evaluate_strategy', return_value=(game, player, None)),
              patch.object(controller.ai, '_finish_turn', side_effect=finish),
              patch('civ3_ai.civilization_ai.propose_technology_trade',
                    side_effect=lambda state, owner, other: offer if other == self.human else None),
              patch('civ3_ai.civilization_ai.propose_resource_trade', return_value=None)):
            result = controller.advance()
            if isinstance(result, AITradePause):
                if agree_first:
                    with patch('civ3_ai.civilization_ai.execute_deal_state', return_value=game):
                        controller.agree_to_trade()
                controller.respond_to_trade(accept=False)
        return result

    def test_silently_refuses_same_offer_from_either_nation_for_15_turns(self):
        self.assertIsInstance(self.propose(self.deal(self.first), 3), AITradePause)
        self.assertIsInstance(self.propose(self.deal(self.first), 4), CivilizationMoved)
        self.assertIsInstance(self.propose(self.deal(self.second, 124), 17), CivilizationMoved)
        self.assertIsNone(self.controller.ai.pending_trade)
        self.assertEqual(len(self.controller.offer_history.declined), 1)
        self.assertEqual(advice_summary(self.game)['unread'], 0)
        self.game.players[self.human].has_played_current_turn = False
        self.controller._human_turn = HumanTurn(self.human, self.game.turn, False)
        self.controller = loads(dumps(self.controller))
        self.game = self.controller.game
        rows = advisor(ConsoleSession(self.controller), page='advice')['rows']
        self.assertEqual(len(rows), 2)
        self.assertTrue(all('Automatically declined' in row['label'] and 'Writing' in row['label']
                            and not row['unread'] and row['kind'] == 'automatic_decline' for row in rows))
        self.assertIn(self.game.scenario.civilizations[self.second].name, rows[0]['label'])
        self.assertIsInstance(self.propose(self.deal(self.second), 17), CivilizationMoved)
        self.assertIsInstance(self.propose(self.deal(self.first), 18), AITradePause)

    def test_material_changes_and_payment_equivalents_are_directional(self):
        game, history = self.game, TradeOfferHistory()
        purchase = self.deal(self.first)
        history.decline(7, trade_terms(game, purchase))
        self.assertTrue(history.suppresses(8, trade_terms(game, self.deal(self.second, 76))))
        self.assertFalse(history.suppresses(8, trade_terms(game, self.deal(self.second, 75))))
        self.assertFalse(history.suppresses(8, trade_terms(game, self.deal(self.first, 125))))
        term = game.scenario.rules.deal_duration
        installments = replace(purchase, receives=TradeOffer(gold=100 - 3 * term, gold_per_turn=3))
        self.assertTrue(history.suppresses(8, trade_terms(game, installments)))
        barter = replace(purchase, receives=TradeOffer(technologies=(self.technology + 1,)))
        with patch('openciv3.trading.remaining_research_cost', return_value=100):
            self.assertTrue(history.suppresses(8, trade_terms(game, barter)))
        self.assertFalse(history.suppresses(8, trade_terms(game, self.deal(self.first, sell=True))))
        history.decline(8, trade_terms(game, self.deal(self.first, sell=True)))
        self.assertTrue(history.suppresses(9, trade_terms(game, self.deal(self.second, 124, sell=True))))
        self.assertFalse(history.suppresses(9, trade_terms(game, self.deal(self.second, 125, sell=True))))

    def test_distinct_bilateral_treaties_are_separate_offers(self):
        history = TradeOfferHistory()
        treaty = TradeDeal(self.first, self.human, TradeOffer(), TradeOffer(), right_of_passage=True)
        history.decline(7, trade_terms(self.game, treaty))
        self.assertTrue(history.suppresses(8, trade_terms(self.game, treaty)))
        self.assertFalse(history.suppresses(8, trade_terms(self.game, replace(treaty, proposer=self.second))))

    def test_finishing_an_accepted_negotiation_is_not_a_rejection(self):
        self.assertIsInstance(self.propose(self.deal(self.first), 3, agree_first=True), AITradePause)
        self.assertEqual(self.controller.offer_history.declined, [])
        self.assertIsInstance(self.propose(self.deal(self.second), 4), AITradePause)
