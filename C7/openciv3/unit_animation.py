"""Unit poses and frame timing without Godot dependencies."""
from dataclasses import dataclass, field, replace
from math import atan2, pi
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .game_state import GameState

from strategy.grid_geometry import axis_delta
from .rules import WorkerJob
from .units import Unit, UnitFacing
from .worker_rules import order_key
from .world import WorldMap

JOB_ACTIONS = {'BuildRoad': 'ROAD', 'BuildRailroad': 'ROAD', 'BuildMine': 'MINE',
               'Irrigate': 'IRRIGATE', 'BuildFortress': 'FORTRESS', 'BuildBarricade': 'FORTRESS',
               'ClearForest': 'FOREST', 'ClearWetlands': 'JUNGLE', 'PlantForest': 'PLANT'}
DIRECTIONS = {(0,-2):'N', (1,-1):'NE', (2,0):'E', (1,1):'SE',
              (0,2):'S', (-1,1):'SW', (-2,0):'W', (-1,-1):'NW'}


@dataclass(frozen=True)
class CombatReplay:
    attacker: Unit
    defender: Unit | None
    target: tuple[int, int]
    visible: frozenset[tuple[int, int]]
    health_after_rounds: tuple[tuple[int, int], ...] = ()
    bombarder: Unit | None = None
    defensive_hit: bool = False
    ranged: bool = False
    impact_hits: int = 0
    retreat: tuple[int, int] | None = None
    promoted_unit: Unit | None = None
    captured_ship: int | None = None


type UnitAction = Literal['BUILD', 'DEATH', 'VICTORY']


@dataclass(frozen=True)
class UnitActionReplay:
    unit: Unit
    action: UnitAction

    @property
    def point(self) -> tuple[int, int]:
        return self.unit.x, self.unit.y

    @property
    def visible(self) -> frozenset[tuple[int, int]]:
        return frozenset((self.point,))


@dataclass(frozen=True)
class UnitMoveReplay:
    unit: Unit
    origin: tuple[int, int]
    visible: frozenset[tuple[int, int]]

    @property
    def point(self) -> tuple[int, int]:
        return self.unit.x, self.unit.y

    def matches(self, unit: Unit) -> bool:
        return (unit.id == self.unit.id and unit.owner == self.unit.owner
                and unit.prototype == self.unit.prototype and unit.hit_points > 0
                and unit.transported_by is None and not unit.fortified and unit.worker_job is None
                and (unit.x, unit.y) == self.point and (unit.previous_x, unit.previous_y) == self.origin)


type AnimationReplay = CombatReplay | UnitActionReplay | UnitMoveReplay


def record_unit_action(game: 'GameState', unit: Unit, action: UnitAction) -> UnitActionReplay | None:
    visible = game.visibility[game.human_player].visible
    owned = unit.owner == game.human_player
    if not owned and (unit.x, unit.y) not in visible:
        return None
    return UnitActionReplay(replace(unit), action)


def queue_unit_sound_state(game: 'GameState', unit: Unit, action: str) -> 'GameState':
    """Record a visible action for the graphical game, including instant jobs."""
    cues = game.unit_sound_cues
    if not action or cues is None or game.observer_mode:
        return game
    visible = game.visibility[game.human_player].visible
    if unit.owner == game.human_player or (unit.x, unit.y) in visible or (unit.previous_x, unit.previous_y) in visible:
        pending: list[tuple[Unit, str]] = cues
        pending.append((replace(unit), action))
        game.unit_sound_cues = pending
    return game


def worker_animation(job: WorkerJob) -> str:
    return job.animation or JOB_ACTIONS.get(order_key(job), '')


def record_combat(game: 'GameState', attacker: Unit, defender: Unit | None,
                  target: tuple[int, int], *, ranged: bool = False) -> CombatReplay | None:
    """Snapshot the participants before casualties, movement, or visibility updates."""
    origin = attacker.x, attacker.y
    known = game.visibility[game.human_player].visible
    visible = {point for point in (origin, target) if point in known}
    if attacker.owner == game.human_player:
        visible.add(origin)
    if defender is not None and defender.owner == game.human_player:
        visible.add(target)
    if not visible:
        return None
    return CombatReplay(replace(attacker), replace(defender) if defender is not None else None,
                        target, frozenset(visible), ranged=ranged)


def facing(unit: Unit, world: WorldMap) -> str:
    if unit.facing_override is not None:
        return unit.facing_override
    delta = (axis_delta(unit.x, unit.previous_x, world.width, world.wrap_x),
             axis_delta(unit.y, unit.previous_y, world.height, world.wrap_y))
    return DIRECTIONS.get(delta, 'SE')


def facing_toward(world: WorldMap, origin: tuple[int, int], target: tuple[int, int], *,
                  rotate_before_attack: bool = False) -> UnitFacing:
    dx = axis_delta(target[0], origin[0], world.width, world.wrap_x)
    dy = axis_delta(target[1], origin[1], world.height, world.wrap_y)
    if not dx and not dy:
        return 'SE'
    headings: tuple[UnitFacing, ...] = ('E', 'SE', 'S', 'SW', 'W', 'NW', 'N', 'NE')
    direction = round(atan2(dy, dx) / (pi / 4))
    if rotate_before_attack:
        direction -= 2
    return headings[direction % len(headings)]


@dataclass(frozen=True)
class Pose:
    action: str
    started: float
    loops: bool
    transition: bool


@dataclass
class UnitAnimation:
    poses: dict[int, Pose] = field(default_factory=dict)

    def pose(self, unit: Unit, now: float, job: WorkerJob | None = None) -> Pose:
        job_action = worker_animation(job) if job is not None else ''
        action = job_action or ('FORTIFY' if unit.fortified else 'DEFAULT')
        loops = bool(job_action)
        previous = self.poses.get(unit.id)
        if previous is None or previous.action != action or previous.loops != loops:
            previous = Pose(action, now, loops, action == 'FORTIFY' and previous is not None)
            self.poses[unit.id] = previous
        return previous

    def prune(self, live: set[int]) -> None:
        self.poses = {key: pose for key, pose in self.poses.items() if key in live}


def frame_at(pose: Pose, now: float, frames: int, speed_ms: int, *, animate: bool = True) -> tuple[int, bool]:
    if frames <= 0:
        raise ValueError('Animation must have frames')
    if not animate or (not pose.loops and not pose.transition):
        return frames - 1, False
    index = int(max(0.0, now - pose.started) * 1000 / max(1, speed_ms))
    if pose.loops:
        return index % frames, frames > 1
    return min(index, frames - 1), index < frames - 1
