from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from Map.UnitPlayback import plan_combat_playback
from openciv3.game_state import GameState
from openciv3.media import MediaCatalog
from openciv3.rules import WorkerJob
from openciv3.scenario_model import ScenarioDefinition
from openciv3.settings import Settings
from openciv3.unit_animation import CombatReplay, UnitAnimation, Pose, facing, facing_toward, frame_at
from openciv3.unit_media import UnitMedia
import test_human_units


class UnitAnimationTests(unittest.TestCase):
    def test_static_and_looping_frame_timing(self):
        self.assertEqual(frame_at(Pose('DEFAULT',0,False,False),1,5,100),(4,False))
        pose = Pose('MINE',1,True,False)
        self.assertEqual(frame_at(pose,1,4,100),(0,True))
        self.assertEqual(frame_at(pose,1.25,4,100),(2,True))
        self.assertEqual(frame_at(pose,1.5,4,100),(1,True))
        self.assertEqual(frame_at(pose,0,4,100),(0,True))
        with self.assertRaises(ValueError): frame_at(pose,1,0,100)

    def test_wrapped_movement_keeps_the_canonical_destination(self):
        game, unit, controls = test_human_units.HumanUnitTests().fixture()
        game.world = replace(game.world, wrap_x=True)
        unit.x = game.world.width - 2
        unit.movement_remaining = 2
        result = controls.move_step(game.world.width, unit.y)
        self.assertEqual((unit.x, unit.y), (0, 10))
        self.assertEqual(unit.movement_remaining, 2 - result.cost)
        replay = result.move_replay
        self.assertIsNotNone(replay)
        self.assertEqual((replay.origin, replay.point), ((game.world.width - 2, 10), (0, 10)))
        self.assertEqual(facing(replay.unit, game.world), 'E')

    def test_disabled_animations_use_static_pose(self):
        pose = Pose('ROAD', 0, True, False)
        self.assertEqual(frame_at(pose, 0, 4, 100, animate=False), (3, False))
        self.assertEqual(frame_at(pose, 0, 4, 100), (0, True))

    def test_fortify_transition_finishes_and_initial_fortified_pose_is_static(self):
        game,unit,_ = test_human_units.HumanUnitTests().fixture()
        tracker = UnitAnimation()
        tracker.pose(unit,0)
        unit.fortified = True
        pose = tracker.pose(unit,1)
        self.assertTrue(pose.transition)
        self.assertEqual(frame_at(pose,1.15,4,100),(1,True))
        self.assertEqual(frame_at(pose,2,4,100),(3,False))
        self.assertIs(tracker.pose(unit,3),pose)
        self.assertFalse(UnitAnimation().pose(unit,0).transition)

    def test_worker_actions_wake_and_removed_units(self):
        game,unit,_ = test_human_units.HumanUnitTests().fixture()
        tracker = UnitAnimation()
        unit.worker_job = 0
        job = WorkerJob('Railroad', 'TFRM_Railroad', 1, -1, (), 'Build Railroad')
        pose = tracker.pose(unit,1,job)
        self.assertEqual(pose.action,'ROAD')
        self.assertTrue(pose.loops)
        self.assertEqual(tracker.pose(unit,2,replace(job, order='Build Barricades')).action,'FORTRESS')
        self.assertEqual(tracker.pose(unit,3,replace(job, order='Clear Jungle')).action,'JUNGLE')
        self.assertEqual(tracker.pose(unit,4,replace(job, order='Clear Forest')).action,'FOREST')
        idle = tracker.pose(unit,5,replace(job, order='Clear Pollution'))
        self.assertEqual((idle.action, idle.loops), ('DEFAULT', False))
        unit.worker_job = None
        self.assertEqual(tracker.pose(unit,6).action,'DEFAULT')
        tracker.prune(set())
        self.assertEqual(tracker.poses,{})

    def test_facing_handles_all_directions_and_world_wrap(self):
        game,unit,_ = test_human_units.HumanUnitTests().fixture()
        unit.previous_x,unit.previous_y = 10,10
        for (dx,dy),direction in (((0,-2),'N'),((1,-1),'NE'),((2,0),'E'),((1,1),'SE'),
                                  ((0,2),'S'),((-1,1),'SW'),((-2,0),'W'),((-1,-1),'NW')):
            unit.x,unit.y = 10+dx,10+dy
            self.assertEqual(facing(unit,game.world),direction)
        world = replace(game.world,wrap_x=True)
        unit.previous_x,unit.previous_y = world.width-2,10
        unit.x,unit.y = 0,10
        self.assertEqual(facing(unit,world),'E')

    def test_broadside_attack_rotates_after_resolving_wrap(self):
        game, _, _ = test_human_units.HumanUnitTests().fixture()
        world = replace(game.world, wrap_x=True)
        attacker, defender = (world.width - 2, 10), (0, 10)
        self.assertEqual(facing_toward(world, attacker, defender), 'E')
        self.assertEqual(facing_toward(world, attacker, defender, rotate_before_attack=True), 'N')
        self.assertEqual(facing_toward(world, defender, attacker, rotate_before_attack=True), 'S')
        self.assertEqual(facing_toward(world, (10, 10), (11, 13)), 'S')
        self.assertEqual(facing_toward(world, (10, 10), (14, 12)), 'SE')

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_wwii_battleship_uses_distinct_melee_and_bombardment_facings(self):
        project = Path(__file__).resolve().parents[1] / 'C7'
        root = Path(os.environ['OPENCIV3_TEST_MEDIA'])
        conquests = root / 'Conquests'
        draft = ScenarioDefinition.load(conquests / 'Conquests/9 WWII in the Pacific.biq',
                                        conquests / 'conquests.biq')
        draft.select('United States', 'Monarch')
        game = GameState.from_scenario(draft)
        attacker = next(unit for unit in game.units if unit.name == 'BB Pennsylvania')
        defender = next(unit for unit in game.units if unit.name == 'BB Hiei')
        origin = attacker.x, attacker.y
        with TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / 'settings.ini')
            settings.set('locations', 'civ3InstallDir', str(root))
            catalog = MediaCatalog(project, settings)
            catalog.mod_paths = list(draft.options.mod_paths)
            media = UnitMedia(catalog)

            melee_target = origin[0], origin[1] + 2
            melee = CombatReplay(attacker, replace(defender, x=melee_target[0], y=melee_target[1]),
                                 melee_target, frozenset((origin, melee_target)),
                                 health_after_rounds=((attacker.hit_points, 1),))
            attack, defense = plan_combat_playback(game, melee, media)[0].units
            self.assertEqual((attack.direction, defense.direction), ('E', 'W'))

            target = origin[0] + 1, origin[1] + 3
            bombard = CombatReplay(attacker, replace(defender, x=target[0], y=target[1], facing_override='SW'),
                                   target, frozenset((origin, target)),
                                   health_after_rounds=((attacker.hit_points, 0),), ranged=True, impact_hits=1)
            firing, _, ending = plan_combat_playback(game, bombard, media)
            self.assertEqual((firing.units[0].action, firing.units[0].direction), ('ATTACK1', 'S'))
            casualty = next(sprite for sprite in ending.units if sprite.unit.id == defender.id)
            self.assertEqual((casualty.action, casualty.direction), ('DEATH', 'SW'))
