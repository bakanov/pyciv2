from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from openciv3.players import initialize_players
from openciv3.scenario_model import ScenarioDefinition
from test_global_rules import global_rules
from test_government_rules import government
from test_rules import technology
from test_scenarios import biq, difficulty, game, race, sized, slot


class PlayerInitializationTests(unittest.TestCase):
    def definition(self, with_slots: bool = True) -> ScenarioDefinition:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.biq"
            sections = {"ERAS": [sized(bytearray(268))],
                        "RACE": [race("Barbarians"), race("One"), race("Two"), race("Excluded")],
                        "DIFF": [difficulty()], "TECH": [technology()] * 9,
                        "GOVT": [government(4)] * 4, "RULE": [global_rules(0, 0)],
                        "GAME": [game((1, 2))]}
            if with_slots:
                sections["LEAD"] = [slot(1, True), slot(2, True)]
            path.write_bytes(biq(sections))
            definition = ScenarioDefinition.load(path, path)
        definition.select("Two", "Regent")
        return definition

    def test_selection_slot_settings_and_stable_civilization_ids(self) -> None:
        players = initialize_players(self.definition())
        self.assertEqual([player.civilization for player in players], [0, 1, 2, 3])
        self.assertEqual([player.civilization for player in players if player.human], [2])
        self.assertTrue(players[0].barbarian and players[0].included and players[0].has_played_current_turn)
        self.assertFalse(players[3].included)
        player = players[2]
        self.assertEqual((player.gold, player.government, player.era, player.primary_color), (100, 3, 0, 5))
        self.assertEqual(player.known_technologies, {7, 8})
        self.assertTrue(player.skip_first_turn and player.can_be_picked)
        self.assertEqual((player.science_rate, player.tax_rate, player.luxury_rate), (5, 5, 0))
        self.assertEqual(player.contacts, {1})
        self.assertEqual(players[1].contacts, {2})

    def test_no_slots_uses_global_treasury_and_default_government(self) -> None:
        definition = self.definition(False)
        governments = list(definition.rules.governments)
        governments[2] = replace(governments[2], default_type=True)
        definition.rules = replace(definition.rules, governments=tuple(governments))
        players = initialize_players(definition)
        self.assertEqual((players[1].gold, players[2].gold, players[0].gold), (25, 25, 0))
        self.assertTrue(all(player.government == 2 for player in players))
        self.assertEqual(players[1].known_technologies, {7, 8})
        players[1].known_technologies.add(0)
        self.assertNotIn(0, players[2].known_technologies)

    def test_invalid_rule_references_and_missing_selection_rejected(self) -> None:
        for changes in ({"government": 99}, {"era": 99}, {"starting_techs": (99,)}):
            definition = self.definition()
            definition.slots = (replace(definition.slots[0], **changes), definition.slots[1])
            with self.assertRaises(ValueError):
                initialize_players(definition)
        definition = self.definition()
        definition.selected_civilization = ""
        with self.assertRaises(ValueError):
            initialize_players(definition)

    def test_each_initialization_creates_independent_mutable_state(self) -> None:
        definition = self.definition()
        first, second = initialize_players(definition), initialize_players(definition)
        first[1].gold = 0
        first[1].contacts.clear()
        first[1].known_technologies.clear()
        self.assertEqual((second[1].gold, second[1].contacts, second[1].known_technologies), (100, {2}, {7, 8}))
