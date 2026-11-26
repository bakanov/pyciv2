"""Typed tile yield rules replacing Tile_Yield and Lua tile modifiers."""
from collections.abc import Sequence
from math import ldexp

from .building_rules import Building, BuildingEffect
from .cities import City
from .players import Player
from .rules import RuleCatalog, Yield
from .scenario_model import Civilization
from .world import Overlay, Tile


def tile_assignment_score(value: Yield, target_food: int) -> float:
    """Value yields and halve the score for each unit of food shortfall."""
    base = value.food * 40 + value.shields * 50 + value.commerce * 30
    return ldexp(float(base), -max(0, target_food - value.food))


def natural_tile_yield(tile: Tile, terrain: Yield, resource: Yield, river: bool) -> Yield:
    if tile.overlays & Overlay.POLLUTION:
        return Yield(0, 0, 0)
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
               city_buildings: Sequence[Building] = (), river: bool | None = None) -> Yield:
    """Calculate terrain/improvements, then city effects, then government effects.

    The caller supplies freshwater/coastal classification and effective buildings
    for city-context yields. Omitting buildings is the player's tile valuation.
    """
    river_border = bool(tile.river_connections & 0xAA or tile.bonuses & 0xF00) if river is None else river
    terrain = rules.terrains[tile.overlay_terrain]
    government = rules.governments[player.government]
    traits = civilization.traits if civilization is not None else ()
    agricultural = "Agricultural" in traits
    bonus = Yield(0, 0, 0)
    if tile.resource >= 0:
        resource = rules.resources[tile.resource]
        if resource.prerequisite < 0 or resource.prerequisite in player.known_technologies:
            bonus = resource.bonus
    natural = natural_tile_yield(tile, terrain.yields, bonus, river_border)
    food, shields, commerce = natural.food, natural.shields, natural.commerce
    if not tile.overlays & Overlay.POLLUTION:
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
        elif tile.overlay_terrain == 0 and tile.overlays & Overlay.IRRIGATION and agricultural:
            food += 1
        if tile.overlays & (Overlay.IRRIGATION | Overlay.MINE | Overlay.ROAD | Overlay.RAILROAD):
            improvements = terrain.improvements
            development = (improvements.irrigation if tile.overlays & Overlay.IRRIGATION
                           else improvements.mine if tile.overlays & Overlay.MINE else None)
            route = (improvements.railroad if tile.overlays & Overlay.RAILROAD
                     else improvements.road if tile.overlays & Overlay.ROAD else None)
            for improvement in (development, route):
                if improvement is not None:
                    food += improvement.food
                    shields += improvement.shields
                    commerce += improvement.commerce
        if tile.overlays & Overlay.CRATERS:
            food -= 1
        for flag, bonus_yield in terrain.extra_improvement_yields:
            if tile.overlays & flag:
                food += bonus_yield.food
                shields += bonus_yield.shields
                commerce += bonus_yield.commerce
    # Modifiers use the base value before railroad/building/government bonuses.
    base_food, base_commerce = food, commerce
    if tile.overlays & Overlay.RAILROAD and (
            not rules.global_rules or rules.global_rules[0].railroad_development_bonus):
        if tile.overlays & Overlay.IRRIGATION:
            food += 1
        elif tile.overlays & Overlay.MINE:
            shields += 1
    if tile.base_terrain in (11, 12, 13):
        for building in city_buildings:
            if building.rendered_obsolete_by in player.known_technologies:
                continue
            effects = building.water_yield_effects if building.water_yield_effects is not None else building.effects
            if effects & BuildingEffect.INCREASES_FOOD_IN_WATER and base_food > 0:
                food += 1
            if effects & BuildingEffect.INCREASES_SHIELDS_IN_WATER:
                shields += 1
            if effects & BuildingEffect.INCREASES_TRADE_IN_WATER and base_commerce > 0:
                commerce += 1
    if player.golden_age_turns:
        shields += shields > 0
        commerce += commerce > 0
    return apply_government_yield(Yield(food, shields, commerce), tile_penalty=government.tile_penalty,
                                  trade_bonus=government.trade_bonus, base_commerce=base_commerce,
                                  food_exempt=center is not None and agricultural and freshwater)
