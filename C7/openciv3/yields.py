"""Typed tile yield rules replacing Tile_Yield and Lua tile modifiers."""
from collections.abc import Sequence
from math import ldexp

from .building_rules import Building, BuildingEffect
from .cities import City
from .players import Player
from .rules import RuleCatalog, Yield
from .scenario_model import Civilization
from .world import ROAD_SURFACES, Overlay, Tile


_NO_YIELD = Yield(0, 0, 0)


def tile_assignment_score(value: Yield, target_food: int) -> float:
    """Value yields and halve the score for each unit of food shortfall."""
    base = value.food * 40 + value.shields * 50 + value.commerce * 30
    return ldexp(float(base), -max(0, target_food - value.food))


def natural_tile_yield(tile: Tile, terrain: Yield, resource: Yield, river: bool) -> Yield:
    if int(tile.overlays) & Overlay.POLLUTION.value:
        return _NO_YIELD
    return Yield(terrain.food + resource.food,
                 terrain.shields + resource.shields + (tile.overlay_terrain == 2 and tile.bonus_grassland),
                 terrain.commerce + resource.commerce + river)


def apply_government_yield(value: Yield, *, tile_penalty: bool, trade_bonus: bool,
                           base_commerce: int, food_exempt: bool = False) -> Yield:
    food, shields, commerce = value.food, value.shields, value.commerce
    if tile_penalty:
        food -= not food_exempt and food > 2
        shields -= shields > 2
        commerce -= commerce > 2
    commerce += trade_bonus and base_commerce > 0
    return Yield(food, shields, commerce)


def tile_yield(tile: Tile, player: Player, civilization: Civilization | None, rules: RuleCatalog,
               *, center: City | None = None, freshwater: bool = False, coastal: bool = False,
               city_buildings: Sequence[Building] = (), river: bool | None = None,
               base_only: bool = False, apply_tile_penalty: bool = True, for_village: bool = False) -> Yield:
    """Calculate terrain/improvements, then city effects, then government effects.

    The caller supplies freshwater/coastal classification and effective buildings
    for city-context yields. Terrain Info uses the base value before modifiers.
    """
    river_border = bool(tile.river_connections & 0xAA or tile.bonuses & 0xF00) if river is None else river
    terrain = rules.terrains[tile.overlay_terrain]
    traits = civilization.traits if civilization is not None else ()
    agricultural = "Agricultural" in traits
    bonus = _NO_YIELD
    if tile.resource >= 0:
        resource = rules.resources[tile.resource]
        if resource.prerequisite < 0 or resource.prerequisite in player.known_technologies:
            bonus = resource.bonus
    natural = natural_tile_yield(tile, terrain.yields, bonus, river_border)
    food, shields, commerce = natural.food, natural.shields, natural.commerce
    # These are flag tests. Integer masks avoid constructing intermediate enums
    # for each tile in citizen assignment and settlement scoring.
    overlays = int(tile.overlays)
    irrigated = bool(overlays & Overlay.IRRIGATION.value)
    mined = bool(overlays & Overlay.MINE.value)
    road = bool(overlays & ROAD_SURFACES.value)
    railroad = bool(overlays & Overlay.RAILROAD.value)
    if not overlays & Overlay.POLLUTION.value:
        if center is not None:
            limits = rules.global_rules[0]
            size_level = 1 if center.size <= limits.maximum_level1_city_size else 2 if center.size <= limits.maximum_level2_city_size else 3
            food = 3 if agricultural else 2
            shields = size_level + bonus.shields
            if size_level == 3 and "Industrious" in traits:
                shields += 1
            commerce = size_level + river_border + bonus.commerce
            if "Commercial" in traits and size_level > 1:
                commerce += size_level
            if center.capital:
                commerce = max(4, commerce)
            if coastal and "Seafaring" in traits:
                commerce += 1
        elif tile.overlay_terrain == 0 and irrigated and agricultural:
            food += 1
        if irrigated or mined or road or railroad:
            improvements = terrain.improvements
            development = improvements.irrigation if irrigated else improvements.mine if mined else None
            route = improvements.railroad if railroad else improvements.road if road else None
            for improvement in (development, route):
                if improvement is not None:
                    food += improvement.food
                    shields += improvement.shields
                    commerce += improvement.commerce
        if overlays & Overlay.CRATERS.value:
            food -= 1
        for flag, bonus_yield in terrain.extra_improvement_yields:
            if overlays & int(flag):
                food += bonus_yield.food
                shields += bonus_yield.shields
                commerce += bonus_yield.commerce
    if base_only:
        return Yield(food, 0 if for_village else shields, commerce)
    # Modifiers use the base value before railroad/building/government bonuses.
    base_food, base_commerce = food, commerce
    water = tile.base_terrain in (11, 12, 13)
    if railroad and (not rules.global_rules or rules.global_rules[0].railroad_development_bonus):
        if irrigated:
            food += 1
        elif mined:
            shields += 1
    for building in city_buildings:
        if building.rendered_obsolete_by in player.known_technologies:
            continue
        if int(building.effects) & BuildingEffect.INCREASED_TRADE.value and base_commerce > 0:
            commerce += 1
        if water:
            effects = int(building.water_yield_effects if building.water_yield_effects is not None else building.effects)
            if effects & BuildingEffect.INCREASES_FOOD_IN_WATER.value and base_food > 0:
                food += 1
            if effects & BuildingEffect.INCREASES_SHIELDS_IN_WATER.value:
                shields += 1
            if effects & BuildingEffect.INCREASES_TRADE_IN_WATER.value and base_commerce > 0:
                commerce += 1
    if player.golden_age_turns:
        shields += shields > 0
        commerce += commerce > 0
    government = rules.governments[player.government]
    return apply_government_yield(Yield(food, 0 if for_village else shields, commerce),
                                  tile_penalty=government.tile_penalty and apply_tile_penalty,
                                  trade_bonus=government.trade_bonus, base_commerce=base_commerce,
                                  food_exempt=center is not None and agricultural and freshwater)
