from dataclasses import replace
from random import Random
import unittest

from openciv3.trading import TradeOffer, TradeDeal, execute_deal, proposal_values, propose_technology_trade, suggest_terms, tradable_technologies
from openciv3.deal_lifecycle import expire_deals
from openciv3.rules import TechnologyEffect
from openciv3.diplomacy_actions import establish_contact, declare_war
from openciv3.player_economy import player_commerce
from openciv3.research import remaining_research_cost
import test_research


class TradingTests(unittest.TestCase):
    def fixture(self):
        game,left=test_research.ResearchTests().fixture()
        right=game.players[1]
        right.included=True
        left.gold=right.gold=10000
        left.known_technologies={0}
        right.known_technologies={3}
        establish_contact(game,left.civilization,right.civilization)
        return game,left,right

    def add_foreign_capital(self, game, right):
        capital = game.cities[0]
        city_id = game.allocate_city_id()
        resident = replace(capital.residents[0], nationality=right.civilization, city=city_id, tile_worked=None)
        game.cities.append(replace(capital, id=city_id, owner=right.civilization, x=capital.x + 4,
                                   residents=[resident], buildings=[], culture={right.civilization: 0}))

    def test_quote_for_technology_combines_gold_and_barter_without_spending(self):
        game, buyer, seller = self.fixture()
        rules = game.scenario.rules
        techs = list(rules.technologies)
        techs[0] = replace(techs[0], cost=10)
        techs[3] = replace(techs[3], cost=40)
        game.scenario.rules = replace(rules, technologies=tuple(techs))
        price = remaining_research_cost(game, buyer, 3)
        barter_value = remaining_research_cost(game, seller, 0)
        deal = TradeDeal(buyer.civilization, seller.civilization, TradeOffer(), TradeOffer(technologies=(3,)))

        buyer.gold = price
        self.assertEqual(suggest_terms(game, deal).gives, TradeOffer(gold=price))
        self.assertEqual(buyer.gold, price)

        buyer.gold = price - barter_value
        quote = suggest_terms(game, deal)
        self.assertEqual(quote.gives, TradeOffer(gold=buyer.gold, technologies=(0,)))
        self.assertEqual(proposal_values(game, quote), (price, price))
        self.assertEqual(buyer.gold, price - barter_value)

        buyer.gold -= 1
        with self.assertRaisesRegex(ValueError, 'would not cover'):
            suggest_terms(game, deal)

    def test_values_include_player_specific_research_progress(self):
        game,left,right=self.fixture()
        offer=TradeOffer(7,(3,))
        before=offer.value_for(game,left.civilization)
        left.researching=3
        left.beakers=10
        self.assertEqual(offer.value_for(game,left.civilization),before-10)
        self.assertEqual(offer.value_for(game,right.civilization),7+remaining_research_cost(game,right,3))

    def test_agreed_trade_conserves_gold_and_grants_both_technologies(self):
        game,left,right=self.fixture()
        left.researching=3
        left.beakers=20
        deal=TradeDeal(left.civilization,right.civilization,TradeOffer(0,(0,)),TradeOffer(56,(3,)))
        execute_deal(game,deal)
        self.assertEqual((left.gold,right.gold),(10056,9944))
        self.assertTrue({0,3} <= left.known_technologies)
        self.assertTrue({0,3} <= right.known_technologies)
        self.assertIsNone(left.researching)
        self.assertEqual(left.beakers,0)

    def test_commercial_exchange_rejects_multiple_advances_or_a_large_imbalance(self):
        game, left, right = self.fixture()
        left.known_technologies.add(1)
        multiple = TradeDeal(left.civilization, right.civilization, TradeOffer(technologies=(0, 1)),
                             TradeOffer(technologies=(3,)))
        overpriced = replace(multiple, gives=TradeOffer(gold=500), receives=TradeOffer(technologies=(3,)))
        for deal, message in ((multiple, 'at most one technology'), (multiple.reversed(), 'at most one technology'),
                              (overpriced, 'too one-sided')):
            with self.subTest(deal=deal), self.assertRaisesRegex(ValueError, message):
                execute_deal(game, deal)
        self.assertEqual((left.gold, right.gold), (10000, 10000))
        self.assertEqual((left.known_technologies, right.known_technologies), ({0, 1}, {3}))

    def test_ai_prices_one_advance_per_side_and_only_the_gold_difference(self):
        game, buyer, seller = self.fixture()
        buyer.known_technologies = {0, 1}
        seller.known_technologies = {2, 3}
        deal = propose_technology_trade(game, seller.civilization, buyer.civilization)
        self.assertIsNotNone(deal)
        self.assertEqual(len(deal.gives.technologies), 1)
        self.assertEqual(len(deal.receives.technologies), 1)
        self.assertEqual(deal.gives.value_for(game, buyer.civilization), deal.receives.value_for(game, seller.civilization))
        self.assertFalse(deal.gives.gold and deal.receives.gold)

    def test_returned_gold_cannot_hide_a_lopsided_commercial_price(self):
        game, buyer, seller = self.fixture()
        self.add_foreign_capital(game, seller)
        price = remaining_research_cost(game, buyer, 3)
        self.assertEqual(price, 35)
        relationship = game.diplomacy.relationships[buyer.civilization, seller.civilization]
        prior_deals = tuple(relationship.deals)
        cases = (
            (TradeOffer(1500), TradeOffer(1000, (3,)), 500),
            (TradeOffer(55, gold_per_turn=2), TradeOffer(technologies=(3,), gold_per_turn=2), 55),
            (TradeOffer(95), TradeOffer(technologies=(3,), gold_per_turn=2), 55),
        )
        for gives, receives, net_gold in cases:
            deal = TradeDeal(buyer.civilization, seller.civilization, gives, receives)
            for draft, quote in ((deal, (net_gold, price)), (deal.reversed(), (price, net_gold))):
                with self.subTest(draft=draft):
                    self.assertEqual(proposal_values(game, draft), quote)
                    with self.assertRaisesRegex(ValueError, 'too one-sided'):
                        execute_deal(game, draft)
        self.assertEqual((buyer.gold, seller.gold), (10000, 10000))
        self.assertEqual((buyer.known_technologies, seller.known_technologies), ({0}, {3}))
        self.assertEqual(tuple(relationship.deals), prior_deals)

    def test_net_price_keeps_the_three_to_two_limit_and_gifts(self):
        game, buyer, seller = self.fixture()
        buyer.researching, buyer.beakers = 3, 1
        self.assertEqual(remaining_research_cost(game, buyer, 3), 34)
        deal = TradeDeal(buyer.civilization, seller.civilization, TradeOffer(1051), TradeOffer(1000, (3,)))
        with self.assertRaisesRegex(ValueError, 'too one-sided'):
            execute_deal(game, replace(deal, gives=TradeOffer(1052)))
        self.assertEqual(proposal_values(game, deal), (51, 34))
        execute_deal(game, deal)
        self.assertIn(3, buyer.known_technologies)
        self.assertEqual((buyer.gold, seller.gold), (9949, 10051))
        gift = replace(deal, gives=TradeOffer(500), receives=TradeOffer())
        execute_deal(game, gift)
        self.assertEqual((buyer.gold, seller.gold), (9449, 10551))

    def test_cash_for_installments_offsets_only_matching_payments(self):
        game, buyer, seller = self.fixture()
        self.add_foreign_capital(game, seller)
        deal = TradeDeal(buyer.civilization, seller.civilization,
                         TradeOffer(80, gold_per_turn=2), TradeOffer(20, gold_per_turn=3))
        self.assertEqual(proposal_values(game, deal), (60, 20))
        with self.assertRaisesRegex(ValueError, 'too one-sided'):
            execute_deal(game, deal)
        fair = replace(deal, gives=TradeOffer(40, gold_per_turn=2))
        self.assertEqual(proposal_values(game, fair), (20, 20))
        execute_deal(game, fair)
        self.assertEqual((buyer.gold, seller.gold), (9980, 10020))

    def test_invalid_and_stale_offers_do_not_mutate(self):
        for offer in (TradeOffer(-1),TradeOffer(10001),TradeOffer(1,(0,0)),TradeOffer(1,(999,)),TradeOffer(1,(2,))):
            game,left,right=self.fixture()
            before=(left.gold,right.gold,set(left.known_technologies),set(right.known_technologies))
            with self.assertRaises(ValueError):
                execute_deal(game,TradeDeal(left.civilization,right.civilization,offer,TradeOffer(5,(3,))))
            self.assertEqual((left.gold,right.gold,left.known_technologies,right.known_technologies),before)
        game,left,right=self.fixture()
        right.known_technologies.add(0)
        with self.assertRaisesRegex(ValueError,'already knows'):
            execute_deal(game,TradeDeal(left.civilization,right.civilization,TradeOffer(0,(0,)),TradeOffer()))

    def test_recurring_gold_reserves_income_and_leaves_current_treasury_intact(self):
        game, left, right = self.fixture()
        self.add_foreign_capital(game, right)
        right.tax_rate, right.science_rate, right.luxury_rate = 0, 10, 0
        offer = TradeOffer(gold_per_turn=3)
        self.assertEqual(offer.value_for(game, right.civilization), 60)
        execute_deal(game, TradeDeal(left.civilization, right.civilization, offer, TradeOffer()))
        self.assertEqual((left.gold, right.gold), (10000, 10000))
        self.assertEqual(player_commerce(game, left).to_other_civilizations, 3)
        self.assertEqual(player_commerce(game, right).from_other_civilizations, 3)
        deal = game.diplomacy.relationships[left.civilization, right.civilization].deals[-1]
        self.assertEqual(deal.duration, 20)
        with self.assertRaisesRegex(ValueError, 'Insufficient income'):
            execute_deal(game, TradeDeal(left.civilization, right.civilization, offer, TradeOffer()))
        with self.assertRaisesRegex(ValueError, 'Insufficient income'):
            execute_deal(game, TradeDeal(right.civilization, left.civilization, offer, TradeOffer()))

    def test_recurring_deals_use_scenario_duration_and_zero_is_rejected_before_execution(self):
        game, left, right = self.fixture()
        rules = game.scenario.rules
        custom = replace(rules.global_rules[0], default_deal_duration=7)
        game.scenario.rules = replace(rules, global_rules=(custom,))
        deal = TradeDeal(left.civilization, right.civilization, TradeOffer(gold_per_turn=1), TradeOffer())
        self.assertEqual(proposal_values(game, deal), (7, 0))
        execute_deal(game, deal)
        relation = game.diplomacy.relationships[left.civilization, right.civilization]
        self.assertEqual(relation.deals[-1].duration, 7)
        game.turn += 7
        expire_deals(game, left.civilization)
        self.assertEqual(player_commerce(game, right).from_other_civilizations, 0)

        game.scenario.rules = replace(rules, global_rules=(replace(custom, default_deal_duration=0),))
        before = tuple(relation.deals)
        with self.assertRaisesRegex(ValueError, 'Recurring trade agreements are disabled'):
            execute_deal(game, deal)
        self.assertEqual(tuple(relation.deals), before)

    def test_right_of_passage_requires_technology_and_expires_for_both_players(self):
        game, left, right = self.fixture()
        lhs, rhs = left.civilization, right.civilization
        deal = TradeDeal(lhs, rhs, TradeOffer(), TradeOffer(), right_of_passage=True)
        with self.assertRaisesRegex(ValueError, 'enabling technology'):
            execute_deal(game, deal)
        rules = game.scenario.rules
        tech = replace(rules.technologies[0], effects=TechnologyEffect.RIGHT_OF_PASSAGE)
        game.scenario.rules = replace(rules, technologies=(tech, *rules.technologies[1:]))
        self.assertEqual(proposal_values(game, deal), (0, 0))
        execute_deal(game, deal)
        self.assertIn(rhs, game.diplomacy.passage_grants(lhs))
        self.assertIn(lhs, game.diplomacy.passage_grants(rhs))
        with self.assertRaisesRegex(ValueError, 'existing grant'):
            execute_deal(game, deal)
        game.turn += 20
        expire_deals(game, lhs)
        self.assertNotIn(rhs, game.diplomacy.passage_grants(lhs))
        self.assertNotIn(lhs, game.diplomacy.passage_grants(rhs))

    def test_embargo_requires_enabled_technology_and_shared_contact_then_expires(self):
        game, left, right = self.fixture()
        lhs, rhs = left.civilization, right.civilization
        target = 3
        game.players[target].included = True
        offer = TradeDeal(lhs, rhs, TradeOffer(), TradeOffer(), embargo_target=target)
        establish_contact(game, lhs, target)
        establish_contact(game, rhs, target)
        with self.assertRaisesRegex(ValueError, 'enabling technology'):
            execute_deal(game, offer)

        rules = game.scenario.rules
        tech = replace(rules.technologies[0], effects=TechnologyEffect.TRADE_EMBARGOES)
        game.scenario.rules = replace(rules, technologies=(tech, *rules.technologies[1:]))
        right.contacts.remove(target)
        with self.assertRaisesRegex(ValueError, 'known eligible'):
            execute_deal(game, offer)
        right.contacts.add(target)
        self.assertEqual(proposal_values(game, offer), (0, 0))
        execute_deal(game, offer)
        network_pairs = game.diplomacy.active_trade_embargoes(game.turn)
        self.assertEqual(network_pairs, {tuple(sorted((signer, target))) for signer in (lhs, rhs)})
        with self.assertRaisesRegex(ValueError, 'known eligible'):
            execute_deal(game, offer)
        game.turn += 20
        membership = game.diplomacy.membership
        game.diplomacy.membership = {**membership, lhs: 1, rhs: 1}
        self.assertEqual(expire_deals(game, lhs), ())
        self.assertEqual(game.diplomacy.active_trade_embargoes(game.turn), network_pairs)
        with self.assertRaisesRegex(ValueError, 'known eligible'):
            execute_deal(game, offer)
        game.diplomacy.membership = membership
        expire_deals(game, lhs)
        self.assertFalse(game.diplomacy.active_trade_embargoes(game.turn))
        self.assertEqual(proposal_values(game, offer), (0, 0))

    def test_nontradable_technologies_are_hidden_and_rejected(self):
        game, left, right = self.fixture()
        rules = game.scenario.rules
        technologies = tuple(replace(tech, effects=tech.effects | TechnologyEffect.CANNOT_TRADE)
                             for tech in rules.technologies)
        game.scenario.rules = replace(rules, technologies=technologies)
        giver, recipient = left.civilization, right.civilization
        self.assertEqual(tradable_technologies(game, giver, recipient), set())
        self.assertIsNone(propose_technology_trade(game, giver, recipient))
        with self.assertRaisesRegex(ValueError, 'cannot be traded'):
            execute_deal(game, TradeDeal(giver, recipient, TradeOffer(100, (0,)), TradeOffer()))
        self.assertEqual((left.gold, right.gold), (10000, 10000))
        self.assertEqual(right.known_technologies, {3})

    def test_peace_deal_and_locked_war_validation(self):
        game,left,right=self.fixture()
        declare_war(game,left.civilization,right.civilization,rng=Random(0))
        deal=TradeDeal(left.civilization,right.civilization,TradeOffer(5,peace=True),TradeOffer(peace=True))
        game.diplomacy.membership={left.civilization:1,right.civilization:2}
        game.diplomacy.locked_wars={(1,2)}
        with self.assertRaisesRegex(ValueError,'Locked'):
            execute_deal(game,deal)
        self.assertEqual(left.gold,10000)
        game.diplomacy.locked_wars.clear()
        execute_deal(game,deal)
        self.assertFalse(game.diplomacy.at_war(left.civilization,right.civilization))
        self.assertEqual(left.gold,9995)

    def test_proposal_is_read_only_and_not_pure_gold(self):
        game,left,right=self.fixture()
        game.scenario.difficulties=tuple(replace(d,ai_trade_rate=200) for d in game.scenario.difficulties)
        before=(left.gold,right.gold,set(left.known_technologies),set(right.known_technologies))
        deal=propose_technology_trade(game,left.civilization,right.civilization)
        self.assertIsNotNone(deal)
        self.assertTrue(deal.gives.technologies or deal.receives.technologies)
        self.assertFalse(deal.gives.gold and deal.receives.gold)
        self.assertEqual((left.gold,right.gold,left.known_technologies,right.known_technologies),before)
        execute_deal(game,deal)
        self.assertEqual(left.gold+right.gold,20000)

    def test_ai_does_not_negotiate_without_contact_or_during_war(self):
        game,left,right=self.fixture()
        game.diplomacy.relationships.clear()
        self.assertIsNone(propose_technology_trade(game,left.civilization,right.civilization))
        declare_war(game,left.civilization,right.civilization,rng=Random(0))
        self.assertIsNone(propose_technology_trade(game,left.civilization,right.civilization))

    def test_ai_can_spend_exact_treasury_on_technology_from_indebted_rival(self):
        game, left, right = self.fixture()
        left.known_technologies.clear()
        right.gold = -10
        price = remaining_research_cost(game, left, 3)
        left.gold = price
        game.scenario.difficulties = tuple(replace(level, ai_trade_rate=100) for level in game.scenario.difficulties)
        deal = propose_technology_trade(game, left.civilization, right.civilization)
        self.assertIsNotNone(deal)
        self.assertEqual((deal.gives, deal.receives), (TradeOffer(price), TradeOffer(technologies=(3,))))
        execute_deal(game, deal)
        self.assertEqual((left.gold, right.gold), (0, price - 10))
