from dataclasses import replace
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from civ3_ai.campaign_planner import CampaignPlanner, Commitment, Plan, Step, unit_step
from civ3_ai.diplomacy_planner import Briefing
from civ3_ai.experimental_ai import enable_experimental_ai
from civ3_ai.policy_audit import (FIRST_POLICY_AUDIT, LEARNED_POLICY_START_TURN, AuditReport, Intervention,
                                 PolicyAudit, PolicyAuditState, Standing)
from civ3_ai.production_ai import ProductionChoice
from civ3_ai.robust_policy import REJECT, RecoveryPosition, treaty_score
from civ3_console.autopilot import policy_audit_notices
from openciv3.extended_deals import ExtendedDeal
from openciv3.player_economy import PlayerCommerce
from openciv3.savegame import EXPERIMENTAL_VERSION, dumps, loads

import test_experimental_ai
import test_unit_production_ai


def rank(owner: int, strength: float, cities: int = 2) -> Standing:
    return Standing(owner, strength, cities, 5, 37, 4, 8, 3, 10, 1, 0, 0, 0, 0)


def roster(count: int, *, autopilot: bool = False):
    players = [SimpleNamespace(civilization=owner, included=True, barbarian=owner == 0, defeated=False)
               for owner in range(count + 1)]
    return SimpleNamespace(players=players, game_over=False, turn=0,
                           is_human_controlled=lambda player: player.civilization == 1 and not autopilot)


class PolicyAuditTests(TestCase):
    def test_all_ai_open_with_robust_then_switch_to_their_learned_policies(self):
        session, owner, other = test_experimental_ai.ExperimentalAITests().fixture()
        controller, game = session.controller, session.game
        enable_experimental_ai(controller)
        ai = controller.ai
        assigned = ai.policies[other]
        for turn in (0, LEARNED_POLICY_START_TURN - 1):
            game.turn = turn
            self.assertIn(other, ai.robust_owners(game))
            self.assertNotIn(owner, ai.robust_owners(game))
            self.assertEqual(ai._score(game, other, 'war', 100.0, (3, 3, 3)), REJECT)
        game.autopilot_mode = True
        self.assertIn(owner, ai.robust_owners(game))
        game.autopilot_mode = False
        controller._human_turn = replace(controller.human_turn, turn=game.turn)
        loaded = loads(dumps(controller), allow_experimental=True)
        self.assertEqual(loaded.ai.robust_owners(loaded.game), ai.robust_owners(game))

        planner = CampaignPlanner('unused')
        planner.commitments[other] = Commitment(Plan('guard the city'), LEARNED_POLICY_START_TURN + 2, frozenset())
        ai.campaign_planner = planner
        game.turn = LEARNED_POLICY_START_TURN
        ai.observe_round(game)
        self.assertEqual(ai.robust_owners(game), frozenset())
        self.assertEqual(ai.policies[other], assigned)
        self.assertEqual(ai._score(game, other, 'war', 100.0, (3, 3, 3)), assigned.score('war', 100.0, (3, 3, 3)))
        self.assertNotIn(other, planner.commitments)
        game.turn = FIRST_POLICY_AUDIT - 1
        ai.observe_round(game)
        self.assertFalse(ai.policy_audit.reports)

    def test_expands_to_40_percent_then_transfers_recovered_slots(self):
        game = roster(30)
        audit = PolicyAudit()
        strength = {owner: float(owner) for owner in range(1, 31)}

        def measure(_game, eligible, _living):
            return sorted((rank(owner, strength[owner]) for owner in eligible), key=lambda row: row.strength)

        with patch('civ3_ai.policy_audit.performance', side_effect=measure):
            game.turn = FIRST_POLICY_AUDIT - 1
            self.assertIsNone(audit.review(game))
            game.turn = FIRST_POLICY_AUDIT
            self.assertEqual(audit.review(game).assigned, (2, 3, 4))
            self.assertIsNone(audit.review(game))
            game.turn = FIRST_POLICY_AUDIT + 19
            self.assertIsNone(audit.review(game))
            for first, turn in ((2, 120), (5, 140), (8, 160), (11, 180)):
                for owner in range(first, first + 3):
                    strength[owner] += 100
                game.turn = turn
                report = audit.review(game)
                self.assertEqual(report.assigned, (first + 3, first + 4, first + 5))
                self.assertEqual(report.capacity, 12)
                self.assertLessEqual(len(report.protected), 12)
            self.assertEqual(report.released, (11, 12, 13))
            self.assertEqual(len(report.protected), 12)
            self.assertNotIn(1, report.protected)

    def test_small_game_cap_and_no_expansion_without_recovery(self):
        game = roster(6, autopilot=True)
        audit = PolicyAudit()

        def measure(_game, eligible, _living):
            return [rank(owner, float(owner)) for owner in sorted(eligible)]

        with patch('civ3_ai.policy_audit.performance', side_effect=measure):
            game.turn = FIRST_POLICY_AUDIT
            report = audit.review(game)
            self.assertEqual((report.capacity, report.assigned), (2, (1, 2)))
            game.turn = FIRST_POLICY_AUDIT + 20
            report = audit.review(game)
            self.assertEqual((report.assigned, report.released), ((), ()))
            game.players[6].defeated = True
            game.players[5].defeated = True
            self.assertEqual(audit.enforce_capacity(game), (2,))
            self.assertEqual(tuple(audit.state.interventions), (1,))

    def test_audit_survives_saving_without_reassigning_the_same_turn(self):
        session, owner, other = test_experimental_ai.ExperimentalAITests().fixture()
        controller = session.controller
        game = controller.game
        visible = next(player for player in game.players if not player.barbarian and player.civilization not in (owner, other))
        visible.included = True
        game.turn = FIRST_POLICY_AUDIT
        controller._human_turn = replace(controller.human_turn, turn=game.turn)
        enable_experimental_ai(controller)
        ai = controller.ai
        audit = ai.policy_audit
        audit.state = PolicyAuditState(game.turn, {other: Intervention(game.turn, 25.0, 1)})

        saved = dumps(controller)
        envelope = json.loads(saved)
        self.assertEqual(envelope['version'], EXPERIMENTAL_VERSION)
        loaded = loads(saved, allow_experimental=True)
        self.assertEqual(loaded.ai.policy_audit.state, audit.state)
        self.assertEqual(loaded.ai.policies[other], ai.policies[other])
        self.assertEqual(loaded.ai._score(loaded.game, other, 'war', 100.0, (3, 3, 3)), REJECT)
        self.assertIsNone(loaded.ai.policy_audit.review(loaded.game))

        envelope['version'] = 43
        envelope.pop('policy_audit')
        legacy = loads(json.dumps(envelope).encode(), allow_experimental=True)
        self.assertFalse(legacy.ai.uses_robust_policy(legacy.game, other))
        self.assertEqual(legacy.ai.policies[other], ai.policies[other])

    def test_notices_respect_contacts(self):
        session, owner, rival = test_experimental_ai.ExperimentalAITests().fixture()
        game = session.game
        hidden = next(player.civilization for player in game.players if not player.barbarian
                      and player.civilization not in (owner, rival))
        enable_experimental_ai(session.controller)
        game.turn = LEARNED_POLICY_START_TURN
        transition, = policy_audit_notices(session, game.turn - 1)
        self.assertIn('assigned policies', transition[1])
        self.assertEqual(policy_audit_notices(session, game.turn), [])
        game.turn = FIRST_POLICY_AUDIT
        session.controller.ai.policy_audit.reports.append(AuditReport(game.turn, 3, (), {}, (rival, hidden), (), (rival, hidden)))
        notice, = policy_audit_notices(session, game.turn - 1)
        self.assertIn(game.scenario.civilizations[rival].name, notice[1])
        self.assertNotIn(game.scenario.civilizations[hidden].name, notice[1])
        self.assertEqual(policy_audit_notices(session, game.turn), [])

    def test_debt_exposure_limits_lending_and_favors_affordable_peace(self):
        session, owner, other = test_experimental_ai.ExperimentalAITests().fixture()
        brief = Briefing(session.game, owner)
        exposed = RecoveryPosition(cash=23, reserve=20, operating_balance=-3, maximum_balance=4,
                                   town_count=2, exposed=1, disorder=1, wars=1)
        with (patch.object(brief, 'recovery', exposed), patch.object(brief, 'wars', (other,))):
            incoming = ExtendedDeal('loan', other, owner, 40, repayment=55, duration=12)
            self.assertEqual(treaty_score(brief, incoming, 100, (2, 1, 2), proposing=False), REJECT)
            peace = ExtendedDeal('peace', owner, other)
            self.assertGreater(treaty_score(brief, peace, 50, (1, 0, 0), proposing=True), 0)
            self.assertEqual(treaty_score(brief, replace(peace, gold=12), 100, (2, 0, -0.5), proposing=True), REJECT)
            self.assertEqual(exposed.war_strategy().offensive_bias, 0)

    def test_committed_plan_allows_a_free_defender_and_rejects_an_unfunded_one(self):
        game, city, unit = test_unit_production_ai.UnitProductionAITests().fixture()
        owner = city.owner
        game.players[owner].gold = 0
        rules = game.scenario.rules
        government = game.players[owner].government
        governments = tuple(replace(item, free_units=0, free_units_per_town=0, free_units_per_city=0, unit_cost=8)
                            if index == government else item for index, item in enumerate(rules.governments))
        game.scenario.difficulties = tuple(replace(level, additional_free_support=0, support_per_settlement=0)
                                          for level in game.scenario.difficulties)
        planner = CampaignPlanner('unused')
        step = unit_step(city, 0)
        for require_support in (True, False):
            with self.subTest(require_support=require_support):
                game.scenario.rules = replace(rules, governments=governments,
                                              units=(replace(unit, require_support=require_support),))
                active = Commitment(Plan('guard the city', (step,)), 54, frozenset())
                with (patch('civ3_ai.campaign_planner.can_train', return_value=True),
                      patch('civ3_ai.production_ai.player_commerce', return_value=PlayerCommerce(maintenance=2, wealth=5))):
                    planner.act(game, owner, active, recovery=True)
                self.assertEqual(active.failed, require_support)
                self.assertEqual(active.queue, None if require_support else (city.id, step.choice))

    def test_campaign_plan_keeps_a_garrison_order_in_an_unguarded_city(self):
        game, city, _ = test_unit_production_ai.UnitProductionAITests().fixture()
        game.units.clear()
        city.buildings.clear()
        city.select_unit(0)
        active = Commitment(Plan('improve city output', (Step('produce', city.id, ProductionChoice('building', 0, 0)),)),
                            54, frozenset())
        with patch('civ3_ai.campaign_planner.can_build', return_value=True):
            CampaignPlanner('unused').act(game, city.owner, active, recovery=True)
        self.assertTrue(active.failed)
        self.assertIsNone(active.queue)
        self.assertEqual(city.producing_unit, 0)
