"""Exercise live trade advice through the same requests the game UI sends."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from civ3_console.reference_host import ReferenceHost
from openciv3.city_labels import city_labels
from openciv3.diplomacy import Relationship
from openciv3.production_eligibility import can_build, can_train

from harbor_shop_play import BOARD, charter_market
from test_harbor_order_desk import badge, request


class PurchaseAdviceTests(TestCase):
    def setUp(self):
        self.host = ReferenceHost()
        self.host.experimental_ai = False
        self.host.request('load', [str(BOARD)])
        self.game = self.host.session.game
        self.ostia, _, self.luoyang, *_ = self.game.cities
        charter_market(self.game, self.ostia)
        charter_market(self.game, self.luoyang)
        rules = self.game.scenario.rules
        self.iron_working = next(i for i, tech in enumerate(rules.technologies) if tech.name == 'Iron Working')

    def recommendation(self, phrase, kind='production_advice', **fields):
        return next(row for row in request(self.host, 'advice', **fields)['rows']
                    if row['kind'] == kind and phrase in row['message'])

    def catalogue(self, row, **fields):
        return request(self.host, 'shop', city=row['city'], venue=row['venue'], **fields)

    def test_new_research_reports_a_real_offer_then_the_purchase_unblocks_production(self):
        player = self.game.players[self.ostia.owner]
        player.known_technologies.remove(self.iron_working)
        player.researching = self.iron_working
        player.beakers = 0
        player.turns_researched = self.game.scenario.rules.global_rules[0].maximum_research_time - 1
        before = request(self.host, 'advice', mark_read=True)['rows']
        self.assertFalse(any('Swordsman' in row['message'] for row in before))
        _, _, _, notices, _ = self.host.request('turn_playback', ['end'])
        self.assertTrue(any('Discovered Iron Working' in notice[1] for notice in notices))
        self.assertTrue(any('Trade advisor' in notice[1] and 'Swordsman' in notice[1] for notice in notices))
        row = self.recommendation('Swordsman')
        self.assertTrue(row['unread'])
        self.assertIn('Iron', badge(self.host)['summary'])
        live = self.catalogue(row)
        iron = next(q for q in live['buy_rows'] if q['id'] == row['quote'])
        self.assertEqual((iron['good'], iron['price']), ('Iron', row['amount']))
        city = self.host.session.game.cities[self.ostia.id]
        self.assertFalse(can_train(self.host.session.game, city, self.ostia.producing_unit))
        self.assertEqual(json.loads(self.host.request('city', [city.id]))['production']['missing_resources'], ['Iron'])
        self.assertEqual(city_labels(self.host.session.game)[city.id].production, 'Swordsman : --')
        wine = next(q for q in live['sell_rows'] if q['good'] == 'Wines' and q['enabled'])
        self.catalogue(row, accept=wine['id'])
        funded = self.recommendation('Swordsman')
        self.assertEqual(row['id'], funded['id'])
        self.assertNotEqual(row['quote'], funded['quote'])
        self.assertIn('quote changed', self.catalogue(row, accept=row['quote'])['error'])
        self.assertIn('Iron leased', self.catalogue(funded, accept=funded['quote'])['notice'])
        self.assertTrue(can_train(self.host.session.game, city, self.ostia.producing_unit))
        self.assertEqual(json.loads(self.host.request('city', [city.id]))['production']['missing_resources'], [])
        self.assertFalse(any('Swordsman' in r['message'] for r in request(self.host, 'advice')['rows']))

    def test_best_delivered_quote_reprices_when_the_foreign_route_closes_and_keeps_read_status(self):
        row = self.recommendation('Swordsman', mark_read=True)
        local = self.catalogue(dict(city=self.ostia.id, venue=self.ostia.id))
        delivered = [q['price'] for venue in local['venues']
                     for q in self.catalogue(dict(city=row['city'], venue=venue['id']))['buy_rows']
                     if q['good'] == 'Iron']
        self.assertEqual(row['amount'], min(delivered))
        self.assertEqual(row['venue'], self.luoyang.id)
        self.game.diplomacy.relationships[self.ostia.owner, self.luoyang.owner] = Relationship(at_war=True)
        updated = self.recommendation('Swordsman')
        self.assertEqual(updated['id'], row['id'])
        self.assertFalse(updated['unread'])
        self.assertGreater(updated['amount'], row['amount'])
        self.assertIn('Harbor merchants', updated['detail'])
        self.assertEqual(updated['venue'], self.ostia.id)

        with TemporaryDirectory() as output:
            path = str(Path(output) / 'advice.c7py')
            self.host.request('save', [path])
            self.host.request('load', [path])
            self.assertEqual(self.recommendation('Swordsman'), updated)
            self.assertEqual(badge(self.host)['unread'], 0)

    def test_food_recommendation_is_an_actual_order_that_advances_growth(self):
        population = self.ostia.size
        row = self.recommendation('food for Ostia', 'food_advice')
        self.assertIn('next harvest instead of in 2 harvests', row['detail'])
        self.assertEqual(row['venue'], self.luoyang.id)
        live = self.catalogue(row)
        food = next(q for q in live['buy_rows'] if q['id'] == row['quote'])
        self.assertEqual((food['quantity'], food['price']), (3, row['amount']))
        wine = next(q for q in live['sell_rows'] if q['good'] == 'Wines')
        self.catalogue(row, accept=wine['id'])
        row = self.recommendation('food for Ostia', 'food_advice')
        self.assertEqual(self.catalogue(row, accept=row['quote'])['held'], row['amount'])
        self.assertFalse(any(r['id'] == row['id'] for r in request(self.host, 'advice')['rows']))
        self.host.request('turn_playback', ['end'])
        self.assertEqual(self.host.session.game.cities[self.ostia.id].size, population + 1)
        self.assertEqual(self.host.session.game.harbor_trade.food_delta(self.ostia.id, self.ostia.owner, 1), 3)

    def test_building_recommends_all_missing_goods_and_respects_local_requirements(self):
        from openciv3.building_rules import BuildingEffect

        rules = self.game.scenario.rules
        iron = next(i for i, item in enumerate(rules.resources) if item.name == 'Iron')
        index = next(i for i, item in enumerate(rules.buildings) if item.name == 'The Statue of Zeus')
        original = rules.buildings[index]
        both = replace(original, required_resource2=iron)
        self.game.scenario.rules = replace(rules, buildings=tuple(
            both if i == index else building for i, building in enumerate(rules.buildings)))
        self.assertFalse(can_build(self.game, self.ostia, index, extra_resources=frozenset({iron})))
        row = self.recommendation('The Statue of Zeus')
        self.assertTrue(all(good in row['message'] for good in ('Iron', 'Ivory')))
        self.assertTrue(all(venue in row['detail'] for venue in ('Luoyang', 'Ostia')))

        local_only = replace(both, effects=both.effects | BuildingEffect.GOODS_MUST_BE_IN_CITY_RADIUS)
        self.game.scenario.rules = replace(rules, buildings=tuple(
            local_only if i == index else building for i, building in enumerate(rules.buildings)))
        self.assertFalse(any('The Statue of Zeus' in r['message'] for r in request(self.host, 'advice')['rows']))
