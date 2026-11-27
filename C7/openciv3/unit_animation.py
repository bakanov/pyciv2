"""Unit poses and frame timing without Godot dependencies."""
from dataclasses import dataclass, field
from math import atan2, pi

from strategy.grid import axis_delta
from .units import Unit, UnitFacing
from .world import WorldMap

JOB_ACTIONS = {'BuildRoad': 'ROAD', 'BuildRailroad': 'ROAD', 'BuildMine': 'MINE',
               'Irrigate': 'IRRIGATE', 'BuildFortress': 'FORTRESS', 'BuildBarricade': 'FORTRESS',
               'ClearForest': 'FOREST', 'ClearWetlands': 'JUNGLE', 'PlantForest': 'PLANT'}
DIRECTIONS = {(0,-2):'N', (1,-1):'NE', (2,0):'E', (1,1):'SE',
              (0,2):'S', (-1,1):'SW', (-2,0):'W', (-1,-1):'NW'}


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
    direction = round(atan2(dy, 2 * dx) / (pi / 4))
    if rotate_before_attack:
        direction -= 2
    return headings[direction % len(headings)]


@dataclass(frozen=True)
class Pose:
    action: str
    started: float
    loops: bool
    transition: bool


MOVE_SECONDS = 0.24


@dataclass(frozen=True)
class UnitMotion:
    started: float
    dx: int
    dy: int

    def progress(self, now: float) -> float:
        return min(1.0, max(0.0, (now - self.started) / MOVE_SECONDS))


@dataclass
class UnitAnimation:
    poses: dict[int, Pose] = field(default_factory=dict)
    positions: dict[int, tuple[int, int]] = field(default_factory=dict)
    runs: dict[int, UnitMotion] = field(default_factory=dict)

    def pose(self, unit: Unit, now: float, job_order: str = '', *, job_animation: str = '') -> Pose:
        action = ''
        if unit.worker_job is not None:
            action = job_animation or JOB_ACTIONS.get(job_order.replace(' ', ''), 'DEFAULT')
        else:
            action = 'FORTIFY' if unit.fortified else 'DEFAULT'
        previous = self.poses.get(unit.id)
        if previous is None or previous.action != action:
            previous = Pose(action, now, unit.worker_job is not None,
                            action == 'FORTIFY' and previous is not None)
            self.poses[unit.id] = previous
        return previous

    def motion(self, unit: Unit, world: WorldMap, now: float, *, animate: bool) -> UnitMotion | None:
        point = unit.x, unit.y
        before = self.positions.get(unit.id)
        self.positions[unit.id] = point
        if not animate:
            self.runs.pop(unit.id, None)
            return None
        if before is not None and before != point:
            dx = axis_delta(unit.x, unit.previous_x, world.width, world.wrap_x)
            dy = axis_delta(unit.y, unit.previous_y, world.height, world.wrap_y)
            if (dx, dy) in DIRECTIONS:
                self.runs[unit.id] = UnitMotion(now, dx, dy)
            else:
                self.runs.pop(unit.id, None)
        run = self.runs.get(unit.id)
        if run is not None and run.progress(now) >= 1:
            self.runs.pop(unit.id, None)
            return None
        return run

    def prune_motion(self, visible: set[int]) -> None:
        self.positions = {key: point for key, point in self.positions.items() if key in visible}
        self.runs = {key: run for key, run in self.runs.items() if key in visible}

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
