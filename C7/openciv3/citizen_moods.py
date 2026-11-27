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


def recalculate_all_moods(game: GameState, *, enter_disorder: bool | None = False) -> None:
    """Refresh all cities using one network, hydrology, and corruption snapshot."""
    if not game.cities:
        return
    corruption = corruption_levels(game)
    network = TradeNetwork(game)
    hydro = Hydrology.from_world(game.world)
    for city in game.cities:
        recalculate_moods(game, city, corruption[city.id], network.luxury_count(city),
                          hydro, enter_disorder=enter_disorder)


def resolve_moods(laborers: int, born_content: int, content_points: int, happy_points: int) -> list[CitizenMood]:
    if laborers < 0 or born_content < 0:
        raise ValueError('Invalid citizen counts')
    H, C, U = CitizenMood.HAPPY, CitizenMood.CONTENT, CitizenMood.UNHAPPY
    moods = [C] * min(laborers, born_content) + [U] * max(0, laborers - born_content)
    def move_residents(count: int, source: CitizenMood, target: CitizenMood) -> int:
        moved = 0
        for i, mood in enumerate(moods):
            if moved >= count:
                break
            if mood == source:
                moods[i] = target
                moved += 1
        return moved
    def happiness(points: int) -> None:
        points -= move_residents(points, C, H)
        points -= 2 * move_residents(points // 2, U, H)
        move_residents(points, U, C)
    if happy_points >= 0:
        if content_points >= 0:
            move_residents(content_points, U, C)
            happiness(happy_points)
        else:
            happiness(max(0, happy_points + content_points))
            move_residents(max(0, -content_points - happy_points), H, C)
    elif content_points >= 0:
        move_residents(max(0, -happy_points - content_points), C, U)
        move_residents(max(0, content_points + happy_points), U, C)
    else:
        move_residents(-happy_points, C, U)
    return moods


def luxury_happiness(count: int, marketplace: bool) -> int:
    if count < 0:
        raise ValueError('Luxury count cannot be negative')
    return (count // 2) * ((count + 1) // 2) + (count + 1) // 2 if marketplace else count


def recalculate_moods(game: GameState, city: City, corruption: float, luxury_count: int | None = None,
                      hydro: Hydrology | None = None, *, enter_disorder: bool | None = False) -> bool:
    """Update resident moods; return whether unhappy laborers outnumber happy.

    Luxury access defaults to a fresh trade network. Batch callers can supply
    the distinct luxury count from one shared snapshot. Callers choose whether an
    unhappy result enters disorder. Pass None to leave the current disorder state intact.
    """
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
        tile = world.tile_at(source.x, source.y)
        assert tile is not None
        for item in source.buildings:
            building = rules.buildings[item.building]
            if building.rendered_obsolete_by in player.known_technologies:
                continue
            if building.effects & BuildingEffect.WONDER and building.doubles_happiness >= 0:
                doubled.add(building.doubles_happiness)
            if source.id == city.id:
                continue
            if building.effects & BuildingEffect.CONTINENTAL_MOOD_EFFECTS and tile.continent != center.continent:
                continue
            content += building.content_faces_all_cities - building.unhappy_faces_all_cities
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
    laborers = [resident for resident in city.residents if rules.citizens[resident.citizen_type].default_citizen]
    moods = resolve_moods(len(laborers), game.scenario.difficulties[game.difficulty].content_citizens, content, happy)
    for resident, mood in zip(laborers, moods):
        resident.mood = mood
    unhappy = moods.count(CitizenMood.UNHAPPY) > moods.count(CitizenMood.HAPPY)
    if enter_disorder is not None:
        city.disorder = unhappy and enter_disorder
    return unhappy
