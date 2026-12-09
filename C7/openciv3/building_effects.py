"""Effective buildings and their culture contribution, without a script runtime."""
from collections import Counter
from collections.abc import Sequence

from .building_rules import BuildingEffect, is_regular_harbor, is_trade_harbor
from .cities import City, CityBuilding
from .players import Player
from .rules import RuleCatalog
from .world import WorldMap


def effective_buildings(city: City, cities: Sequence[City], players: Sequence[Player],
                        world: WorldMap, rules: RuleCatalog) -> list[CityBuilding]:
    result = list(city.buildings)
    constructed = {item.building for item in city.buildings}
    if any(is_trade_harbor(rules.buildings[index]) for index in constructed):
        # A Trade Harbor already provides the effects of any ordinary Harbor grant.
        harbors = {i for i, building in enumerate(rules.buildings) if is_regular_harbor(building)}
        result = [item for item in result if item.building not in harbors]
        constructed.update(harbors)
    target_tile = world.tile_at(city.x, city.y)
    if target_tile is None:
        raise ValueError("City is outside the map")
    known = players[city.owner].known_technologies
    for source in cities:
        if source.owner != city.owner:
            continue
        for item in source.buildings:
            building = rules.buildings[item.building]
            empire_grant = building.gain_in_every_city
            continental_grant = building.gain_in_every_city_on_continent
            if empire_grant < 0 and continental_grant < 0:
                continue
            if building.rendered_obsolete_by in known or not building.effects & BuildingEffect.WONDER:
                continue
            if continental_grant >= 0:
                source_tile = world.tile_at(source.x, source.y)
                if source_tile is None:
                    raise ValueError("Wonder city is outside the map")
                if source_tile.continent != target_tile.continent:
                    continental_grant = -1
            for granted in (empire_grant, continental_grant):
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


def building_culture_rate(buildings: Sequence[CityBuilding], rules: RuleCatalog, year: int) -> int:
    """Culture per turn from a city's effective buildings, doubled per millennium."""
    return sum(rules.buildings[item.building].culture * (1 << max(0, (year - item.year) // 1000))
               for item in buildings)


def culture_rates(cities: Sequence[City], players: Sequence[Player], world: WorldMap,
                  rules: RuleCatalog, year: int) -> dict[int, int]:
    """Building culture across all cities, including wonder grants."""
    return {city.id: building_culture_rate(effective_buildings(city, cities, players, world, rules), rules, year)
            for city in cities}
