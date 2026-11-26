from dataclasses import replace
import unittest
from openciv3.advisor_reports import culture_report, military_report, resource_report, foreign_report
from openciv3.rules import Resource, ResourceKind, Yield
from openciv3.diplomacy import Relationship
import test_player_economy


class AdvisorReportTests(unittest.TestCase):
    def fixture(self):
        return test_player_economy.PlayerEconomyTests().fixture()

    def test_culture_uses_current_owner_and_snapshot_order(self):
        game, player = self.fixture()
        owner = player.civilization
        first = game.cities[0]
        first.culture = {owner: 10, owner + 1: 999}
        second = replace(first, id=999, name='Second', culture={owner: 20})
        game.cities.append(second)
        report = culture_report(game, owner)
        self.assertEqual([(row.name, row.culture) for row in report], [('Second', 20), (first.name, 10)])
        second.culture[owner] = 1
        self.assertEqual(culture_report(game, owner)[0].city, first.id)
        self.assertEqual(report[0].culture, 20)
        second.owner = owner + 1
        self.assertEqual(len(culture_report(game, owner)), 1)

    def test_military_counts_owned_units_and_support(self):
        game, player = self.fixture()
        report = military_report(game, player.civilization)
        self.assertEqual(len(report.units), 1)
        self.assertEqual(report.units[0].count, 10)
        self.assertEqual(report.support.total, 10)
        self.assertEqual(report.support.cost, max(0, (10 - report.support.allowed) * 2))
        game.units[0].owner += 1
        self.assertEqual(military_report(game, player.civilization).units[0].count, 9)
        self.assertEqual(report.units[0].count, 10)

    def test_resource_knowledge_bonus_filter_and_capital_connection(self):
        game, player = self.fixture()
        city = game.cities[0]
        city.capital = True
        resources = tuple(Resource(name, '', kind, 0, 0, 0, tech, Yield(0, 0, 0))
                          for name, kind, tech in [('Food', ResourceKind.BONUS, -1),
                                                  ('Iron', ResourceKind.STRATEGIC, 999),
                                                  ('Silk', ResourceKind.LUXURY, -1)])
        game.scenario.rules = replace(game.scenario.rules, resources=resources)
        point = (city.x, city.y)
        game.world = replace(game.world, tiles=tuple(replace(tile, resource=2 if (tile.x, tile.y) == point else -1)
                                                    for tile in game.world.tiles))
        game.ownership[point] = city.id
        rows = resource_report(game, player.civilization)
        self.assertEqual([(row.name, row.controlled, row.connected, row.luxury) for row in rows], [('Silk', 1, 1, True)])
        city.capital = False
        self.assertEqual(resource_report(game, player.civilization)[0].connected, 0)
        player.known_technologies.add(999)
        self.assertEqual([row.name for row in resource_report(game, player.civilization)], ['Iron', 'Silk'])

    def test_foreign_hides_unknown_defeated_and_excluded_players(self):
        game, player = self.fixture()
        owner = player.civilization
        rival = next(other for other in game.players if not other.barbarian and other.civilization != owner)
        rival.included = True
        player.contacts.clear()
        self.assertEqual(foreign_report(game, owner), ())
        player.contacts.update((0, owner, rival.civilization))
        relation = Relationship(right_of_passage=True, mutual_protection=True)
        game.diplomacy.relationships[owner, rival.civilization] = relation
        peaceful = foreign_report(game, owner)[0]
        self.assertTrue(peaceful.right_of_passage)
        self.assertTrue(peaceful.mutual_protection)
        relation.at_war = True
        rows = foreign_report(game, owner)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].at_war)
        self.assertFalse(rows[0].right_of_passage)
        self.assertFalse(rows[0].mutual_protection)
        rival.defeated = True
        self.assertEqual(foreign_report(game, owner), ())
        rival.defeated = False
        rival.included = False
        self.assertEqual(foreign_report(game, owner), ())
