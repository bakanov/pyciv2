"""Citizen mood transitions and city happiness inputs."""
from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .cities import City, CitizenMood
from .city_economy import city_commerce
from .game_state import GameState
from .hydrology import Hydrology
from .trade_network import TradeNetwork
from .unit_entry import can_defend_on_land
from .corruption import corruption_levels


def recalculate_all_moods(game: GameState, *, enter_disorder: bool | None = None) -> None:
    recalculate_all_moods_state(game, enter_disorder=enter_disorder)


def recalculate_all_moods_state(game: GameState, *, enter_disorder: bool | None = None) -> GameState:
    """Refresh all cities using shared inputs, preserving disorder by default."""
    if not game.cities:
        return game
    corruption = corruption_levels(game)
    network = TradeNetwork(game)
    hydro = Hydrology.from_world(game.world)
    for index in range(len(game.cities)):
        city = game.cities[index]
        city, _ = recalculate_moods_state(game, city, corruption[city.id], network.luxury_count(city),
                                           hydro, enter_disorder=enter_disorder)
        game.cities[index] = city
    return game


def first_unhappy_city(game: GameState, owner: int, *, refresh: bool = True) -> City | None:
    """Check the owner's current happiness before a turn is committed."""
    cities = [city for city in game.cities if city.owner == owner and city.size > 0 and not city.is_village]
    if not cities:
        return None
    corruption = corruption_levels(game)
    network = TradeNetwork(game, owner=owner)
    hydro = Hydrology.from_world(game.world)
    for city in cities:
        luxury = network.luxury_count(city)
        unhappy = False
        if refresh:
            unhappy = recalculate_moods(game, city, corruption[city.id], luxury, hydro, enter_disorder=None)
        else:
            moods = laborer_moods(game, city, corruption[city.id], luxury, hydro)
            unhappy = moods.count(CitizenMood.UNHAPPY) > moods.count(CitizenMood.HAPPY)
        if unhappy:
            return city
    return None


def move_resident_moods(moods: list[CitizenMood], count: int, source: CitizenMood,
                        target: CitizenMood) -> tuple[list[CitizenMood], int]:
    moved = 0
    for index, mood in enumerate(moods):
        if moved >= count:
            break
        if mood == source:
            moods[index] = target
            moved += 1
    return moods, moved


def apply_happiness(moods: list[CitizenMood], points: int) -> list[CitizenMood]:
    happy, content, unhappy = CitizenMood.HAPPY, CitizenMood.CONTENT, CitizenMood.UNHAPPY
    moods, moved = move_resident_moods(moods, points, content, happy)
    points -= moved
    moods, moved = move_resident_moods(moods, points // 2, unhappy, happy)
    points -= 2 * moved
    moods, _ = move_resident_moods(moods, points, unhappy, content)
    return moods


def resolve_moods(laborers: int, born_content: int, content_points: int, happy_points: int) -> list[CitizenMood]:
    if laborers < 0 or born_content < 0:
        raise ValueError('Invalid citizen counts')
    happy, content, unhappy = CitizenMood.HAPPY, CitizenMood.CONTENT, CitizenMood.UNHAPPY
    moods = [content] * min(laborers, born_content) + [unhappy] * max(0, laborers - born_content)
    if happy_points >= 0:
        if content_points >= 0:
            moods, _ = move_resident_moods(moods, content_points, unhappy, content)
            moods = apply_happiness(moods, happy_points)
        else:
            moods = apply_happiness(moods, max(0, happy_points + content_points))
            moods, _ = move_resident_moods(moods, max(0, -content_points - happy_points), happy, content)
    elif content_points >= 0:
        moods, _ = move_resident_moods(moods, max(0, -happy_points - content_points), content, unhappy)
        moods, _ = move_resident_moods(moods, max(0, content_points + happy_points), unhappy, content)
    else:
        moods, _ = move_resident_moods(moods, -happy_points, content, unhappy)
    return moods


def luxury_happiness(count: int, marketplace: bool) -> int:
    if count < 0:
        raise ValueError('Luxury count cannot be negative')
    return (count // 2) * ((count + 1) // 2) + (count + 1) // 2 if marketplace else count


def laborer_moods(game: GameState, city: City, corruption: float, luxury_count: int | None = None,
                  hydro: Hydrology | None = None) -> list[CitizenMood]:
    """Calculate current laborer moods in resident order."""
    rules, world = game.scenario.rules, game.world
    if luxury_count is None:
        luxury_count = TradeNetwork(game, owner=city.owner).luxury_count(city)
    player = game.players[city.owner]
    effective = effective_buildings(city, game.cities, game.players, world, rules)
    buildings = [rules.buildings[item.building] for item in effective]
    content = 0
    doubled: set[int] = set()
    center = world.tile_at(city.x, city.y)
    assert center is not None
    for source in game.cities:
        if source.owner != city.owner:
            continue
        for item in source.buildings:
            building = rules.buildings[item.building]
            if building.rendered_obsolete_by in player.known_technologies:
                continue
            if building.doubles_happiness >= 0 and building.effects & BuildingEffect.WONDER:
                doubled.add(building.doubles_happiness)
            change = building.content_faces_all_cities - building.unhappy_faces_all_cities
            if source.id == city.id or not change:
                continue
            if building.effects & BuildingEffect.CONTINENTAL_MOOD_EFFECTS:
                tile = world.tile_at(source.x, source.y)
                assert tile is not None
                if tile.continent != center.continent:
                    continue
            content += change
    content += sum(building.content_faces * (2 if item.building in doubled else 1) - building.unhappy_faces
                   for item, building in zip(effective, buildings, strict=True)
                   if building.rendered_obsolete_by not in player.known_technologies)
    police = sum(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
                 and can_defend_on_land(game, unit) for unit in game.units)
    content += min(rules.governments[player.government].military_police_limit, police)
    happy = city_commerce(game, city, corruption, hydro, respect_disorder=False).happiness
    happy += luxury_happiness(luxury_count, any(b.effects & BuildingEffect.INCREASES_LUXURY_TRADE for b in buildings))
    if city.pop_rush_unhappiness_turns > 0:
        duration = rules.global_rules[0].turn_penalty_for_each_hurry_sacrifice
        if duration <= 0:
            raise ValueError('Hurry sacrifice penalty duration must be positive')
        happy -= (city.pop_rush_unhappiness_turns - 1) // duration + 1
    laborers = sum(rules.citizens[resident.citizen_type].default_citizen for resident in city.residents)
    return resolve_moods(laborers, game.scenario.difficulties[game.difficulty].content_citizens, content, happy)


def recalculate_moods(game: GameState, city: City, corruption: float, luxury_count: int | None = None,
                      hydro: Hydrology | None = None, *, enter_disorder: bool | None = None) -> bool:
    """Update resident moods and report whether unhappy laborers outnumber happy."""
    _, unhappy = recalculate_moods_state(game, city, corruption, luxury_count, hydro,
                                        enter_disorder=enter_disorder)
    return unhappy


def recalculate_moods_state(game: GameState, city: City, corruption: float, luxury_count: int | None = None,
                            hydro: Hydrology | None = None, *,
                            enter_disorder: bool | None = None) -> tuple[City, bool]:
    """Return the updated city, preserving disorder unless the caller resolves it."""
    citizens = game.scenario.rules.citizens
    laborers = [index for index, resident in enumerate(city.residents)
                if citizens[resident.citizen_type].default_citizen]
    moods = laborer_moods(game, city, corruption, luxury_count, hydro)
    for index, mood in zip(laborers, moods, strict=True):
        city.residents[index].mood = mood
    unhappy = moods.count(CitizenMood.UNHAPPY) > moods.count(CitizenMood.HAPPY)
    if city.is_village:
        city.disorder = False
    elif enter_disorder is not None:
        city.disorder = unhappy and enter_disorder
    return city, unhappy
