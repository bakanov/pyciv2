"""Effective buildings and their culture contribution, without a script runtime."""
from collections import Counter
from collections.abc import Sequence

from .building_rules import BuildingEffect
from .cities import City, CityBuilding
from .players import Player
from .rules import RuleCatalog
from .world import WorldMap


def effective_buildings(city: City, cities: Sequence[City], players: Sequence[Player],
                        world: WorldMap, rules: RuleCatalog) -> list[CityBuilding]:
    result = list(city.buildings)
    constructed = {item.building for item in city.buildings}
    target_tile = world.tile_at(city.x, city.y)
    if target_tile is None:
        raise ValueError("City is outside the map")
    for source in cities:
        if source.owner != city.owner:
            continue
        source_tile = world.tile_at(source.x, source.y)
        if source_tile is None:
            raise ValueError("Wonder city is outside the map")
        for item in source.buildings:
            building = rules.buildings[item.building]
            if not building.effects & BuildingEffect.WONDER:
                continue
            if building.rendered_obsolete_by in players[city.owner].known_technologies:
                continue
            grants = [building.gain_in_every_city]
            if source_tile.continent == target_tile.continent:
                grants.append(building.gain_in_every_city_on_continent)
            for granted in grants:
                if granted < 0 or granted in constructed:
                    continue
                if granted >= len(rules.buildings):
                    raise ValueError(f"Wonder grants invalid building {granted}")
                # Match the existing engine: only constructed buildings suppress
                # grants; each active wonder contributes its own virtual entry.
                result.append(CityBuilding(granted, item.built_by, item.year))
    return result


SPACE_RACE_VICTORY = 1 << 1


def spaceship_requirements(rules: RuleCatalog) -> dict[int, int]:
    configured = rules.global_rules[0].spaceship_parts if rules.global_rules else ()
    if configured:
        return {part: count for part, count in enumerate(configured) if count > 0}
    # The packaged legacy catalog identifies parts by index without a quota table.
    return {building.spaceship_part: 1 for building in rules.buildings if building.spaceship_part >= 0}


def spaceship_parts_built(rules: RuleCatalog, cities: Sequence[City]) -> Counter[int]:
    return Counter(part for city in cities for item in city.buildings
                   if (part := rules.buildings[item.building].spaceship_part) >= 0)


def culture_rates(cities: Sequence[City], players: Sequence[Player], world: WorldMap,
                  rules: RuleCatalog, year: int) -> dict[int, int]:
    """Building culture, including wonder grants and millennial age doubling.

    Wealth has no culture yield. Add custom culture inflows here when their
    configurable behavior registration is migrated.
    """
    return {city.id: sum(rules.buildings[item.building].culture * (1 << max(0, (year - item.year) // 1000))
                        for item in effective_buildings(city, cities, players, world, rules))
            for city in cities}
