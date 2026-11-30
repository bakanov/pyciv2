"""Luxury clusters, strategic spacing and terrain-weighted bonus placement."""
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

from strategy.grid import within_rank
from .hydrology import is_water
from strategy.random import MapRandom, seed32, shuffled_indices
from .rules import Resource, ResourceKind
from .world import Tile, WorldMap


class ResourceTerrain(Protocol):
    @property
    def possible_resources(self) -> tuple[int, ...]: ...


def _default_random() -> MapRandom:
    return MapRandom(0)


@dataclass
class _Placement:
    world: WorldMap
    resources: list[Resource]
    terrains: list[ResourceTerrain]
    workable_rank: int
    allowed: list[frozenset[int]] = field(default_factory=list)
    random: MapRandom = field(default_factory=_default_random)
    placed: list[int] = field(default_factory=list)
    continent_sizes: dict[int, int] = field(default_factory=dict)
    order: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.allowed = [frozenset(terrain.possible_resources) for terrain in self.terrains]
        self.random = MapRandom(seed32(self.world.seed + 0x7171))
        self.placed = [tile.resource for tile in self.world.tiles]
        self.continent_sizes = Counter(tile.continent for tile in self.world.tiles)
        self.order = list(range(len(self.world.tiles)))

    def index(self, tile: Tile) -> int:
        return tile.y * (self.world.width // 2) + tile.x // 2

    def next_to_resource(self, tile: Tile) -> bool:
        return any(self.placed[self.index(n)] >= 0 for n in self.world.neighbors(tile))

    def coastal_enough(self, tile: Tile) -> bool:
        return not is_water(tile) or any(not is_water(n) for n in within_rank(self.world, tile, self.workable_rank))

    def appearance(self, resource: int, minimum: int) -> int:
        ratio = self.resources[resource].appearance_ratio
        if ratio == 0:
            ratio = 50 + sum(self.random.next(11) for _ in range(5))
        return max(minimum, self.world.civilization_count * ratio // 100)

    def place_rare(self, resource: int, luxury: bool) -> '_Placement':
        target = self.appearance(resource, 1 if luxury else 2)
        count, continent = 0, -1
        spacing = max(2, min(10, (self.world.height + self.world.width) // (40 if luxury else 30)))
        for index in self.order:
            if count >= target:
                break
            tile = self.world.tiles[index]
            if resource not in self.allowed[tile.overlay_terrain] or self.next_to_resource(tile):
                continue
            if luxury and continent != -1 and tile.continent != continent:
                continue
            if self.continent_sizes[tile.continent] < (81 if luxury else 40):
                continue
            blocked = False
            for other in within_rank(self.world, tile, spacing):
                existing = self.placed[self.index(other)]
                if existing >= 0 and ((luxury and self.resources[existing].kind == ResourceKind.LUXURY and existing != resource)
                                      or (not luxury and existing == resource)):
                    blocked = True
                    break
            if blocked or not self.coastal_enough(tile):
                continue
            self.placed[index] = resource
            count += 1
            if not luxury:
                continue
            continent = tile.continent
            for _ in range(4):
                if count >= target or self.random.next(100) >= 50:
                    break
                candidates = [n for n in self.world.neighbors(tile)
                              if resource in self.allowed[n.overlay_terrain] and n.continent == tile.continent]
                # The original OrderBy(random.Next) consumes one draw per
                # candidate, preserving neighbor order for tied keys.
                if not candidates:
                    break
                neighbor = min(candidates, key=lambda _: self.random.next())
                self.placed[self.index(neighbor)] = resource
                count += 1
        return self

    def place_bonus(self, resource: int) -> tuple['_Placement', bool]:
        for index in self.order:
            tile = self.world.tiles[index]
            if (resource in self.allowed[tile.overlay_terrain] and self.placed[index] < 0
                    and not self.next_to_resource(tile) and self.coastal_enough(tile)):
                self.placed[index] = resource
                return self, True
        return self, False

    def generate(self) -> WorldMap:
        random = self.random
        resources = list(range(len(self.resources)))
        resources = shuffled_indices(random, resources)
        order = shuffled_indices(random, self.order)
        self.random = random
        self.order = order
        for kind in (ResourceKind.LUXURY, ResourceKind.STRATEGIC):
            for resource in resources:
                if self.resources[resource].kind == kind:
                    self = self.place_rare(resource, kind == ResourceKind.LUXURY)
        bonus = [r for r in resources if self.resources[r].kind == ResourceKind.BONUS]
        scores = {r: sum(4 if t in (11, 12, 13) else 1 for t, allowed in enumerate(self.allowed) if r in allowed)
                  for r in bonus}
        placed, maximum = 0, len(self.world.tiles) // 32
        for _ in range(32):
            if placed >= maximum:
                break
            random = self.random
            bonus = shuffled_indices(random, bonus)
            self.random = random
            for resource in bonus:
                score = scores[resource]
                if score == 0:
                    continue
                probability = 16 if score < 2 else 50 if score > 3 else 25
                if self.random.next(100) < probability:
                    bonus_result = self.place_bonus(resource)
                    self = bonus_result[0]
                    if bonus_result[1]:
                        placed += 1
        return replace(self.world, tiles=tuple(replace(t, resource=r) for t, r in zip(self.world.tiles, self.placed)))


def add_resources(world: WorldMap, resources: Sequence[Resource], terrains: Sequence[ResourceTerrain],
                  *, workable_rank: int = 2) -> WorldMap:
    if workable_rank < 0 or world.civilization_count < 0:
        raise ValueError('Invalid resource placement settings')
    if any(t.continent < 0 or not 0 <= t.overlay_terrain < len(terrains)
           or not -1 <= t.resource < len(resources) for t in world.tiles):
        raise ValueError('Resource placement requires labeled continents and valid terrain/resource IDs')
    if any(r.appearance_ratio < 0 for r in resources):
        raise ValueError('Resource appearance ratios must be nonnegative')
    return _Placement(world, list(resources), list(terrains), workable_rank).generate()
