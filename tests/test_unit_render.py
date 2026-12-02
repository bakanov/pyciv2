from dataclasses import replace
import unittest

from openciv3.map_view import MapCamera
from openciv3.pedia import PediaIcons
from openciv3.unit_render import unit_draws
import test_combat_strength


class UnitRenderTests(unittest.TestCase):
    def fixture(self):
        game,unit = test_combat_strength.CombatStrengthTests().fixture()
        game.units = [unit]
        camera = MapCamera(game.world.width,game.world.height,False,False,800,600)
        camera.center_on(unit.x,unit.y)
        pedia = PediaIcons(unit_animations={game.scenario.rules.units[0].civilopedia_entry:'Spearman'})
        return game,unit,camera,pedia

    def test_only_active_sight_displays_units(self):
        game,unit,camera,pedia = self.fixture()
        draw = unit_draws(game,camera,pedia)[0]
        self.assertEqual((draw.unit,draw.owner,draw.art),(unit.id,unit.owner,'Spearman'))
        self.assertEqual((draw.x,draw.y),camera.screen_position(unit.x,unit.y))
        game.visibility[game.human_player].visible.clear()
        self.assertEqual(unit_draws(game,camera,pedia),[])
        self.assertIn((unit.x,unit.y),game.visibility[game.human_player].known)

    def test_best_defender_stable_ties_and_explicit_selection(self):
        game,unit,camera,pedia = self.fixture()
        other = replace(unit,id=100,hit_points=unit.hit_points+2)
        game.units.append(other)
        self.assertEqual(unit_draws(game,camera,pedia)[0].unit,100)
        self.assertEqual(unit_draws(game,camera,pedia,selected=unit.id)[0].unit,unit.id)
        self.assertEqual(unit_draws(game, camera, pedia, running_units={unit.id})[0].unit, unit.id)
        self.assertEqual(unit_draws(game, camera, pedia, selected=other.id, running_units={unit.id})[0].unit, other.id)
        other.hit_points = unit.hit_points
        self.assertEqual(unit_draws(game,camera,pedia)[0].unit,unit.id)
        self.assertEqual(unit_draws(game,camera,pedia)[0].stack_size,2)

    def test_cargo_is_hidden_unless_selected_and_dead_units_are_excluded(self):
        game,unit,camera,pedia = self.fixture()
        cargo = replace(unit,id=100,hit_points=20,transported_by=unit.id)
        game.units.append(cargo)
        self.assertEqual(unit_draws(game,camera,pedia)[0].unit,unit.id)
        self.assertEqual(unit_draws(game,camera,pedia,selected=100)[0].unit,100)
        cargo.hit_points = 0
        self.assertEqual(unit_draws(game,camera,pedia)[0].stack_size,1)

    def test_foreign_cargo_does_not_reveal_stack_size(self):
        game, carrier, camera, pedia = self.fixture()
        carrier.owner = next(player.civilization for player in game.players
                             if not player.barbarian and player.civilization != game.human_player)
        cargo = replace(carrier, id=100, transported_by=carrier.id)
        game.units.append(cargo)
        draw = unit_draws(game, camera, pedia, selected=cargo.id)[0]
        self.assertEqual((draw.unit, draw.stack_size), (carrier.id, 1))

    def test_wrap_copies_and_zoom_positions(self):
        game,unit,camera,pedia = self.fixture()
        game.world = replace(game.world,wrap_x=True,wrap_y=True)
        camera.viewport_width,camera.viewport_height = 3000,1500
        self.assertGreater(len(unit_draws(game,camera,pedia)),1)
        camera.zoom = 2
        draws = unit_draws(game,camera,pedia)
        self.assertTrue(any((draw.x,draw.y)==camera.screen_position(unit.x,unit.y) for draw in draws))
