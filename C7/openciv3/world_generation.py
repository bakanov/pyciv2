"""Complete terrain-generation pipeline; player/unit setup is a separate step."""
from dataclasses import dataclass, replace

from .binary import Record
from strategy.random import seed32
from .players import Player
from .rules import RuleCatalog, Yield
from .world import OwnerKind, StartingLocation, Tile, WorldMap
from .world_biomes import Temperature, add_biomes
from .world_elevation import WorldAge, add_elevation
from .world_extras import add_barbarian_camps, add_bonus_grassland
from .world_resources import add_resources
from .world_rivers import add_flood_plains, add_rivers
from .world_shape import Landform, ShapeResult, generate_shape
from .world_size import WorldSize
from .world_starts import choose_starts
from .world_textures import assign_textures
from .world_vegetation import FOREST, JUNGLE, MARSH, Climate, VegetationRules, add_vegetation
from .yields import tile_yield


@dataclass(frozen=True)
class WorldSettings:
    size: WorldSize
    seed: int
    landform: Landform = Landform.PANGAEA
    ocean_percent: int = 70
    age: WorldAge = WorldAge.FOUR_BILLION
    climate: Climate = Climate.NORMAL
    temperature: Temperature = Temperature.TEMPERATE
    barbarian_activity: int = 1
    workable_rank: int | None = None
    camp_rank: int | None = None
    max_shape_attempts: int = 30

    @classmethod
    def from_biq(cls, size: WorldSize, seed: int, record: Record) -> 'WorldSettings':
        # WCHR stores the selected value followed by the resolved value.
        climate, activity, landform, coverage, temperature, age = (
            record.integer(offset) for offset in (8, 16, 24, 32, 40, 48))
        return cls(
            size, seed,
            landform=(Landform.ARCHIPELAGO, Landform.CONTINENTS, Landform.PANGAEA)[landform]
            if 0 <= landform <= 2 else Landform.PANGAEA,
            ocean_percent={0: 80, 1: 70, 2: 60}.get(coverage, 70),
            climate=(Climate.ARID, Climate.NORMAL, Climate.WET)[climate] if 0 <= climate <= 2 else Climate.NORMAL,
            temperature=(Temperature.COOL, Temperature.TEMPERATE, Temperature.WARM)[temperature]
            if 0 <= temperature <= 2 else Temperature.TEMPERATE,
            age=WorldAge(age + 3) if 0 <= age <= 2 else WorldAge.FOUR_BILLION,
            barbarian_activity=activity if -1 <= activity <= 3 else 1,
        )

    def validate(self) -> None:
        if (self.landform not in tuple(Landform) or self.age not in tuple(WorldAge)
                or self.climate not in tuple(Climate) or self.temperature not in tuple(Temperature)):
            raise ValueError('Unknown world-generation setting')
        if self.ocean_percent not in (60, 70, 80) or self.barbarian_activity not in (-1, 0, 1, 2, 3):
            raise ValueError('Invalid ocean coverage or barbarian activity')
        if ((self.workable_rank is not None and self.workable_rank < 1)
                or (self.camp_rank is not None and self.camp_rank < 0) or self.max_shape_attempts < 1):
            raise ValueError('Invalid generation radius or attempt limit')
        if (self.size.width < 2 or self.size.height < 2 or self.size.civilization_count < 1
                or self.size.civilization_distance < 0):
            raise ValueError('Invalid generated world size')


@dataclass(frozen=True)
class GeneratedWorld:
    world: WorldMap
    shape_attempts: int
    shape_accepted: bool
    requested_starts: int

    @property
    def complete(self) -> bool:
        """A bounded shape fallback is usable, but missing starts are not."""
        return len(self.world.starts) == self.requested_starts


def generate_terrain(settings: WorldSettings, vegetation: VegetationRules,
                     *, flood_plains: bool = True) -> ShapeResult:
    shape = generate_shape(settings.size, seed32(settings.seed), settings.landform,
                           settings.ocean_percent, max_attempts=settings.max_shape_attempts)
    world = add_elevation(shape.world, settings.age)
    world = add_biomes(world, settings.temperature, settings.climate)
    world = add_rivers(add_vegetation(world, settings.climate, vegetation), settings.ocean_percent)
    return replace(shape, world=add_flood_plains(world) if flood_plains else world)


def generate_world(settings: WorldSettings, rules: RuleCatalog,
                   *, vegetation: VegetationRules | None = None) -> GeneratedWorld:
    settings.validate()
    workable_rank = rules.workable_rank if settings.workable_rank is None else settings.workable_rank
    camp_rank = settings.camp_rank
    if camp_rank is None:
        camp_rank = rules.global_rules[0].max_rank_of_barbarian_camp_tiles if rules.global_rules else 2
    if len(rules.terrains) < 14 or not rules.governments:
        raise ValueError('World generation needs Conquests terrain and government rules')
    government = next((i for i, g in enumerate(rules.governments) if g.default_type), 0)
    neutral = Player(0, True, False, False, government, 0, 0, 0, 0)
    if vegetation is None:
        defaults = VegetationRules()
        forest, jungle, marsh = (
            default if (allowed := rules.terrains[index].allowed_base_terrains) is None else allowed
            for index, default in ((FOREST, defaults.forest), (JUNGLE, defaults.jungle), (MARSH, defaults.marsh)))
        vegetation = VegetationRules(forest, jungle, marsh)
    shape = generate_terrain(settings, vegetation)
    world = add_resources(shape.world, rules.resources, rules.terrains, workable_rank=workable_rank)
    world = add_bonus_grassland(world)
    def neutral_yield(tile: Tile) -> Yield:
        return tile_yield(tile, neutral, None, rules)

    starts = choose_starts(world, rules.resources, rules.terrains, neutral_yield,
                           workable_rank=workable_rank)
    world = replace(world, starts=tuple(StartingLocation(OwnerKind.NONE, -1, x, y) for x, y in starts.points))
    world = add_barbarian_camps(world, rules.resources, settings.barbarian_activity,
                                starts.points, camp_rank=camp_rank)
    world = assign_textures(world)
    return GeneratedWorld(world, shape.attempts, shape.accepted, starts.requested)
