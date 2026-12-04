from dataclasses import replace
import struct
import unittest

from openciv3.binary import Record
from openciv3.diplomacy import initialize_diplomacy
from openciv3.game_state import GameState
from openciv3.players import Player
from openciv3.recurring_deals import DealKind
from openciv3.scenario_model import ScenarioOptions
import test_game_state
from test_scenarios import game, text_at


class DiplomacyTests(unittest.TestCase):
    def options(self, civs=(3, 1, 2)):
        data = bytearray(game(civs))
        tail = len(civs) * 8
        for i, name in enumerate(("None", "Allies", "Axis", "Third", "Fourth")):
            text_at(data, 5373 + tail + i * 256, name)
        for i, alliance in enumerate((1, 2, 3)[:len(civs)]):
            struct.pack_into("<i", data, 5320 + len(civs) * 4 + i * 4, alliance)
        for a, b in ((1, 2), (3, 1)):
            struct.pack_into("<i", data, 6653 + tail + (a * 5 + b) * 4, 1)
        struct.pack_into("<i", data, 6753 + tail, 2)
        return ScenarioOptions.from_record(Record(memoryview(data), "GAME"), 4)

    def players(self):
        return [Player(i, True, i == 1, True, 0, 0, 0, 0, 0) for i in range(4)]

    def test_binary_offsets_and_all_war_pairs(self):
        for civs in ((), (3, 1, 2)):
            options = self.options(civs)
            self.assertEqual(options.alliance_names[2], "Axis")
            self.assertEqual(options.alliance_wars, {(1, 2), (1, 3)})
            self.assertEqual(options.alliance_victory_type, 2)

    def test_membership_follows_explicit_civilization_order_and_wars_create_contact(self):
        players = self.players()
        players[1].contacts.add(3)
        state = initialize_diplomacy(self.options(), players)
        self.assertEqual(state.membership, {3: 1, 1: 2, 2: 3})
        for a, b in ((3, 1), (1, 3), (3, 2), (2, 3)):
            self.assertTrue(state.at_war(a, b))
            self.assertIn(b, players[a].contacts)
            self.assertEqual(state.relationships[a, b].deals, [])
        self.assertFalse(state.at_war(1, 2))
        self.assertTrue(state.at_war(0, 1))
        self.assertFalse(state.at_war(0, 0))
        self.assertFalse(state.at_war(1, 1))

    def test_allies_start_in_contact_with_mutual_protection_and_independent_relationships(self):
        players = self.players()
        options = replace(self.options(), alliance_ids=(0, 1, 1))
        state = initialize_diplomacy(options, players)
        self.assertEqual(state.membership, {1: 1, 2: 1})
        self.assertTrue(state.relationships[1, 2].mutual_protection)
        for pair in ((1, 2), (2, 1)):
            self.assertIn(pair[1], players[pair[0]].contacts)
            deals = state.relationships[pair].deals
            self.assertEqual([deal.kind for deal in deals], [DealKind.PEACE, DealKind.MUTUAL_PROTECTION])
            self.assertTrue(all(deal.duration == 0 and not deal.expires(100) for deal in deals))
        self.assertFalse(state.at_war(1, 2))
        state.relationships[1, 2].war_declaration_count = 9
        self.assertEqual(state.relationships[2, 1].war_declaration_count, 0)

    def test_defeated_alliance_members_do_not_restart_locked_wars(self):
        players = self.players()
        players[1].defeated = True
        state = initialize_diplomacy(self.options(), players)
        self.assertEqual(state.membership, {3: 1, 1: 2, 2: 3})
        self.assertTrue(state.at_war(2, 3))
        self.assertTrue(state.at_war(3, 2))
        self.assertEqual(set(state.relationships), {(2, 3), (3, 2)})
        self.assertTrue(all(1 not in player.contacts for player in players))

    def test_game_state_attaches_diplomacy(self):
        definition = test_game_state.GameStateTests().definition()
        definition.options = replace(definition.options, alliance_ids=(1, 2),
                                     alliance_wars=frozenset({(1, 2)}))
        first = GameState.from_scenario(definition)
        second = GameState.from_scenario(definition)
        self.assertTrue(first.diplomacy.at_war(1, 2))
        first.diplomacy.relationships[1, 2].at_war = False
        self.assertTrue(second.diplomacy.at_war(1, 2))

    def test_invalid_alliance_is_rejected(self):
        data = bytearray(game((1,)))
        struct.pack_into("<i", data, 5324, 5)
        with self.assertRaisesRegex(ValueError, "alliance"):
            ScenarioOptions.from_record(Record(memoryview(data), "GAME"), 4)
