import ast
from pathlib import Path
import unittest

from civ.economy import Yield
from civ.interfaces import city_at, idle_workers, units_at, work_area
from openciv3.rules import Yield as RuleYield
import test_turn_phases


class ReusablePackageTests(unittest.TestCase):
    def test_civ_value_is_shared_with_rules(self) -> None:
        self.assertIs(RuleYield, Yield)
        self.assertEqual(Yield(1, 2, 3).shields, 2)

    def test_civ_queries_use_structural_game_models(self) -> None:
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        self.assertIs(city_at(game.cities, city.x, city.y), city)
        occupants = units_at(game.units, city.x, city.y, owner=city.owner)
        self.assertTrue(all(unit.owner == city.owner for unit in occupants))
        self.assertTrue(all(unit.worker_job is None for unit in idle_workers(game.units, city.owner)))
        center = game.world.tile_at(city.x, city.y)
        self.assertIn(center, list(work_area(game.world, city, 1)))

    def test_package_dependencies_point_toward_reusable_layers(self) -> None:
        root = Path(__file__).resolve().parents[1] / "C7"
        for path in (root / "strategy").glob("*.py"):
            tree = ast.parse(path.read_text())
            imports = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                       for alias in node.names}
            imports.update(node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom))
            self.assertFalse(any(name.startswith(("openciv3", "civ3_ai", "civ3_console", "py4godot"))
                                 for name in imports), path)
        for path in (root / "civ").glob("*.py"):
            tree = ast.parse(path.read_text())
            imports = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                       for alias in node.names}
            imports.update(node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom))
            self.assertFalse(any(name.startswith(("openciv3", "civ3_ai", "civ3_console", "py4godot"))
                                 for name in imports), path)
