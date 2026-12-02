from dataclasses import replace
import unittest
from openciv3.city_lifecycle import destroy_city
from openciv3.diplomacy_actions import establish_contact
from openciv3.history import HistoryRecord
from openciv3.victory import check_victory, victory_statuses
from openciv3.victory_report import victory_report
import test_victory


class VictoryReportTests(unittest.TestCase):
    def test_flags_and_unknown_rival_scores(self):
        game, city = test_victory.VictoryTests().fixture()
        owner = city.owner
        rival = next(p for p in game.players if not p.barbarian and p.civilization != owner)
        rival.included = True
        game.players[owner].contacts.clear()
        game.scenario.options = replace(game.scenario.options, victory_flags=9)
        report = victory_report(game, owner)
        self.assertEqual([s.title for s in report.sections], ['Domination', 'Conquest', 'Time Limits', 'Score'])
        self.assertEqual(report.sections[1].rows[0][-1], '1')
        self.assertEqual(report.sections[-1].rows[-1][-2:], ('', ''))
        game.players[owner].contacts.add(rival.civilization)
        visible = victory_report(game, owner)
        self.assertEqual(visible.sections[-1].rows[-1][-2], game.scenario.civilizations[rival.civilization].name)
        rival.defeated = True
        self.assertEqual(victory_report(game, owner).sections[-1].rows[-1][-2:], ('', ''))

    def test_domination_reports_the_top_known_rival_per_row(self):
        game, city = test_victory.VictoryTests().fixture()
        owner = city.owner
        area_rival, population_rival = [p for p in game.players if not p.barbarian and p.civilization != owner][:2]
        game.scenario.options = replace(game.scenario.options, victory_flags=1)
        game.players[owner].contacts.clear()
        for rival in (area_rival, population_rival):
            rival.included = True
        game.cities.extend((
            replace(city, id=city.id + 1, owner=area_rival.civilization),
            replace(city, id=city.id + 2, owner=population_rival.civilization, residents=city.residents * 2),
        ))
        tile, *_ = game.world.tiles
        land = replace(tile, base_terrain=0)
        game.world = replace(game.world, tiles=(land, *game.world.tiles[1:]))
        coord = (land.x, land.y)
        game.ownership[coord] = city.id + 1
        game.visibility[area_rival.civilization].known.add(coord)
        hidden = victory_report(game, owner)
        self.assertEqual([row[-2:] for row in hidden.sections[0].rows], [('', ''), ('', '')])

        game.players[owner].contacts.update((area_rival.civilization, population_rival.civilization))
        visible = victory_report(game, owner)
        self.assertEqual([row[-2] for row in visible.sections[0].rows],
                         [game.scenario.civilizations[rival.civilization].name
                          for rival in (area_rival, population_rival)])

    def test_disabled_conditions_and_refresh(self):
        game, city = test_victory.VictoryTests().fixture()
        report = victory_report(game, city.owner)
        self.assertEqual([s.title for s in report.sections], ['Time Limits', 'Score'])
        game.turn += 1
        self.assertEqual(victory_report(game, city.owner).sections[0].rows[0][-1], str(game.turn))
        self.assertNotEqual(report.sections[0].rows[0][-1], str(game.turn))
        with self.assertRaises(ValueError):
            victory_report(game, 0)

    def test_defeated_player_can_review_their_score_and_known_rivals(self):
        game, city = test_victory.VictoryTests().fixture()
        owner = city.owner
        known, hidden = [p for p in game.players if not p.barbarian and p.civilization != owner][:2]
        for rival in (known, hidden):
            rival.included = True
        game.players[owner].contacts.clear()
        establish_contact(game, owner, known.civilization)
        game.history[owner] = [HistoryRecord(0, 100, 800, 0)]
        game.history[hidden.civilization] = [HistoryRecord(0, 100, 900, 0)]
        game.scenario.options = replace(game.scenario.options, victory_flags=8)

        self.assertEqual(destroy_city(game, city).defeated, (owner,))
        self.assertNotIn(owner, known.contacts)
        self.assertNotIn((owner, known.civilization), game.diplomacy.relationships)
        self.assertNotIn(owner, [status.owner for status in victory_statuses(game)])
        report = victory_report(game, owner)
        self.assertEqual(report.sections[0].title, 'Defeated')
        self.assertEqual(report.sections[1].rows[0][-2:], ('Rivals still alive:', '2'))
        self.assertEqual(report.sections[-1].rows[-1][-3:], ('800', game.scenario.civilizations[known.civilization].name, '0'))

        game.turn = game.scenario.options.turn_limit
        game.history[hidden.civilization] = [HistoryRecord(0, 100, 10, 0)]
        self.assertEqual(check_victory(game).owner, hidden.civilization)
        self.assertEqual(victory_report(game, owner).sections[0].title, 'Result')
