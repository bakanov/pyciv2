from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from civ3_ai.campaign_planner import CampaignPlanner, Commitment, Plan, Step, StrategicOffer, expansion_plans, unit_step
from civ3_ai.campaign_projection import Survey, point, project_campaign
from civ3_ai.experimental_ai import enable_experimental_ai
from openciv3.cities import CITY_FOUNDING_LIMIT
from openciv3.diplomacy_actions import establish_contact
from openciv3.extended_deals import ExtendedDeal
from openciv3.inflows import Inflow
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.turn_phases import advance_economic_round_state
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder

import test_turn_phases


class CampaignPlannerTests(unittest.TestCase):
    def fixture(self):
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        game.autopilot_mode = True
        game.diplomacy.experimental = True
        game.turn = 8 - city.owner % 4
        return game, city

    def test_discovery_accepts_an_explicit_worker(self):
        with (patch.dict('os.environ', {'OPENCIV3_CAMPAIGN_PLAN': 'custom-campaign-plan'}),
              patch('civ3_ai.forecast_workers.shutil.which', return_value='resolved-campaign-plan') as find_worker):
            planner = CampaignPlanner.discover()
        find_worker.assert_called_once_with('custom-campaign-plan')
        self.assertIsNotNone(planner)
        self.assertEqual(planner.executable, 'resolved-campaign-plan')

    def test_a_village_does_not_inherit_a_forecasted_full_city_plan(self):
        game, city = self.fixture()
        owner = city.owner
        game.city_foundings[owner] = CITY_FOUNDING_LIMIT
        destination = (city.x + 4, city.y)
        plan = Plan('found a supported colony', (Step('settle', destination=destination),), city.id, destination)
        forecast = CampaignPlanner('unused')
        old = Commitment(plan, game.turn + 4, frozenset())
        forecast.commitments[owner] = old

        self.assertEqual(expansion_plans(Survey(game, owner), city, [0], 0, 0, 30), [])
        with (patch('civ3_ai.campaign_planner.domestic_plans', return_value=[]),
              patch.object(forecast, 'run') as worker):
            forecast.select(game, owner, [], None, 0.0)
        worker.assert_not_called()
        self.assertTrue(old.failed)

    def test_forecast_selection_reaches_city_production_and_completes_the_step(self):
        from openciv3.turn_controller import TurnController

        game, city = self.fixture()
        city.select_inflow(Inflow.WEALTH)
        city.buildings.clear()
        game.units.clear()
        rules = game.scenario.rules
        guard = replace(rules.units[0], shield_cost=1, defense=2, attack=1, population_cost=0,
                        available_to=(city.owner,), orders=UnitOrder.FORTIFY, domain=UnitDomain.LAND,
                        abilities=UnitAbility(0), prerequisite=-1, required_resources=(), upgrade_to=-1,
                        upgrade_branches=(), unproducible=False)
        game.scenario.rules = replace(rules, units=(guard,), buildings=())
        controller = TurnController(game, Random(0))
        with (patch.dict('os.environ', {'OPENCIV3_CAMPAIGN_PLAN': '1'}),
              patch('civ3_ai.forecast_workers.shutil.which', return_value='unused')):
            enable_experimental_ai(controller)
        ai = controller.ai
        forecast = ai.campaign_planner
        self.assertIsNotNone(forecast)
        candidate = Plan('reinforce before a crisis', (unit_step(city, 0),))
        output = [{'score': 0.0, 'outcomes': []}, {'score': 50.0, 'outcomes': []}]
        with (patch('civ3_ai.campaign_planner.domestic_plans', return_value=[candidate]),
              patch.object(forecast, 'run', return_value=output) as compared):
            game, _, _ = ai.evaluate_strategy(game, game.players[city.owner], rng=Random(0), automated_human=True)
        self.assertEqual(compared.call_args.args[0]['plans'][0], [])
        self.assertEqual(forecast.reviews[city.owner]['goal'], candidate.goal)
        self.assertEqual(game.cities[0].producing_unit, 0)
        game.cities[0].shields_stored = 10
        test_turn_phases.TurnPhaseTests().end_all(game)
        game, reports = advance_economic_round_state(game, rng=Random(0), production_commitments=ai.production_commitments())
        completed = tuple(step for report in reports for step in report.completed_production)
        self.assertIn((city.id, 'unit', 0), completed)
        ai.production_results(completed, ())
        self.assertEqual(forecast.commitments[city.owner].current, 1)

    def test_refused_offer_invalidates_the_plan_before_the_next_scheduled_review(self):
        game, city = self.fixture()
        other = next(player.civilization for player in game.players if player.included and not player.barbarian
                     and player.civilization != city.owner)
        establish_contact(game, city.owner, other)
        planner = CampaignPlanner('unused')
        offer = StrategicOffer(1.0, treaty=ExtendedDeal('non_aggression', city.owner, other))

        def rank_forecasts(request):
            return [{'score': 20.0 if steps else 0.0, 'outcomes': []} for steps in request['plans']]

        with (patch('civ3_ai.campaign_planner.domestic_plans', return_value=[]),
              patch.object(planner, 'run', side_effect=rank_forecasts)):
            self.assertEqual(planner.select(game, city.owner, [offer], None, 0.0), offer)
            planner.diplomacy_result(game, city.owner, False)
            self.assertTrue(planner.commitments[city.owner].failed)
            game.turn += 1
            self.assertIsNone(planner.select(game, city.owner, [offer], offer, 0.0))
            self.assertFalse(planner.commitments[city.owner].awaiting)

    def test_forecast_has_no_access_to_hidden_territory_or_rival_treasuries(self):
        game, city = self.fixture()
        rival = next(player for player in game.players if player.included and not player.barbarian
                     and player.civilization != city.owner)
        establish_contact(game, city.owner, rival.civilization)
        knowledge = game.visibility[city.owner]
        tile = next(tile for tile in game.world.tiles if point(tile) not in knowledge.visible
                    and point(tile) != point(city))
        knowledge.reveal(game.world, {point(tile)})
        terrain = tile.overlay_terrain
        first = project_campaign(Survey(game, city.owner), (), [rival.civilization], (city.id,))
        rival.gold += 1000
        game.world = replace(game.world, tiles=tuple(replace(item, base_terrain=0, overlay_terrain=0, resource=-1)
                                                    if point(item) == point(tile) else item for item in game.world.tiles))
        survey = Survey(game, city.owner)
        self.assertEqual(survey.tile(point(tile)).overlay_terrain, terrain)
        second = project_campaign(survey, (), [rival.civilization], (city.id,))
        self.assertEqual(first.request, second.request)

    def test_receiving_an_offer_can_preserve_the_current_plan(self):
        game, city = self.fixture()
        other = next(player.civilization for player in game.players if player.included and not player.barbarian
                     and player.civilization != city.owner)
        establish_contact(game, city.owner, other)
        deal = ExtendedDeal('loan', other, city.owner, 40, repayment=42, duration=12)
        planner = CampaignPlanner('unused')
        outcomes = [{'accepted_deals': 1}] * 3
        with patch.object(planner, 'run', return_value=[{'score': 50}, {'score': 25, 'outcomes': outcomes}]) as rollout:
            self.assertFalse(planner.assess_offer(game, city.owner, deal, 1))
        offer = rollout.call_args.args[0]['plans'][1][0]['deal']
        self.assertTrue(offer['incoming'])
        self.assertEqual((offer['gold'], offer['repayment']), (40, 42))

    def test_expired_peace_commitment_projects_no_remaining_turns(self):
        game, city = self.fixture()
        other = next(player.civilization for player in game.players if player.included and not player.barbarian
                     and player.civilization != city.owner)
        establish_contact(game, city.owner, other)
        peace = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.PEACE, DealDirection.EXCHANGE,
                              duration=3, start=game.turn - 4)
        game.diplomacy.relationships[city.owner, other].deals = [peace]
        model = project_campaign(Survey(game, city.owner), (), [other], (city.id,))
        self.assertEqual(model.request['truce'], [])
