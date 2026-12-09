from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from civ3_ai.explorer_ai import ExplorationPlan
from openciv3.human_units import HumanUnits
from openciv3.city_culture import refresh_ownership
from openciv3.pathfinding import UnitPath
from openciv3.rules import WorkerJob
from openciv3.scenario_model import CAPTURE_THE_UNIT, REVERSE_CAPTURE_THE_FLAG
from openciv3.turn_controller import TurnController
from openciv3.unit_movement import MoveStatus, move_unit
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitStrategy
from openciv3.victory import VictoryKind
from openciv3.worker_automation import AutomatedWorkPlan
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

    def treasure_fixture(self, *, flags=CAPTURE_THE_UNIT, respawn=False):
        game, escort, controls = self.fixture()
        capital = game.cities[0]
        capital.capital = True
        scenario = game.scenario
        scenario.options = replace(scenario.options, victory_flags=flags)
        game_rules = bytearray(7340)
        game_rules[5320:5324] = (125).to_bytes(4, 'little')
        game_rules[5364:5368] = (125).to_bytes(4, 'little')
        game_rules[7306] = int(respawn)
        game_rules[7310] = 1
        game_rules[7311:7315] = (20).to_bytes(4, 'little')
        scenario.scenario.sections['GAME'] = (bytes(game_rules),)
        flag = replace(scenario.rules.units[0], attack=0, defense=0, name='Treasure', strategies=UnitStrategy.FLAG)
        scenario.rules = replace(scenario.rules, units=(*scenario.rules.units, flag))
        prize = replace(escort, id=game.allocate_unit_id(), prototype=1, name='Treasure')
        game.units.append(prize)
        return game, escort, controls, capital, prize

    def test_treasure_escort_collects_the_configured_reward_once(self):
        game, escort, controls, capital, prize = self.treasure_fixture()
        target = game.world.tile_at(capital.x, capital.y)
        city_neighbor = game.world.neighbors(target)[0]
        escort.x, escort.y = prize.x, prize.y = city_neighbor.x, city_neighbor.y
        player = game.players[escort.owner]
        gold, points = player.gold, player.victory_points
        self.assertNotIn(prize, controls.available_units())
        self.assertIn('seized Treasure', controls.seize_treasure(escort))
        self.assertEqual(prize.transported_by, escort.id)
        self.assertIsNone(controls.treasure_target(escort))

        result = move_unit(game, escort, target)
        self.assertEqual(result.status, MoveStatus.MOVED)
        self.assertIsNotNone(result.treasure_delivery)
        self.assertEqual((player.gold, player.victory_points), (gold + 20, points + 125))
        self.assertNotIn(prize, game.units)
        with self.assertRaisesRegex(ValueError, 'no treasure'):
            controls.seize_treasure(escort)

    def test_reverse_capture_delivery_respawns_the_prize_and_wins_immediately(self):
        game, escort, controls, capital, prize = self.treasure_fixture(flags=REVERSE_CAPTURE_THE_FLAG, respawn=True)
        home = game.world.tile_at(capital.x, capital.y)
        escort.x, escort.y = prize.x, prize.y = home.x, home.y
        objective = game.world.neighbors(home)[0]
        game.world = replace(game.world, tiles=tuple(
            replace(tile, victory_point=tile == objective) for tile in game.world.tiles))
        game.scenario.world = game.world

        self.assertIn('seized Treasure', controls.seize_treasure(escort))
        self.assertFalse(game.game_over)
        result = move_unit(game, escort, game.world.tile_at(objective.x, objective.y))
        self.assertEqual(result.status, MoveStatus.MOVED)
        delivery = result.treasure_delivery
        self.assertEqual((delivery.gold, delivery.points), (20, 125))
        self.assertEqual(delivery.victory, game.winner)
        self.assertEqual(game.winner.kind, VictoryKind.VICTORY_POINTS)
        self.assertNotIn(prize, game.units)
        respawned, = [unit for unit in game.units if unit.prototype == prize.prototype]
        self.assertEqual((respawned.x, respawned.y, respawned.transported_by), (home.x, home.y, None))

    def test_stack_orders_only_change_eligible_owned_units(self):
        game, first, controls = self.fixture()
        second = replace(first, id=first.id + 1)
        scout = replace(first, id=first.id + 2, prototype=1)
        enemy = replace(first, id=first.id + 3, owner=next(p.civilization for p in game.players
                        if p.included and p.civilization not in (0, first.owner)))
        game.units.extend((second, scout, enemy))
        rules = game.scenario.rules
        base = rules.units[0]
        game.scenario.rules = replace(rules, units=(replace(base, orders=UnitOrder.FORTIFY),
                                                   replace(base, orders=UnitOrder(0))))
        point = (first.x, first.y)
        self.assertEqual(controls.set_stack_fortification(*point, fortify=True), 2)
        self.assertTrue(first.fortified and second.fortified)
        self.assertFalse(scout.fortified or enemy.fortified)
        with self.assertRaises(ValueError):
            controls.activate_stack_unit(*point, enemy.id)
        self.assertIs(controls.activate_stack_unit(*point, second.id), second)
        self.assertFalse(second.fortified)
        self.assertEqual(controls.set_stack_fortification(*point, fortify=False), 1)
        self.assertIs(controls.current(), first)
        self.assertFalse(first.fortified)

    def test_fortification_preserves_work_and_pauses_goto_until_woken(self):
        game, worker, controls = self.fixture()
        origin = worker.x, worker.y
        destination = worker.x + 2, worker.y
        traveler = replace(worker, id=worker.id + 1, movement_remaining=1, goto_destination=destination)
        game.units.append(traveler)
        rules = game.scenario.rules
        orders = UnitOrder.FORTIFY | UnitOrder.GO_TO | UnitOrder.BUILD_ROAD | UnitOrder.AUTOMATE
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], orders=orders),),
                                      worker_jobs=(WorkerJob('Road', '', 20, -1, (), 'BuildRoad'),))
        worker.action = 'automate'
        worker.worker_job = 0
        worker.worker_progress = 1.0
        worker.movement_remaining = 0

        controls.selected = traveler.id
        controls.fortify()
        self.assertEqual(controls.set_stack_fortification(*origin, fortify=True), 1)
        self.assertEqual((worker.worker_job, worker.worker_progress, worker.automating), (0, 1.0, True))
        self.assertEqual(controls.continue_routes(), ())
        self.assertEqual((traveler.x, traveler.y, traveler.goto_destination), (*origin, destination))

        controls.controller.end_human_turn(turn=game.turn)
        self.assertGreater(worker.worker_progress, 1.0)
        game.turn += 1
        game.players[game.human_player].has_played_current_turn = False
        controls.controller.advance()
        self.assertEqual(controls.set_stack_fortification(*origin, fortify=False), 2)
        controls.continue_routes()
        self.assertEqual((traveler.x, traveler.y), destination)
        self.assertIsNone(traveler.goto_destination)
        self.assertTrue(worker.automating)

    def test_worker_confirmation_is_bound_to_the_improvement_and_immediate_completion_stays_finished(self):
        from openciv3.rules import WorkerJob
        import test_pathfinding

        game, unit, controls = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,
            units=(replace(rules.units[0], orders=UnitOrder.BUILD_MINE),),
            worker_jobs=(WorkerJob('Mine', '', 2, -1, (), 'BuildMine'),),
            terrains=tuple(replace(terrain, mining_bonus=1, movement_cost=1) for terrain in rules.terrains),
            governments=tuple(replace(government, worker_rate=2) for government in rules.governments))
        game.players[unit.owner].known_technologies.clear()
        civilization = game.scenario.civilizations[unit.owner]
        game.scenario.civilizations = tuple(replace(civ, traits=()) if civ is civilization else civ
                                           for civ in game.scenario.civilizations)
        unit.x, unit.y = 12, 10
        unit.movement_remaining = 1
        change_tile = test_pathfinding.PathfindingTests().change
        change_tile(game, (unit.x, unit.y), overlays=Overlay.IRRIGATION)
        request = controls.request_work(0)
        self.assertEqual(request.replaced, Overlay.IRRIGATION)
        self.assertIsNone(unit.worker_job)
        change_tile(game, (unit.x, unit.y), overlays=Overlay(0))
        with self.assertRaisesRegex(ValueError, 'worker or tile changed'):
            controls.confirm_work(request)
        self.assertEqual(unit.movement_remaining, 1)
        change_tile(game, (unit.x, unit.y), overlays=Overlay.IRRIGATION)
        unit.worker_job, unit.worker_progress = 0, 1
        self.assertEqual(controls.worker_choices(), ())
        with self.assertRaisesRegex(ValueError, 'Stop the current worker job'):
            controls.request_work(0)
        self.assertEqual(unit.worker_progress, 1)
        controls.confirm_stop_work(controls.request_stop_work())
        self.assertIsNotNone(controls.confirm_work(request))
        self.assertEqual(game.world.tile_at(unit.x, unit.y).overlays, Overlay.MINE)
        self.assertIsNone(unit.worker_job)
        self.assertEqual(unit.movement_remaining, 0)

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
        carrier.goto_destination = (16, 10)
        carrier.fortified = True
        game.units.append(carrier)
        controls.select_transport_unit(carrier.id)

        self.assertIsNone(carrier.goto_destination)
        self.assertFalse(carrier.fortified)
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
        knowledge = controls.controller.game.visibility[passenger.owner]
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

    def test_bombardment_revalidates_its_target_before_declaring_war(self):
        game, unit, controls = self.fixture()
        rival = next(player.civilization for player in game.players
                     if player.included and player.civilization not in (0, unit.owner))
        kind = replace(game.scenario.rules.units[0], orders=UnitOrder.BOMBARD,
                       bombard_strength=100, bombard_range=2, rate_of_fire=1)
        game.scenario.rules = replace(game.scenario.rules, units=(kind,))
        target = replace(unit, id=100, owner=rival, x=unit.x + 2, hit_points=2)
        game.units.append(target)
        point = target.x, target.y
        game.visibility[unit.owner].observe(game.world, {point})
        request = controls.request_war_bombardment(*point)
        self.assertIsNotNone(request)
        assert request is not None
        self.assertEqual(request.opponent, rival)
        self.assertEqual(request.target.unit_id, target.id)
        self.assertFalse(game.diplomacy.at_war(unit.owner, rival))
        movement = unit.movement_remaining
        with self.assertRaisesRegex(ValueError, 'Declare war'):
            controls.bombard(*point)
        self.assertEqual((unit.movement_remaining, target.hit_points), (movement, 2))

        target.x += 2
        with self.assertRaisesRegex(ValueError, 'order has changed'):
            controls.confirm_war_bombardment(request)
        self.assertFalse(game.diplomacy.at_war(unit.owner, rival))

        target.x = point[0]
        result = controls.confirm_war_bombardment(request)
        self.assertTrue(game.diplomacy.at_war(unit.owner, rival))
        self.assertEqual(result.hits, 1)
        self.assertEqual((unit.movement_remaining, target.hit_points), (movement - 1, 1))

    def test_explore_is_persistent_and_wake_releases_its_target(self):
        from openciv3.save_codec import decode, encode
        from openciv3.units import Unit
        from openciv3.visibility import TileKnowledge, unit_sight

        game, unit, controls = self.fixture()
        rules = game.scenario.rules
        prototype = rules.units[unit.prototype]
        game.scenario.rules = replace(rules, units=(replace(
            prototype, movement=4, orders=prototype.orders | UnitOrder.EXPLORE),))
        unit.movement_remaining = 4
        tile = game.world.tile_at(unit.x, unit.y)
        self.assertIsNotNone(tile)
        assert tile is not None
        knowledge = TileKnowledge()
        knowledge.observe(game.world, unit_sight(game.world, tile))
        game.visibility[unit.owner] = knowledge
        origin = unit.x, unit.y
        moves = []
        self.assertEqual(controls.toggle_exploration(report_move=moves.append), 'Exploring')
        self.assertEqual(len(moves), 4)
        self.assertEqual(unit.movement_remaining, 0)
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

    def test_peaceful_first_contact_preserves_exploration_and_worker_orders(self):
        for action in ('explore', 'automate'):
            with self.subTest(action=action):
                game, unit, controls = self.fixture()
                rules = game.scenario.rules
                orders = UnitOrder.EXPLORE | UnitOrder.AUTOMATE | UnitOrder.BUILD_ROAD
                game.scenario.rules = replace(rules, units=(replace(rules.units[0], orders=orders),),
                                              worker_jobs=(WorkerJob('Road', '', 6, -1, (), 'BuildRoad'),))
                unit.movement_remaining = 1
                origin = unit.x, unit.y
                first_step = (14, 10)
                destination = (18, 10)
                path = UnitPath(destination, (first_step, (16, 10), destination), True)
                game.world = replace(game.world, tiles=tuple(
                    replace(tile, overlays=Overlay.ROAD if (tile.x, tile.y) == origin else Overlay(0))
                    if (tile.x, tile.y) in (origin, *path.steps) else tile for tile in game.world.tiles))
                game.units.append(replace(unit, id=1, owner=1, x=15, y=11))
                for owner, rival in ((unit.owner, 1), (1, unit.owner)):
                    game.players[owner].contacts.discard(rival)
                    game.diplomacy.relationships.pop((owner, rival), None)
                game.visibility[unit.owner].known.discard(destination)
                moves = []
                if action == 'explore':
                    with patch('openciv3.human_units.plan_exploration_state',
                               return_value=(game, ExplorationPlan(path, 1))):
                        controls.toggle_exploration(report_move=moves.append)
                else:
                    with patch('openciv3.human_units.plan_automated_work', return_value=(AutomatedWorkPlan(path, 0), None)):
                        controls.toggle_worker_automation(report_move=moves.append)

                self.assertEqual(moves[0].contacts, (1,))
                self.assertIn(1, game.players[unit.owner].contacts)
                self.assertEqual(unit.action, action)
                self.assertEqual(controls.controller.ai.plans[unit.id].path.destination, destination)

    def test_selection_cycles_only_owned_living_units(self):
        game,unit,controls = self.fixture()
        game.units.extend((replace(unit,id=100),replace(unit,id=101,owner=0),replace(unit,id=102,hit_points=0)))
        self.assertEqual(controls.select_tile(unit.x,unit.y).id,100)
        self.assertEqual(controls.select_tile(unit.x,unit.y).id,unit.id)
        controls.select_tile(-100,-100)
        self.assertIsNone(controls.current())

    def test_map_activation_keeps_selection_when_a_unit_has_already_moved(self):
        game, first, controls = self.fixture()
        spent = replace(first, id=100, x=first.x + 2, movement_remaining=0,
                        goto_destination=(first.x + 4, first.y))
        game.units.append(spent)
        with self.assertRaisesRegex(ValueError, 'already moved'):
            controls.select_tile(spent.x, spent.y, activate=True)
        self.assertIs(controls.current(), first)
        self.assertEqual(spent.goto_destination, (first.x + 4, first.y))
        with self.assertRaisesRegex(ValueError, 'already moved'):
            controls.activate_stack_unit(spent.x, spent.y, spent.id)
        self.assertIs(controls.current(), first)

        ready = replace(spent, id=101, movement_remaining=1)
        game.units.append(ready)
        self.assertIs(controls.select_tile(spent.x, spent.y, activate=True), ready)
        spent.worker_job = 0
        self.assertIs(controls.select_tile(spent.x, spent.y, activate=True), spent)
        self.assertIsNotNone(spent.worker_job)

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
        for point in ((12, 10), (14, 10), (16, 10)):
            test_combat_strength.CombatStrengthTests().change(game, point, overlays=Overlay.ROAD)
        unit.fortified = True
        start = unit.movement_remaining
        result = controls.move_to(16, 10)
        first, second = result.moves
        self.assertEqual((unit.x, unit.y), (16, 10))
        self.assertAlmostEqual(unit.movement_remaining, start - first.cost - second.cost)
        self.assertEqual((unit.previous_x, unit.previous_y), (14, 10))
        self.assertEqual((first.move_replay.origin, first.move_replay.point), ((12, 10), (14, 10)))
        self.assertEqual((second.move_replay.origin, second.move_replay.point), ((14, 10), (16, 10)))
        self.assertFalse(unit.fortified)
        controls.skip()
        with self.assertRaises(ValueError): controls.move_to(18, 10)

    def test_go_to_resolves_combat_without_reapplying_the_step(self):
        from openciv3.combat import CombatOutcome
        from openciv3.diplomacy import Relationship
        from test_combat import FixedRandom

        game, unit, controls = self.fixture()
        rival = next(player.civilization for player in game.players
                     if player.included and player.civilization not in (0, unit.owner))
        defender = replace(unit, id=game.allocate_unit_id(), owner=rival, hit_points=1, x=14)
        game.units.append(defender)
        game.diplomacy.relationships[unit.owner, rival] = Relationship(at_war=True)
        game.diplomacy.relationships[rival, unit.owner] = Relationship(at_war=True)
        controls.controller.rng = FixedRandom([0, 0.99])

        progress = controls.move_to(14, 10)

        self.assertTrue(progress.cancelled)
        self.assertEqual(progress.stopped.combat.outcome, CombatOutcome.DEFENDER_KILLED)
        self.assertEqual((unit.previous_x, unit.previous_y, unit.x, unit.y), (12, 10, 14, 10))
        self.assertIsNone(unit.goto_destination)
        self.assertNotIn(defender, game.units)

    def test_fortify_capability_wake_and_skip(self):
        game,unit,controls = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],orders=UnitOrder(0)),))
        with self.assertRaises(ValueError): controls.fortify()
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],orders=UnitOrder.FORTIFY),))
        game.unit_sound_cues = []
        unit.facing_override = 'N'
        controls.fortify()
        self.assertTrue(unit.fortified)
        self.assertEqual(unit.facing_override, 'SE')
        controls.wake()
        self.assertFalse(unit.fortified)
        (fortified, action), = game.unit_sound_cues
        self.assertEqual((fortified.id, fortified.fortified, action), (unit.id, True, 'FORTIFY'))
        controls.skip()
        self.assertEqual(unit.movement_remaining,0)
