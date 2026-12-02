"""Set up reproducible battles using original Rise of Rome unit types and art."""
from dataclasses import replace
from random import Random

from openciv3.hydrology import is_water
from openciv3.runtime import services
from openciv3.turn_controller import TurnController
from openciv3.unit_rules import UnitAbility, UnitDomain
from openciv3.visibility import update_visibility
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.core import Vector2


class CombatRandom(Random):
    def __init__(self) -> None:
        super().__init__(7)
        self.draws = iter((0.99, 0.0, 0.0, 0.99, 0.99, 0.0, 0.0))

    def random(self) -> float:
        return next(self.draws, 0.0)


@gdclass
class CombatVisualSmoke(Node):
    _attackers: list[int]
    _defenders: list[int]
    _targets: list[tuple[int, int]]
    _steps: list[tuple[int, int]]
    _bombard_rival: int

    def prepare(self) -> None:
        runtime = services()
        game = runtime.pending_game
        assert game is not None
        runtime.settings.set('Preferences', 'AnimateUnits', True)
        owner = game.human_player
        rules = game.scenario.rules
        soldier = next(unit for unit in game.units if unit.owner == owner and unit.name == 'Legionary I')
        artillery = next(index for index, kind in enumerate(rules.units) if kind.name == 'Catapult')
        self._bombard_rival = next(player.civilization for player in game.players
                                   if player.included and not player.barbarian and player.civilization != owner
                                   and not game.diplomacy.at_war(owner, player.civilization)
                                   and not game.diplomacy.locked_peace(owner, player.civilization))
        guns = replace(rules.units[artillery], abilities=rules.units[artillery].abilities | UnitAbility.LETHAL_LAND_BOMBARDMENT)
        game.scenario.rules = replace(rules, units=(*rules.units[:artillery], guns, *rules.units[artillery + 1:]))
        barbarian = rules.global_rules[0].basic_barbarian_unit_type
        centers = {(city.x, city.y) for city in game.cities}
        self._attackers, self._defenders, self._targets, self._steps = [], [], [], []
        cities = [city for city in game.cities if city.owner == owner][:3]
        assert len(cities) == 3
        units = []
        for index, city in enumerate(cities):
            origin = game.world.tile_at(city.x, city.y)
            assert origin is not None
            target = next(tile for tile in game.world.neighbors(origin) if not is_water(tile)
                          and not rules.terrains[tile.base_terrain].impassable and (tile.x, tile.y) not in centers)
            attacker_kind = soldier.prototype if index < 2 else artillery
            assert rules.units[attacker_kind].domain == UnitDomain.LAND
            attacker = replace(soldier, id=game.allocate_unit_id(), prototype=attacker_kind,
                               name=rules.units[attacker_kind].name, x=city.x, y=city.y,
                               previous_x=city.x, previous_y=city.y, hit_points=2 if index == 0 else 1,
                               experience=1, fortified=False, movement_remaining=1.0)
            defender_owner = 0 if index < 2 else self._bombard_rival
            defender = replace(attacker, id=game.allocate_unit_id(), prototype=barbarian, owner=defender_owner,
                               nationality=defender_owner,
                               name=rules.units[barbarian].name, x=target.x, y=target.y,
                               previous_x=target.x, previous_y=target.y, hit_points=1)
            units.extend((attacker, defender))
            self._attackers.append(attacker.id)
            self._defenders.append(defender.id)
            self._targets.append((target.x, target.y))
            self._steps.append((target.x - origin.x, target.y - origin.y))
        game.units = units
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility)
        runtime.pending_controller = TurnController(game, CombatRandom())

    def attacker(self, index: int) -> int:
        return self._attackers[index]

    def defender(self, index: int) -> int:
        return self._defenders[index]

    def direction(self, index: int) -> Vector2:
        return Vector2.new3(*self._steps[index])

    def target(self, index: int) -> Vector2:
        return Vector2.new3(*self._targets[index])

    def alive(self, unit_id: int) -> bool:
        game = services().pending_game
        assert game is not None
        return any(unit.id == unit_id for unit in game.units)

    def bombard_rival_name(self) -> str:
        game = services().pending_game
        assert game is not None
        return game.scenario.civilizations[self._bombard_rival].name

    def bombard_war_declared(self) -> bool:
        game = services().pending_game
        assert game is not None
        return game.diplomacy.at_war(game.human_player, self._bombard_rival)
