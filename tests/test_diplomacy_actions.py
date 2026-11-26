from dataclasses import replace
from random import Random
import unittest

from openciv3.diplomacy_actions import declare_war, sign_peace, accepts_contact, set_right_of_passage
from openciv3.pathfinding import movement_cost
from openciv3.recurring_deals import DealKind
from openciv3.unit_entry import resolve_entry, EntryIntent
from openciv3.world import Overlay
import test_pathfinding


class DiplomacyActionTests(unittest.TestCase):
    def fixture(self):
        game,unit = test_pathfinding.PathfindingTests().fixture()
        game.players[1].included = True
        game.players[unit.owner].included = True
        game.diplomacy.relationships.clear()
        game.diplomacy.membership.clear()
        game.diplomacy.locked_wars.clear()
        return game,unit,unit.owner,1

    def test_declaration_and_peace_preserve_history(self):
        game,unit,left,right = self.fixture()
        game.turn = 20
        game.players[left].turns_until_priority_reevaluation = 5
        game.players[right].turns_until_priority_reevaluation = 9
        result = declare_war(game,left,right,rng=Random(1))
        self.assertEqual(game.players[left].turns_until_priority_reevaluation, 0)
        self.assertEqual(game.players[right].turns_until_priority_reevaluation, 0)
        self.assertFalse(result.sneak_attack)
        self.assertTrue(game.diplomacy.at_war(left,right))
        self.assertTrue(game.diplomacy.at_war(right,left))
        self.assertIn(left,game.players[right].contacts)
        incoming = game.diplomacy.relationships[right,left]
        self.assertEqual(incoming.war_declaration_count,1)
        self.assertGreaterEqual(incoming.refuse_contact_until_turn,25)
        self.assertLess(incoming.refuse_contact_until_turn,32)
        self.assertFalse(accepts_contact(game,right,left))
        game.turn = incoming.refuse_contact_until_turn
        self.assertTrue(accepts_contact(game,right,left))
        sign_peace(game,left,right)
        self.assertFalse(game.diplomacy.at_war(left,right))
        self.assertEqual(incoming.war_declaration_count,1)
        self.assertEqual(incoming.refuse_contact_until_turn,-1)
        outgoing = game.diplomacy.relationships[left, right]
        self.assertEqual(len(incoming.deals), 1)
        self.assertEqual(outgoing.deals, incoming.deals)
        treaty = incoming.deals[0]
        self.assertEqual((treaty.kind, treaty.start, treaty.duration), (DealKind.PEACE, game.turn, 20))
        declare_war(game, left, right, rng=Random(1))
        self.assertEqual((outgoing.deals, incoming.deals), ([], []))

    def test_locked_allies_reject_war_without_mutation(self):
        game,unit,left,right = self.fixture()
        game.diplomacy.membership = {left:1,right:1}
        with self.assertRaisesRegex(ValueError,'Locked allies'):
            declare_war(game,left,right,rng=Random(0))
        self.assertEqual(game.diplomacy.relationships,{})

    def test_locked_enemies_cannot_sign_peace_or_accept_contact(self):
        game,unit,left,right = self.fixture()
        declare_war(game,left,right,rng=Random(0))
        game.diplomacy.membership = {left:1,right:2}
        game.diplomacy.locked_wars.add((1,2))
        game.turn = 100
        self.assertFalse(accepts_contact(game,right,left))
        with self.assertRaisesRegex(ValueError,'Locked enemies'):
            sign_peace(game,left,right)
        self.assertTrue(game.diplomacy.at_war(left,right))

    def test_sneak_attack_breaks_passage_and_changes_entry_intent(self):
        game,unit,left,right = self.fixture()
        city = replace(game.cities[0],id=1,owner=right,x=16)
        game.cities.append(city)
        game.ownership[(10,10)] = city.id
        game.visibility[right].known.add((10,10))
        game.units.append(replace(unit,id=1,owner=right,x=12))
        target = game.world.tile_at(12,10)
        self.assertEqual(resolve_entry(game,unit,target),EntryIntent.WAR_DECLARATION)
        set_right_of_passage(game,left,right,True)
        game.diplomacy.relationships[left,right].mutual_protection = True
        result = declare_war(game,left,right,rng=Random(0))
        self.assertTrue(result.sneak_attack)
        self.assertTrue(result.broke_passage)
        self.assertEqual(game.diplomacy.relationships[right,left].war_declaration_with_passage_count,1)
        self.assertFalse(game.diplomacy.relationships[left,right].mutual_protection)
        self.assertFalse(game.diplomacy.passage_grants(left))
        self.assertEqual(resolve_entry(game,unit,target),EntryIntent.FIGHT)
        with self.assertRaises(ValueError):
            declare_war(game,left,right,rng=Random(0))

    def test_passage_updates_road_cost_and_war_revokes_it(self):
        game,unit,left,right = self.fixture()
        change = test_pathfinding.PathfindingTests().change
        source = change(game,(10,10),overlays=Overlay.ROAD)
        target = change(game,(12,10),overlays=Overlay.ROAD)
        game.cities.append(replace(game.cities[0],id=1,owner=right,x=16))
        game.ownership[(12,10)] = 1
        self.assertEqual(movement_cost(game,left,source,target),1)
        set_right_of_passage(game,left,right,True)
        self.assertAlmostEqual(movement_cost(game,left,source,target),1/3)
        declare_war(game,left,right,rng=Random(0))
        self.assertEqual(movement_cost(game,left,source,target),1)
        with self.assertRaises(ValueError):
            set_right_of_passage(game,left,right,True)
