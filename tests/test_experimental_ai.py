from dataclasses import replace
import json
from random import Random
from unittest import TestCase

from civ3_ai.diplomacy_planner import PASSAGE, PEACE, Goal, solve_goal
from civ3_ai.experimental_ai import enable_experimental_ai, finalists
from civ3_ai.league_ai import LeagueCivilizationAI
from civ3_ai.league_policy import LeaguePolicy, ROLES
from civ3_console.experimental_treaties import quote_treaty, sign_treaty, treaty_options
from civ3_console.session import ConsoleSession
from openciv3.deal_lifecycle import expire_deals
from openciv3.diplomacy_actions import declare_war, establish_contact
from openciv3.diplomacy_loans import settle_loans
from openciv3.extended_deals import ExtendedDeal, execute_extended_deal
from openciv3.savegame import EXPERIMENTAL_VERSION, VERSION, dumps, loads
from openciv3.turn_controller import HumanTurn

import test_turn_controller
import test_combat


class ExperimentalAITests(TestCase):
    def fixture(self):
        game, controller = test_turn_controller.TurnControllerTests().fixture()
        self.assertIsInstance(controller.advance(), HumanTurn)
        owner = game.human_player
        other = next(player.civilization for player in game.players
                     if player.included and not player.barbarian and player.civilization != owner)
        establish_contact(game, owner, other)
        return ConsoleSession(controller), owner, other

    def test_mode_preserves_standard_save_format_and_loads_finalists(self):
        session, owner, other = self.fixture()
        stock = dumps(session.controller)
        envelope = json.loads(stock)
        self.assertEqual(envelope['version'], VERSION)
        diplomacy = envelope['snapshot']['fields']['game']['fields']['diplomacy']['fields']
        self.assertNotIn('experimental', diplomacy)
        self.assertEqual(json.loads(dumps(loads(stock))), envelope)

        enable_experimental_ai(session.controller)
        ai = session.controller.ai
        self.assertIsInstance(ai, LeagueCivilizationAI)
        self.assertEqual(len(finalists()), 100)
        self.assertEqual(len(ai.policies[other].weights), 52)
        self.assertNotIn(owner, ai.policies)
        raw = dumps(session.controller)
        self.assertEqual(json.loads(raw)['version'], EXPERIMENTAL_VERSION)
        with self.assertRaisesRegex(ValueError, 'Experimental AI mode'):
            loads(raw)
        restored = loads(raw, allow_experimental=True)
        enable_experimental_ai(restored)
        self.assertEqual(restored.ai.policies[other], ai.policies[other])

    def test_existing_save_repairs_missing_contact_between_scenario_allies(self):
        session, owner, other = self.fixture()
        game = session.game
        game.diplomacy.membership.update({owner: 1, other: 1})
        game.players[owner].contacts.remove(other)
        game.players[other].contacts.remove(owner)
        del game.diplomacy.relationships[owner, other]
        del game.diplomacy.relationships[other, owner]
        restored = loads(dumps(session.controller)).game
        self.assertIn(other, restored.players[owner].contacts)
        self.assertIn(owner, restored.players[other].contacts)
        self.assertTrue(restored.diplomacy.relationships[owner, other].mutual_protection)
        self.assertTrue(restored.diplomacy.relationships[other, owner].mutual_protection)

    def test_loan_quote_requires_consent_and_persists_installments(self):
        session, owner, other = self.fixture()
        enable_experimental_ai(session.controller)
        ai = session.controller.ai
        weights = [0.0] * 52
        weights[4 * ROLES.index('loan_response')] = 7.0
        ai.policies[other] = LeaguePolicy(1, tuple(weights))
        game = session.game
        game.players[owner].gold, game.players[other].gold = 10, 500
        options = treaty_options(session, game.scenario.civilizations[other].name)
        self.assertIn(['loan', 'Loan'], options['kinds'])
        request = {'kind': 'loan', 'partner': other, 'turn': game.turn, 'gold': 100, 'fee': 20,
                   'duration': 24, 'city': 0, 'target': 0}
        quote = quote_treaty(session, request)
        self.assertTrue(quote['accepted'])
        self.assertEqual(quote['repayment'], 155)
        self.assertEqual((game.players[owner].gold, game.players[other].gold), (10, 500))
        with self.assertRaisesRegex(ValueError, 'quoted terms changed'):
            sign_treaty(session, {**request, 'quoted_repayment': 120})
        sign_treaty(session, {**request, 'quoted_repayment': 155})
        restored = loads(dumps(session.controller), allow_experimental=True).game
        loan, = restored.diplomacy.loans
        self.assertEqual((loan.borrower, loan.lender, loan.remaining, loan.amount_due), (owner, other, 155, 7))
        restored.turn += 1
        settle_loans(restored)
        self.assertEqual((restored.players[owner].gold, restored.players[other].gold), (103, 407))
        self.assertEqual(restored.diplomacy.loans[0].remaining, 148)

    def test_strips_reaches_passage_through_peace_and_preserves_pact_cost(self):
        session, owner, other = self.fixture()
        enable_experimental_ai(session.controller)
        game = session.game
        game = execute_extended_deal(game, ExtendedDeal('non_aggression', owner, other), rng=Random(1))
        declare_war(game, owner, other, rng=Random(1))
        self.assertEqual(game.diplomacy.standing(owner), 25)
        game.players[owner].known_technologies.clear()
        game.players[other].known_technologies.clear()
        for pair in ((owner, other), (other, owner)):
            game.diplomacy.relationships[pair].refuse_contact_until_turn = 0
        self.assertEqual(solve_goal(game, owner, Goal(PASSAGE, other, 50)), (PEACE, PASSAGE))

    def test_passage_is_directional_and_expires(self):
        session, owner, other = self.fixture()
        enable_experimental_ai(session.controller)
        game = session.game
        game.players[owner].known_technologies.clear()
        game.players[other].known_technologies.clear()
        game.diplomacy.membership.update({owner: 1, other: 1})
        partner = game.scenario.civilizations[other].name
        self.assertIn(['passage', 'Right of Passage'], treaty_options(session, partner)['kinds'])
        game = execute_extended_deal(game, ExtendedDeal('passage', owner, other, duration=2), rng=Random(1))
        self.assertIn(other, game.diplomacy.passage_grants(owner))
        self.assertNotIn(owner, game.diplomacy.passage_grants(other))
        game.turn += 2
        self.assertFalse(game.diplomacy.has_passage(owner, other, game.turn))
        expire_deals(game, owner)
        self.assertNotIn(other, game.diplomacy.passage_grants(owner))

    def test_peace_can_transfer_a_city_while_its_garrison_withdraws(self):
        game, guard, opponent = test_combat.CombatTests().fixture()
        seller, buyer = guard.owner, opponent.owner
        game.diplomacy.experimental = True
        establish_contact(game, seller, buyer)
        capital = next(city for city in game.cities if city.owner == seller)
        town_id = game.allocate_city_id()
        town = replace(capital, id=town_id, name='Frontier Town', x=16, y=10, capital=False,
                       buildings=[], residents=[replace(person, city=town_id, tile_worked=None)
                                                for person in capital.residents])
        game.cities.append(town)
        guard.x, guard.y = town.x, town.y
        game = execute_extended_deal(game, ExtendedDeal('peace', seller, buyer, city=town_id + 1), rng=Random(1))
        self.assertFalse(game.diplomacy.at_war(seller, buyer))
        self.assertEqual(next(city.owner for city in game.cities if city.id == town_id), buyer)
        unit = next(unit for unit in game.units if unit.id == guard.id)
        self.assertEqual((unit.owner, unit.x, unit.y, unit.movement_remaining), (seller, capital.x, capital.y, 0))
