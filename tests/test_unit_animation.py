from dataclasses import replace
import unittest

from openciv3.unit_animation import UnitAnimation, Pose, facing, facing_toward, frame_at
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

    def test_movement_interpolates_once_and_honors_wrapping(self):
        game, unit, _ = test_human_units.HumanUnitTests().fixture()
        world = replace(game.world, wrap_x=True)
        tracker = UnitAnimation()
        unit.x = world.width - 2
        self.assertIsNone(tracker.motion(unit, world, 0, animate=True))
        unit.previous_x, unit.previous_y = unit.x, unit.y
        unit.x = 0
        motion = tracker.motion(unit, world, 1, animate=True)
        self.assertIsNotNone(motion)
        assert motion is not None
        self.assertEqual((motion.dx, motion.dy), (2, 0))
        self.assertAlmostEqual(motion.progress(1.12), 0.5)
        self.assertIs(tracker.motion(unit, world, 1.12, animate=True), motion)
        self.assertIsNone(tracker.motion(unit, world, 1.25, animate=True))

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
        pose = tracker.pose(unit,1,'Build Railroad')
        self.assertEqual(pose.action,'ROAD')
        self.assertTrue(pose.loop)
        self.assertEqual(tracker.pose(unit,2,'Clear Forest').action,'FOREST')
        unit.worker_job = None
        self.assertEqual(tracker.pose(unit,3).action,'DEFAULT')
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
