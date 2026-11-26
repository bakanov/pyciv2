"""Structural contracts for maps, settlements, resources, and unit work."""
from collections.abc import Iterator, Mapping, Sequence
from typing import Protocol, TypeVar

from strategy.grid import GridMap

from .economy import Yield


class Tile(Protocol):
    @property
    def x(self) -> int: ...

    @property
    def y(self) -> int: ...

    @property
    def resource(self) -> int: ...


class Player(Protocol):
    civilization: int
    human: bool
    defeated: bool


class City(Protocol):
    id: int
    owner: int
    name: str
    x: int
    y: int

    @property
    def size(self) -> int: ...


class Unit(Protocol):
    id: int
    owner: int
    name: str
    x: int
    y: int
    movement_remaining: float
    worker_job: int | None
    worker_progress: float


class Resource(Protocol):
    name: str
    prerequisite: int
    bonus: Yield


class WorkOrder(Protocol):
    name: str
    turns_to_complete: int
    required_resources: tuple[int, ...]
    order: str
    animation: str


class RuleSet(Protocol):
    @property
    def resources(self) -> Sequence[Resource]: ...

    @property
    def worker_jobs(self) -> Sequence[WorkOrder]: ...


class Game(Protocol):
    @property
    def world(self) -> GridMap[Tile]: ...

    @property
    def players(self) -> Sequence[Player]: ...

    @property
    def cities(self) -> Sequence[City]: ...

    @property
    def units(self) -> Sequence[Unit]: ...

    @property
    def ownership(self) -> Mapping[tuple[int, int], int]: ...


TileT = TypeVar("TileT", bound=Tile)
CityT = TypeVar("CityT", bound=City)
UnitT = TypeVar("UnitT", bound=Unit)


def city_at(cities: Sequence[CityT], x: int, y: int) -> CityT | None:
    return next((city for city in cities if (city.x, city.y) == (x, y)), None)


def units_at(units: Sequence[UnitT], x: int, y: int, *, owner: int | None = None) -> tuple[UnitT, ...]:
    return tuple(unit for unit in units if (unit.x, unit.y) == (x, y)
                 and (owner is None or unit.owner == owner))


def idle_workers(units: Sequence[UnitT], owner: int) -> tuple[UnitT, ...]:
    """Units that can accept a new work assignment, independent of job rules."""
    return tuple(unit for unit in units if unit.owner == owner and unit.worker_job is None
                 and unit.movement_remaining > 0)


def work_area(world: GridMap[TileT], city: City, radius: int) -> Iterator[TileT]:
    """Candidate tiles for citizens or workers, ordered near to far."""
    from strategy.grid import within_rank

    center = world.tile_at(city.x, city.y)
    if center is not None:
        yield from within_rank(world, center, radius)


def visible_resource(resource: Resource, known_technologies: set[int]) -> bool:
    return resource.prerequisite < 0 or resource.prerequisite in known_technologies
