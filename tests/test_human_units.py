from dataclasses import replace
from random import Random
import unittest

from openciv3.human_units import HumanUnits
from openciv3.city_culture import refresh_ownership
from openciv3.turn_controller import TurnController
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.world import Overlay
import test_combat_strength


class HumanUnitTests(unittest.TestCase):
    def fixture(self):
        game,unit = test_combat_strength.CombatStrengthTests().fixture()
        game.units = [unit]
        unit.owner = game.human_player
        game.players[game.human_player].skip_first_turn = False
        game.players[game.human_player].has_played_current_turn = False
        controller = TurnController(game,Random(1))
        controller.advance()
        controls = HumanUnits(controller)
        controls.select_tile(unit.x,unit.y)
        return game,unit,controls

    def test_unload_from_land_transport_outside_city(self):
        game, passenger, controls = self.fixture()
        rules = game.scenario.rules
        prototype = replace(rules.units[passenger.prototype], orders=UnitOrder.UNLOAD, capacity=2)
        carrier = replace(passenger, id=passenger.id + 1, prototype=len(rules.units), x=12, y=10)
        scout = replace(rules.units[passenger.prototype], abilities=UnitAbility.RADAR, orders=UnitOrder.LOAD)
        game.scenario.rules = replace(rules, units=(scout, prototype))
        game.ownership.clear()
        passenger.x, passenger.y = carrier.x, carrier.y
        passenger.transported_by = carrier.id
        passenger.fortified = True
        game.units.append(carrier)
        controls.select_transport_unit(carrier.id)

        self.assertEqual(controls.transport_order(), 'Unload')
        self.assertEqual(controls.apply_transport_order(), 'Unloaded 1 unit(s)')
        self.assertIsNone(passenger.transported_by)
        self.assertFalse(passenger.fortified)
        self.assertEqual((passenger.x, passenger.y), (carrier.x, carrier.y))
        knowledge = game.visibility[passenger.owner]
        self.assertIn((16, 10), knowledge.visible)
        controls.select_tile(passenger.x, passenger.y)
        self.assertIs(controls.current(), passenger)
        controls.apply_transport_order(carrier.id)
        self.assertEqual(passenger.transported_by, carrier.id)
        self.assertNotIn((16, 10), knowledge.visible)
        self.assertIn((16, 10), knowledge.known)

    def test_join_city_adds_residents_with_units_nationality(self):
        game, unit, controls = self.fixture()
        city = next(city for city in game.cities if city.owner == unit.owner)
        unit.x, unit.y = city.x, city.y
        unit.nationality = 1 if unit.owner != 1 else 2
        rules = game.scenario.rules
        prototype = replace(rules.units[unit.prototype], orders=UnitOrder.JOIN_CITY, population_cost=2)
        game.scenario.rules = replace(rules, units=(prototype,))
        refresh_ownership(game)
        size = city.size
        self.assertIs(controls.joinable_city(), city)
        self.assertIs(controls.join_city(), city)
        self.assertEqual(city.size, size + 2)
        self.assertTrue(all(resident.nationality == unit.nationality for resident in city.residents[-2:]))
        self.assertNotIn(unit, game.units)
        game.validate()

    def test_rebase_aircraft_between_carrier_and_city(self):
        game, aircraft, controls = self.fixture()
        rules = game.scenario.rules
        airplane = replace(rules.units[0], domain=UnitDomain.AIR, orders=UnitOrder.REBASE | UnitOrder.BOMBING,
                           operational_range=1, bombard_strength=10)
        ship = replace(rules.units[0], domain=UnitDomain.SEA, orders=UnitOrder.UNLOAD,
                       abilities=UnitAbility.CAN_CARRY_AIRCRAFT, capacity=1)
        game.scenario.rules = replace(rules, units=(airplane, ship))
        city = next(city for city in game.cities if city.owner == aircraft.owner)
        aircraft.x, aircraft.y = city.x, city.y
        carrier = replace(aircraft, id=aircraft.id + 1, name='Carrier', prototype=1, x=16, y=10)
        game.units.append(carrier)
        game.visibility[aircraft.owner].visible.add((carrier.x, carrier.y))

        self.assertEqual(controls.rebase(carrier.x, carrier.y).carrier, carrier.id)
        self.assertEqual(aircraft.transported_by, carrier.id)
        self.assertEqual((aircraft.x, aircraft.y, aircraft.movement_remaining), (16, 10, 0))
        with self.assertRaises(ValueError):
            controls.rebase(city.x, city.y)
        aircraft.movement_remaining = 1
        self.assertEqual(controls.rebase(city.x, city.y).name, city.name)
        self.assertIsNone(aircraft.transported_by)
        self.assertEqual((aircraft.x, aircraft.y), (city.x, city.y))

    def test_pillage_removes_airfield_and_consumes_movement(self):
        game, unit, controls = self.fixture()
        rules = game.scenario.rules
        prototype = rules.units[unit.prototype]
        game.scenario.rules = replace(rules, units=(replace(prototype, orders=UnitOrder.PILLAGE),))
        point = unit.x, unit.y
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=Overlay.AIRFIELD, installation_owner=unit.owner)
            if (tile.x, tile.y) == point else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        self.assertIsNotNone(controls.pillage_target())
        self.assertEqual(controls.pillage(), 'Pillaged airfield')
        tile = game.world.tile_at(*point)
        self.assertEqual(tile.overlays, Overlay(0))
        self.assertIsNone(tile.installation_owner)
        self.assertEqual(unit.movement_remaining, 0)
        self.assertIs(game.world, game.scenario.world)
        with self.assertRaises(ValueError):
            controls.pillage()

    def test_upgrade_uses_city_facility_and_charges_gold_once(self):
        from openciv3.binary import Record
        from openciv3.building_rules import Building, BuildingEffect
        from openciv3.cities import CityBuilding
        from openciv3.production_eligibility import can_train
        from test_building_rules import building

        game, unit, controls = self.fixture()
        city = next(city for city in game.cities if city.owner == unit.owner)
        unit.x, unit.y = city.x, city.y
        rules = game.scenario.rules
        source = replace(rules.units[unit.prototype], name='Warrior', shield_cost=10,
                         available_to=(unit.owner,), upgrade_to=1, prerequisite=-1,
                         required_resources=(), orders=UnitOrder.UPGRADE_UNIT)
        target = replace(source, name='Swordsman', shield_cost=30, upgrade_to=-1)
        facility = replace(Building.from_record(Record(memoryview(building()), "BLDG")),
                           effects=BuildingEffect.VETERAN_GROUND_UNITS,
                           rendered_obsolete_by=-1)
        game.scenario.rules = replace(rules, units=(source, target), buildings=(facility,),
                                      global_rules=(replace(rules.global_rules[0], upgrade_cost=3),))
        unit.prototype = 0
        unit.name = source.name
        city.buildings.clear()
        self.assertIsNone(controls.available_upgrade())
        city.buildings.append(CityBuilding(0, unit.owner, game.year))
        player = game.players[unit.owner]
        player.gold = 59
        self.assertEqual(controls.available_upgrade().gold, 60)
        with self.assertRaises(ValueError):
            controls.upgrade()
        self.assertEqual((unit.prototype, player.gold), (0, 59))
        player.gold = 61
        self.assertIn(target.name, controls.upgrade())
        self.assertEqual((unit.prototype, unit.name, unit.movement_remaining, player.gold), (1, 'Swordsman', 0, 1))
        self.assertIsNone(controls.available_upgrade())

        # A custom ruleset can make a later rank cheaper than its predecessor.
        intermediate = replace(target, upgrade_to=2)
        successor = replace(target, name='Medieval Infantry', shield_cost=25)
        game.scenario.rules = replace(game.scenario.rules, units=(source, intermediate, successor))
        unit.prototype = 0
        unit.movement_remaining = 1
        self.assertEqual(controls.available_upgrade().prototype, 2)
        self.assertEqual(controls.available_upgrade().gold, 45)
        # Earlier JSON imports recorded the branches without setting the order bit.
        imported = replace(source, orders=UnitOrder(0), upgrade_branches=(1,))
        game.scenario.rules = replace(game.scenario.rules, units=(imported, intermediate, successor))
        self.assertEqual(controls.available_upgrade().prototype, 2)
        game.scenario.rules = replace(game.scenario.rules,
                                      units=(imported, replace(intermediate, unproducible=True), successor))
        self.assertFalse(can_train(game, city, 1, allow_lesser_units=True))
        self.assertEqual(controls.available_upgrade().prototype, 2)

    def test_war_move_revalidates_before_declaring_and_retries_the_step(self):
        game, unit, controls = self.fixture()
        rival = next(player for player in game.players if player.civilization not in (0, unit.owner))
        game.cities.append(replace(game.cities[0], id=101, owner=rival.civilization, x=16, y=10))
        target = unit.x + 2, unit.y
        game.units.append(replace(unit, id=100, owner=rival.civilization, x=target[0]))
        game.visibility[unit.owner].observe(game.world, {target})
        request = controls.request_war_move(*target)
        self.assertIsNotNone(request)
        assert request is not None
        self.assertFalse(game.diplomacy.at_war(unit.owner, rival.civilization))

        movement = unit.movement_remaining
        unit.movement_remaining = 0
        with self.assertRaises(ValueError):
            controls.confirm_war_move(request)
        self.assertFalse(game.diplomacy.at_war(unit.owner, rival.civilization))

        unit.movement_remaining = movement
        result = controls.confirm_war_move(request)
        self.assertTrue(game.diplomacy.at_war(unit.owner, rival.civilization))
        self.assertIsNotNone(result.combat)

    def test_explore_is_persistent_and_wake_releases_its_target(self):
        from openciv3.save_codec import decode, encode
        from openciv3.units import Unit
        from openciv3.visibility import TileKnowledge, unit_sight

        game, unit, controls = self.fixture()
        rules = game.scenario.rules
        prototype = rules.units[unit.prototype]
        game.scenario.rules = replace(rules, units=(replace(prototype, orders=prototype.orders | UnitOrder.EXPLORE),))
        tile = game.world.tile_at(unit.x, unit.y)
        self.assertIsNotNone(tile)
        assert tile is not None
        knowledge = TileKnowledge()
        knowledge.observe(game.world, unit_sight(game.world, tile))
        game.visibility[unit.owner] = knowledge
        origin = unit.x, unit.y
        moves = []
        self.assertEqual(controls.toggle_exploration(report_move=moves.append), 'Exploring')
        self.assertTrue(moves)
        self.assertNotEqual((unit.x, unit.y), origin)
        self.assertNotIn(unit, controls.available_units())
        restored = decode(encode(unit), Unit)
        self.assertIsInstance(restored, Unit)
        self.assertTrue(restored.exploring)

        controls.controller.end_human_turn(turn=game.turn)
        game.turn += 1
        game.players[unit.owner].has_played_current_turn = False
        unit.movement_remaining = 1
        controls.controller.advance()
        origin = unit.x, unit.y
        controls.continue_routes()
        self.assertNotEqual((unit.x, unit.y), origin)
        controls.wake()
        self.assertFalse(unit.exploring)
        self.assertNotIn(unit.id, knowledge.exploration_targets)

    def test_selection_cycles_only_owned_living_units(self):
        game,unit,controls = self.fixture()
        game.units.extend((replace(unit,id=100),replace(unit,id=101,owner=0),replace(unit,id=102,hit_points=0)))
        self.assertEqual(controls.select_tile(unit.x,unit.y).id,100)
        self.assertEqual(controls.select_tile(unit.x,unit.y).id,unit.id)
        controls.select_tile(-100,-100)
        self.assertIsNone(controls.current())

    def test_begin_turn_selects_once_and_preserves_later_manual_selection(self):
        game,unit,controls = self.fixture()
        second = replace(unit,id=100)
        game.units.append(second)
        controls.selected = second.id
        self.assertIs(controls.begin_turn(),unit)
        controls.wait()
        self.assertIs(controls.begin_turn(),second)
        self.assertEqual(controls._waiting,[unit.id])
        controls.select_tile(-100,-100)
        self.assertIsNone(controls.begin_turn())

    def test_new_turn_clears_wait_queue_and_skips_busy_units(self):
        game,unit,controls = self.fixture()
        second = replace(unit,id=100)
        game.units.append(second)
        controls.begin_turn()
        controls.wait()
        controls.controller.end_human_turn(turn=game.turn)
        controls.clear_selection()
        self.assertIsNone(controls.current())
        self.assertEqual(controls._waiting,[])
        game.turn += 1
        game.players[game.human_player].has_played_current_turn = False
        controls.controller.advance()
        unit.fortified = True
        self.assertIs(controls.begin_turn(),second)
        self.assertEqual(controls._waiting,[])

    def test_begin_turn_handles_no_idle_units_and_inactive_turn(self):
        game,unit,controls = self.fixture()
        unit.worker_job = 0
        self.assertIsNone(controls.begin_turn())
        self.assertEqual(unit.worker_job,0)
        controls.selected = unit.id
        controls.controller.end_human_turn(turn=game.turn)
        self.assertIsNone(controls.begin_turn())
        self.assertIsNone(controls.selected)

    def test_orders_require_live_human_turn_and_owned_unit(self):
        game,unit,controls = self.fixture()
        controls.controller.end_human_turn(turn=game.turn)
        for command in (controls.skip,controls.fortify,controls.wake,lambda:controls.move_to(14,10)):
            with self.assertRaises(ValueError): command()
        self.assertFalse(controls.active)
        game,unit,controls = self.fixture()
        unit.owner = 0
        with self.assertRaises(ValueError): controls.skip()
        game,unit,controls = self.fixture()
        game.turn += 1
        with self.assertRaises(ValueError): controls.wake()

    def test_next_cycles_idle_owned_units_without_changing_orders(self):
        game,unit,controls = self.fixture()
        other = replace(unit,id=100)
        game.units.extend((other, replace(unit,id=101,fortified=True),
                           replace(unit,id=102,worker_job=0),
                           replace(unit,id=103,goto_destination=(14,10)),
                           replace(unit,id=104,movement_remaining=0),
                           replace(unit,id=105,owner=0),
                           replace(unit,id=106,hit_points=0)))
        self.assertIs(controls.next_unit(),other)
        self.assertIs(controls.next_unit(),unit)
        self.assertTrue(game.units[2].fortified)
        self.assertEqual(game.units[3].worker_job,0)
        self.assertEqual(game.units[4].goto_destination,(14,10))

    def test_wait_preserves_moves_and_returns_deferred_units_in_order(self):
        game,unit,controls = self.fixture()
        second,third = replace(unit,id=100),replace(unit,id=101)
        game.units.extend((second,third))
        before = unit.movement_remaining
        self.assertIs(controls.wait(),second)
        self.assertIs(controls.wait(),third)
        controls.skip()
        self.assertIs(controls.next_unit(),unit)
        controls.skip()
        self.assertIs(controls.next_unit(),second)
        self.assertEqual(second.movement_remaining,before)
        controls.skip()
        self.assertIsNone(controls.next_unit())

    def test_wait_discards_removed_and_busy_units_and_resets_each_turn(self):
        game,unit,controls = self.fixture()
        second,third = replace(unit,id=100),replace(unit,id=101)
        game.units.extend((second,third))
        controls.wait()
        controls.wait()
        game.units.remove(unit)
        second.fortified = True
        controls.skip()
        self.assertIsNone(controls.next_unit())
        second.fortified = False
        third.movement_remaining = 1
        controls.selected = second.id
        controls.wait()
        self.assertEqual(controls._waiting,[second.id])
        game.turn += 1
        controls.controller._human_turn = replace(controls.controller.human_turn,turn=game.turn)
        controls.next_unit()
        self.assertEqual(controls._waiting,[])

    def test_next_and_wait_guard_turn_and_ineligible_selection(self):
        game,unit,controls = self.fixture()
        unit.fortified = True
        with self.assertRaises(ValueError): controls.wait()
        controls.controller.end_human_turn(turn=game.turn)
        self.assertEqual(controls.available_units(),())
        with self.assertRaises(ValueError): controls.next_unit()
        with self.assertRaises(ValueError): controls.wait()

    def test_after_order_keeps_units_with_moves_and_advances_finished_units(self):
        for reason in ('exhausted','fortified','working','route','removed'):
            game,unit,controls = self.fixture()
            second = replace(unit,id=100)
            game.units.append(second)
            self.assertIs(controls.after_order(),unit)
            if reason == 'exhausted': unit.movement_remaining = 0
            elif reason == 'fortified': unit.fortified = True
            elif reason == 'working': unit.worker_job = 0
            elif reason == 'route': unit.goto_destination = (14,10)
            else: game.units.remove(unit)
            self.assertIs(controls.after_order(),second)

    def test_after_order_handles_no_available_units_and_inactive_turn(self):
        game,unit,controls = self.fixture()
        controls.skip()
        self.assertIsNone(controls.after_order())
        controls.selected = unit.id
        controls.controller.end_human_turn(turn=game.turn)
        self.assertIsNone(controls.after_order())
        self.assertIsNone(controls.selected)

    def test_manual_inspection_does_not_auto_advance_or_cancel_work(self):
        game,unit,controls = self.fixture()
        unit.worker_job = 0
        unit.movement_remaining = 0
        game.units.append(replace(unit,id=100,worker_job=None,movement_remaining=1,x=14))
        controls.select_tile(unit.x,unit.y)
        self.assertIs(controls.current(),unit)
        self.assertEqual(unit.worker_job,0)

    def test_move_consumes_movement_and_cancels_fortification(self):
        game,unit,controls = self.fixture()
        unit.fortified = True
        start = unit.movement_remaining
        result = controls.move_to(14,10)
        self.assertEqual((unit.x,unit.y),(14,10))
        self.assertTrue(result.moves)
        self.assertLess(unit.movement_remaining,start)
        self.assertFalse(unit.fortified)
        controls.skip()
        with self.assertRaises(ValueError): controls.move_to(16,10)

    def test_fortify_capability_wake_and_skip(self):
        game,unit,controls = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],orders=UnitOrder(0)),))
        with self.assertRaises(ValueError): controls.fortify()
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],orders=UnitOrder.FORTIFY),))
        controls.fortify()
        self.assertTrue(unit.fortified)
        controls.wake()
        self.assertFalse(unit.fortified)
        controls.skip()
        self.assertEqual(unit.movement_remaining,0)
