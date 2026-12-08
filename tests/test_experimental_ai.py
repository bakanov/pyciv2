from collections import Counter
from contextlib import chdir
from dataclasses import replace
import json
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from civ3_ai.campaign_planner import CampaignPlanner
from civ3_ai.diplomacy_planner import PASSAGE, PEACE, Briefing, Goal, solve_goal
from civ3_ai.experimental_ai import assign_experimental_policies, enable_experimental_ai, finalists, ranked_roster
from civ3_ai.leader_personality import LeaderPersonality, leader_emotions, leader_mood, rematch_pressure, treaty_emotion
from civ3_ai.league_ai import LeagueCivilizationAI
from civ3_ai.league_policy import LeaguePolicy, ROLES
from civ3_ai.policy_audit import LEARNED_POLICY_START_TURN
from civ3_ai.robust_policy import REJECT
from civ3_ai.war_calculator import WarCalculator
from civ3_ai.war_diplomacy import Aggressiveness, campaign, known_frontiers
from civ3_ai.war_forecasting import WarForecaster, WarReview, war_forecaster_seats
from civ3_ai.war_front import siege_targets
from civ3_console.native_api import create_session, submit_trade
from civ3_console.experimental_treaties import quote_treaty, sign_treaty, treaty_options
from civ3_console.reference_host import ReferenceHost
from civ3_console.session import ConsoleSession
from openciv3.city_production import create_city_unit
from openciv3.combat import CombatOutcome, fight_state
from openciv3.deal_lifecycle import expire_deals, register_deal_state
from openciv3.diplomacy_actions import (
    MIN_WAR_TURNS, accepts_contact, declare_war, establish_contact, honor_mutual_protection_state,
)
from openciv3.diplomacy_loans import settle_loans
from openciv3.extended_deals import ExtendedDeal, execute_extended_deal, sponsor_war_state
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.savegame import EXPERIMENTAL_VERSION, VERSION, dumps, loads
from openciv3.turn_controller import HumanTurn
from openciv3.war_history import armed_strength, remember_losses, unit_strength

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
        self.assertNotIn('ai_aggressiveness', envelope['snapshot']['fields'])
        diplomacy = envelope['snapshot']['fields']['game']['fields']['diplomacy']['fields']
        self.assertNotIn('experimental', diplomacy)
        self.assertNotIn('war_memories', diplomacy)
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
        self.assertEqual(restored.ai.personalities, ai.personalities)
        self.assertTrue(ai.personalities[other].aggressive)
        self.assertEqual(restored.ai.aggressiveness, Aggressiveness.BALANCED)
        older = json.loads(raw)
        older_snapshot = older['snapshot']['fields']
        older_snapshot.pop('ai_aggressiveness')
        older_snapshot['game']['fields']['diplomacy']['fields'].pop('war_memories')
        restored_older = loads(json.dumps(older).encode(), allow_experimental=True)
        self.assertEqual(restored_older.game.diplomacy.war_memories, {})
        self.assertEqual(restored_older.ai.aggressiveness, Aggressiveness.BALANCED)

    def test_selected_ai_aggressiveness_survives_saving_and_loading(self):
        session, _, _ = self.fixture()
        enable_experimental_ai(session.controller, aggressiveness=Aggressiveness.MORE)
        saved = dumps(session.controller)
        restored = loads(saved, allow_experimental=True)
        self.assertIsInstance(restored.ai, LeagueCivilizationAI)
        self.assertEqual(restored.ai.aggressiveness, Aggressiveness.MORE)

    def test_ranked_roster_repeats_the_leader_and_plays_handwritten_policies(self):
        with chdir(Path(__file__).resolve().parents[1] / 'C7'):
            session = create_session('Rome', 'Chieftain')
        game = session.game
        viewer = game.human_player
        for player in game.players:
            player.included = not player.barbarian

        assignments = assign_experimental_policies(game)
        self.assertEqual(assignments, assign_experimental_policies(game))
        enable_experimental_ai(session.controller)
        ai = session.controller.ai
        self.assertNotIn(viewer, assignments)
        self.assertEqual(ai.policies.keys() | ai.handwritten.keys(), assignments.keys())
        self.assertFalse(ai.policies.keys() & ai.handwritten.keys())
        seats = Counter(policy.id for policy in ai.policies.values())
        seats.update(name for name, _ in ai.handwritten.values())
        self.assertEqual(seats.most_common(1)[0][0], 5648)
        self.assertGreater(seats[5648], max(1, max(seats[key] for key in seats if key != 5648)))
        self.assertTrue(ai.handwritten)
        game = session.game
        game.turn = LEARNED_POLICY_START_TURN
        guardian = next(owner for owner, code in ai.handwritten.items() if code[0] == 'border_guardian')
        self.assertFalse(ai.uses_robust_policy(game, guardian))
        self.assertEqual(ai._score(game, guardian, 'war', 100, (3, 3, 0), jitter=0.25), REJECT)
        self.assertEqual(ai._score(game, guardian, 'joint_war_response', 100, (3, 3, 3)), REJECT)
        brief = SimpleNamespace(game=game, owner=guardian, contacts=(viewer,), wars=())
        with (patch('civ3_ai.league_ai.campaign', return_value=SimpleNamespace(attack=20, pressure=100)),
              patch('civ3_ai.league_ai.opening_grace', return_value=False),
              patch('civ3_ai.league_ai.war_draw', return_value=0),
              patch.object(ai, '_campaign_score', return_value=REJECT)):
            self.assertEqual(ai._live_campaigns(brief, ai.personalities[guardian], {}, 1.0), {})

    def test_autopilot_pins_a_selected_learned_policy_for_the_followed_civilization(self):
        session, viewer, rival = self.fixture()
        host = ReferenceHost()
        host.session = session
        enable_experimental_ai(session.controller)

        with patch.dict('os.environ', {'OPENCIV3_AUTOPILOT_POLICY': 'border_guardian'}):
            with self.assertRaisesRegex(ValueError, 'Unknown learned Autopilot policy'):
                host.request('command', ['autopilot on'])
        self.assertFalse(session.game.autopilot_mode)

        selected = next(entry.policy for entry in ranked_roster()[1:] if isinstance(entry.policy, LeaguePolicy))
        with patch.dict('os.environ', {'OPENCIV3_AUTOPILOT_POLICY': str(selected.id)}):
            response = host.request('command', ['autopilot on'])
        self.assertIn(f'learned policy {selected.id}', response)
        game, ai = session.game, session.controller.ai
        self.assertEqual(ai.policies[viewer].id, selected.id)
        assignments = assign_experimental_policies(game)
        self.assertEqual(ai.policies.get(rival) or ai.handwritten[rival][0], assignments[rival])
        game.turn = LEARNED_POLICY_START_TURN - 1
        self.assertTrue(ai.uses_robust_policy(game, viewer))
        game.turn = LEARNED_POLICY_START_TURN
        self.assertFalse(ai.uses_robust_policy(game, viewer))
        living, eligible = ai.policy_audit.roster(game)
        self.assertIn(viewer, living)
        self.assertNotIn(viewer, eligible)
        self.assertIn(rival, eligible)

    def test_autopilot_uses_viewer_fog_and_reports_only_their_loan(self):
        session, viewer, rival = self.fixture()
        game = session.game
        game.scenario.difficulties = tuple(
            replace(level, extra_start_unit_1=0, extra_start_unit_2=0, ai_defensive_units=0, ai_offensive_units=0)
            for level in game.scenario.difficulties
        )
        distant = next(player.civilization for player in game.players
                       if not player.barbarian and player.civilization not in (viewer, rival))
        game.players[distant].included = True
        establish_contact(game, distant, rival)
        unseen = next(tile for tile in game.world.tiles if (tile.x, tile.y) not in game.visibility[viewer].known)
        host = ReferenceHost()
        host.session = session
        enable_experimental_ai(session.controller, aggressiveness=Aggressiveness.MORE)

        self.assertTrue(host.request("command", ["autopilot on"]).startswith("Autopilot Mode"))
        ai = session.controller.ai
        self.assertIn(viewer, ai.policies)
        self.assertEqual(ai.policies[viewer].id, ranked_roster()[0].policy.id)
        self.assertEqual(ai.aggressiveness, Aggressiveness.MORE)
        self.assertFalse(session.units.active)
        self.assertEqual(host.request("map_context", [unseen.x, unseen.y]), "{}")
        with patch.object(ai, '_rate_response', return_value=1.0):
            deal = ExtendedDeal("loan", rival, viewer, gold=50, repayment=60, duration=12)
            private_deal = ExtendedDeal("loan", distant, rival, gold=40, repayment=48, duration=12)
            for agreement in (deal, private_deal):
                agreed = ai.negotiate_treaty(session.game, agreement, rng=Random(0))
                self.assertIsNotNone(agreed)
                session.controller.game = agreed

        forecast = ai.war_forecaster = WarForecaster(WarCalculator('test-worker'), frozenset({viewer, distant}))
        hold = {'cities': 1, 'rival_cities': 2, 'combat_losses': 0, 'rival_combat_losses': 0,
                'treasury': 50, 'at_war': False}
        act = {**hold, 'cities': 2, 'rival_cities': 1, 'combat_losses': 2, 'at_war': True}
        result = {'recommend': True, 'turns': 24, 'front': 'cities',
                  'samples': [{'assumed_reserves': 2, 'hold': hold, 'act': act}]}
        forecast.reviews = {viewer: [WarReview(0, rival, None, result)],
                            distant: [WarReview(0, rival, None, result)]}
        _, _, _, notices, _ = host.request("turn_playback", ["end interactive"])
        loan, = [message for kind, message, *_ in notices if kind == "negotiation" and "borrows" in message]
        self.assertIn("borrows 50 gold", loan)
        self.assertIn("60 gold total, including 10 interest (20%)", loan)
        self.assertEqual(session.game.turn, 1)
        self.assertIsNone(ai.pending_trade)
        self.assertEqual(ai.observed_agreements, [])
        comparison, = [message for kind, message, *_ in notices if kind == 'war_forecast']
        self.assertIn('Cities 1/2 → 2/1', comparison)
        self.assertIn('No war → At war', comparison)
        self.assertNotIn(viewer, forecast.reviews)
        self.assertIn(distant, forecast.reviews)

        host.request("command", ["observer off"])
        self.assertNotIn(viewer, ai.policies)
        self.assertTrue(session.units.active)

    def test_default_experimental_ai_uses_direct_policy_decisions(self):
        session, _, _ = self.fixture()
        game = session.game
        game.players[3].included = True
        with (patch.dict('os.environ', clear=True),
              patch('civ3_ai.forecast_workers.shutil.which', return_value='installed') as find_worker):
            enable_experimental_ai(session.controller)
        ai = session.controller.ai
        self.assertIsNone(ai.campaign_planner)
        find_worker.assert_not_called()

        game.turn = LEARNED_POLICY_START_TURN
        ai.cadence = 1
        broker = next(owner for owner, profile in ai.personalities.items() if profile.manipulative)
        with (patch('civ3_ai.league_ai.preferred_plan') as search,
              patch.object(ai, '_sponsorship') as sponsor):
            ai.evaluate_strategy(game, game.players[broker], rng=Random(0), automated_human=False)
        search.assert_not_called()
        sponsor.assert_not_called()
        self.assertEqual(ai.strategic_plans, {})

    def test_war_forecaster_equips_one_fifth_of_the_seeded_ai_roster(self):
        with chdir(Path(__file__).resolve().parents[1] / 'C7'):
            session = create_session('Rome', 'Chieftain')
        game = session.game
        owner = game.human_player
        for player in game.players[1:12]:
            player.included = True
        game.autopilot_mode = False
        game.players[owner].included = True
        expected = war_forecaster_seats(game)
        eligible = {p.civilization for p in game.players if p.included and not p.barbarian and not p.human}
        self.assertEqual(len(expected), len(eligible) // 5)
        self.assertGreater(len(expected), 0)
        self.assertTrue(expected <= eligible)
        self.assertNotIn(owner, expected)
        calculator = WarCalculator('test-worker')
        with patch.object(WarCalculator, 'discover', return_value=calculator):
            enable_experimental_ai(session.controller)
        self.assertEqual(session.controller.ai.war_forecaster.seats, expected)
        self.assertIs(session.controller.ai.war_forecaster.calculator, calculator)
        self.assertIsNone(session.controller.ai.campaign_planner)
        session.controller._human_turn = HumanTurn(owner, game.turn, False)
        restored = loads(dumps(session.controller), allow_experimental=True)
        self.assertEqual(war_forecaster_seats(restored.game), expected)
        with patch.dict('os.environ', {'OPENCIV3_WAR_FORECASTS': '0'}):
            self.assertIsNone(WarForecaster.discover(game))

    def test_equipped_ai_can_decline_peace_from_both_negotiation_panels(self):
        session, owner, rival = self.fixture()
        game = session.game
        enable_experimental_ai(session.controller)
        ai = session.controller.ai
        forecast = ai.war_forecaster = WarForecaster(WarCalculator('test-worker'), frozenset({rival}))
        declare_war(game, owner, rival, rng=Random(81))
        game.turn += MIN_WAR_TURNS + 10
        session.controller._human_turn = HumanTurn(owner, game.turn, False)
        peace = ExtendedDeal('peace', owner, rival)
        draft = f'trade-propose {game.turn} {rival} 1 0 -1 0 0 - - 0 0 - -'
        with (patch.object(ai, '_rate_response', return_value=1.0),
              patch('civ3_ai.war_forecasting.war_forecast_input', return_value={}),
              patch.object(WarCalculator, 'run', return_value={'recommend': False, 'samples': []})):
            self.assertIsNone(ai.negotiate_treaty(game, peace, rng=Random(0)))
            with self.assertRaisesRegex(ValueError, 'continue the war'):
                submit_trade(session, draft)
        self.assertEqual(len(forecast.reviews[rival]), 2)
        self.assertTrue(session.game.diplomacy.at_war(owner, rival))
        with (patch('civ3_ai.war_forecasting.war_forecast_input', return_value={}),
              patch.object(WarCalculator, 'run', side_effect=TimeoutError)):
            self.assertEqual(submit_trade(session, draft), 'Agreement accepted.')
        self.assertFalse(session.game.diplomacy.at_war(owner, rival))

    def test_ai_aggressiveness_scales_direct_and_sponsored_war_attempts(self):
        session, _, _ = self.fixture()
        game = session.game
        game.players[3].included = True
        enable_experimental_ai(session.controller)
        ai = session.controller.ai
        planner = CampaignPlanner('unused')
        ai.campaign_planner = planner
        game.turn = LEARNED_POLICY_START_TURN
        ai.cadence = 1
        sponsor = next(owner for owner, profile in ai.personalities.items() if profile.manipulative)
        aggressor = next(owner for owner, profile in ai.personalities.items() if profile.aggressive)
        with (patch('civ3_ai.league_ai.war_opportunity', return_value=0.5),
              patch.object(ai, '_live_campaigns', return_value={}) as direct,
              patch.object(ai, '_sponsorship', return_value=None) as sponsored,
              patch.object(planner, 'select', return_value=None)):
            for preset, expected in ((Aggressiveness.LESS, 0.44), (Aggressiveness.BALANCED, 0.5),
                                     (Aggressiveness.MORE, 0.56)):
                with self.subTest(preset=preset):
                    ai.aggressiveness = preset
                    ai.evaluate_strategy(game, game.players[aggressor], rng=Random(0), automated_human=False)
                    ai.evaluate_strategy(game, game.players[sponsor], rng=Random(0), automated_human=False)
                    self.assertAlmostEqual(direct.call_args.args[-1], expected)
                    self.assertAlmostEqual(sponsored.call_args.args[-1], expected)

    def test_sponsoring_war_keeps_the_manipulator_at_peace(self):
        session, target, recruit = self.fixture()
        game = session.game
        sponsor = 3
        game.players[sponsor].included = True
        enable_experimental_ai(session.controller)
        self.assertTrue(any(leader.manipulative for leader in session.controller.ai.personalities.values()))
        establish_contact(game, sponsor, recruit)
        establish_contact(game, sponsor, target)
        game.players[sponsor].gold, game.players[recruit].gold = 60, 10
        offer = ExtendedDeal('sponsor_war', sponsor, recruit, 20, opponent=target)
        game.diplomacy.relationships[recruit, target].mutual_protection = True
        with self.assertRaisesRegex(ValueError, 'existing commitment'):
            sponsor_war_state(game, offer, rng=Random(0))
        self.assertEqual((game.players[sponsor].gold, game.players[recruit].gold), (60, 10))
        game.diplomacy.relationships[recruit, target].mutual_protection = False
        game, declaration = sponsor_war_state(game, offer, rng=Random(0))
        self.assertEqual((declaration.aggressor, declaration.defender), (recruit, target))
        self.assertEqual((game.players[sponsor].gold, game.players[recruit].gold), (40, 30))
        self.assertTrue(game.diplomacy.at_war(recruit, target))
        self.assertFalse(game.diplomacy.at_war(sponsor, target))

    def test_one_city_can_raid_a_known_border_before_seeing_the_rival_capital(self):
        game, rival_unit, raider = test_combat.CombatTests().fixture()
        owner, rival = raider.owner, rival_unit.owner
        game.diplomacy.experimental = True
        for pair in ((owner, rival), (rival, owner)):
            game.diplomacy.relationships[pair].at_war = False
        city = game.cities[0]
        home = replace(city, id=1, owner=owner, x=14, y=10,
                       residents=[replace(person, city=1, nationality=owner) for person in city.residents])
        game.cities.append(home)
        game.ownership[(11, 11)] = city.id
        knowledge = game.visibility[owner]
        game.visibility[owner] = knowledge.reveal(game.world, {(11, 11), (home.x, home.y)})
        game.turn = 5
        brief = Briefing(game, owner)
        profile = LeaderPersonality(4, aggressive=True)
        self.assertEqual(len(brief.centers[owner]), 1)
        self.assertFalse(brief.centers[rival])
        raid = campaign(brief, rival, profile, known_frontiers(brief))
        self.assertIsNotNone(raid)
        self.assertGreater(raid.attack, 0)
        game.diplomacy.membership.update({owner: 1, rival: 1})
        self.assertIsNone(campaign(brief, rival, profile, known_frontiers(brief)))

    def test_crushing_defeat_survives_reload_and_discourages_a_rematch(self):
        session, owner, rival = self.fixture()
        game = session.game
        enable_experimental_ai(session.controller)
        declare_war(game, rival, owner, rng=Random(0))
        remember_losses(game, rival, owner, forces=5, cities=1)
        self.assertFalse(accepts_contact(game, owner, rival))
        self.assertFalse(accepts_contact(game, rival, owner))
        game.turn += MIN_WAR_TURNS - 1
        with self.assertRaisesRegex(ValueError, 'willing to meet'):
            execute_extended_deal(game, ExtendedDeal('peace', owner, rival), rng=Random(1))
        game.turn += 1
        game = execute_extended_deal(game, ExtendedDeal('peace', owner, rival), rng=Random(1))
        session.controller.game = game
        session.controller._human_turn = HumanTurn(owner, game.turn, False)
        restored = loads(dumps(session.controller), allow_experimental=True).game
        self.assertEqual(restored.diplomacy.war_memories, game.diplomacy.war_memories)
        restored.turn += 50
        self.assertIsNone(rematch_pressure(Briefing(restored, rival), owner, LeaderPersonality(4, cowardice=0)))
        self.assertEqual(rematch_pressure(Briefing(restored, owner), rival, LeaderPersonality(4)), 0)

    def test_combat_credits_the_casualty_to_the_actual_opponent(self):
        game, attacker, defender = test_combat.CombatTests().fixture()
        game.diplomacy.experimental = True
        for pair in ((attacker.owner, defender.owner), (defender.owner, attacker.owner)):
            game.diplomacy.relationships[pair].at_war = False
        declare_war(game, attacker.owner, defender.owner, rng=Random(0))
        game, result = fight_state(game, attacker, defender, rng=Random(0))
        self.assertIn(result.outcome, (CombatOutcome.ATTACKER_KILLED, CombatOutcome.DEFENDER_KILLED))
        fallen, rival = (attacker, defender) if result.outcome == CombatOutcome.ATTACKER_KILLED else (defender, attacker)
        self.assertEqual(game.diplomacy.war_memories[fallen.owner, rival.owner].military_lost,
                         unit_strength(game, fallen))
        self.assertEqual(game.diplomacy.war_memories[rival.owner, fallen.owner].military_lost, 0)

    def test_defense_pact_respects_an_active_truce(self):
        game, attacker, defender = test_combat.CombatTests().fixture()
        game.diplomacy.experimental = True
        ally = 3
        game.players[ally].included = True
        establish_contact(game, defender.owner, ally)
        game = execute_extended_deal(game, ExtendedDeal('defense', defender.owner, ally), rng=Random(1))
        game = register_deal_state(game, attacker.owner, ally, RecurringDeal(
            DealType.DIPLOMATIC_AGREEMENT, DealKind.PEACE, DealDirection.EXCHANGE, duration=5))
        city = replace(game.cities[0], id=1, owner=defender.owner, x=defender.x, y=defender.y)
        game.cities.append(city)
        point = city.x, city.y
        game.ownership[point] = city.id
        game, declarations = honor_mutual_protection_state(game, attacker.owner, defender.owner, point, rng=Random(0))
        self.assertEqual(declarations, ())
        game.turn = 5
        game, declarations = honor_mutual_protection_state(game, attacker.owner, defender.owner, point, rng=Random(0))
        self.assertEqual([(war.aggressor, war.defender) for war in declarations], [(ally, attacker.owner)])

    def test_an_early_raid_needs_more_troops_to_sack_the_only_known_capital(self):
        game, defender, raider = test_combat.CombatTests().fixture()
        game.diplomacy.experimental = True
        for pair in ((defender.owner, raider.owner), (raider.owner, defender.owner)):
            game.diplomacy.relationships[pair].at_war = False
        declare_war(game, raider.owner, defender.owner, rng=Random(0))
        capital = game.cities[0]
        point = capital.x, capital.y
        game.visibility[raider.owner] = game.visibility[raider.owner].reveal(game.world, {point})
        personality = LeaderPersonality(4, aggressive=True)
        self.assertNotIn(point, siege_targets(game, raider, personality))
        game.turn = MIN_WAR_TURNS
        self.assertNotIn(point, siege_targets(game, raider, personality))
        game.turn = 6
        game.visibility[raider.owner].visible.add(point)
        game.units.remove(defender)
        self.assertIsNone(siege_targets(game, raider, personality))
        game.units.append(defender)
        game.units.append(replace(raider, id=game.allocate_unit_id(), x=13, y=11))
        self.assertIsNone(siege_targets(game, raider, personality))

    def test_recovery_and_vengeance_change_willingness_to_retry_a_close_defeat(self):
        session, owner, rival = self.fixture()
        game = session.game
        enable_experimental_ai(session.controller)
        unit = create_city_unit(game, game.cities[0], 0)
        if unit not in game.units:
            game.units.append(unit)
        self.assertGreater(armed_strength(game, owner), 0)
        declare_war(game, owner, rival, rng=Random(0))
        remember_losses(game, owner, rival, forces=1)
        game.turn += MIN_WAR_TURNS
        game = execute_extended_deal(game, ExtendedDeal('peace', owner, rival), rng=Random(1))
        game.turn += 30
        forgiving = LeaderPersonality(2, vengeance=0)
        vengeful = replace(forgiving, vengeance=1)
        brief = Briefing(game, owner)
        self.assertGreater(rematch_pressure(brief, rival, vengeful), rematch_pressure(brief, rival, forgiving))
        self.assertGreater(leader_emotions(brief, rival, vengeful).anger, leader_emotions(brief, rival, forgiving).anger)
        game.units.remove(unit)
        self.assertLess(rematch_pressure(Briefing(game, owner), rival, vengeful), 0)
        current_mood = leader_mood(game, owner, vengeful)
        self.assertEqual(leader_mood(game, owner, vengeful), current_mood)
        game.turn += 7
        self.assertNotEqual(leader_mood(game, owner, vengeful), current_mood)

    def test_greed_and_sociability_change_how_leaders_value_treaties(self):
        session, owner, rival = self.fixture()
        enable_experimental_ai(session.controller)
        brief = Briefing(session.game, rival)
        treaty = ExtendedDeal('passage', owner, rival, gold=12)
        baseline = LeaderPersonality(2, greed=0, sociability=0)
        def reaction(profile):
            return treaty_emotion(brief, treaty, profile, proposing=False, gold_value=1)
        self.assertGreater(reaction(replace(baseline, greed=1)), reaction(baseline))
        self.assertGreater(reaction(replace(baseline, sociability=1)), reaction(baseline))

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
        game.turn = LEARNED_POLICY_START_TURN
        session.controller._human_turn = HumanTurn(owner, game.turn, False)
        game.players[owner].gold, game.players[other].gold = 10, 500
        options = treaty_options(session, game.scenario.civilizations[other].name)
        self.assertIn(['loan', 'Loan'], options['kinds'])
        self.assertIn(options['attitude'], ('Hostile', 'Wary', 'Friendly', 'Reserved'))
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
