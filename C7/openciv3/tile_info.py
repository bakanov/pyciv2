"""Tile inspection that respects exploration and resource knowledge."""
from dataclasses import dataclass, replace

from .game_state import GameState
from .hydrology import Hydrology, river_edges
from .rules import Yield
from .scenario_model import REVERSE_CAPTURE_THE_FLAG, VICTORY_POINT_SCORING
from .world import Overlay
from .yields import tile_yield

_IMPROVEMENT_LABELS = (
    (Overlay.ROAD, 'Road'), (Overlay.COBBLESTONE_ROAD, 'Cobblestone Road'),
    (Overlay.RAILROAD, 'Railroad'), (Overlay.MINE, 'Mine'),
    (Overlay.IRRIGATION, 'Irrigation'), (Overlay.FORTRESS, 'Fortress'),
    (Overlay.BARRICADE, 'Barricade'), (Overlay.AIRFIELD, 'Airfield'),
    (Overlay.RADAR_TOWER, 'Radar tower'), (Overlay.OUTPOST, 'Outpost'),
    (Overlay.BARBARIAN_CAMP, 'Barbarian camp'), (Overlay.POLLUTION, 'Pollution'),
    (Overlay.CRATERS, 'Craters'),
)


@dataclass(frozen=True)
class TileInformation:
    terrain: str
    overlay: str = ''
    resource: str = ''
    yields: Yield | None = None
    notes: tuple[str, ...] = ()


def tile_information(game: GameState, x: int, y: int, *, observer: bool = False) -> TileInformation:
    tile = game.world.tile_at(x, y)
    knowledge = game.visibility[game.human_player]
    if tile is None or (not observer and (tile.x, tile.y) not in knowledge.known):
        return TileInformation('')
    point = (tile.x, tile.y)
    rules = game.scenario.rules
    player = game.players[game.human_player]
    fogged = not observer and point not in knowledge.visible
    if fogged:
        tile = replace(tile, overlay_terrain=knowledge.known_terrain.get(point, tile.base_terrain),
                       overlays=knowledge.known_overlays.get(point, Overlay(0)))
    terrain = rules.terrains[tile.base_terrain].name
    overlay = rules.terrains[tile.overlay_terrain].name if tile.overlay_terrain != tile.base_terrain else ''
    resource_name = ''
    lines: list[str] = []
    flags = game.scenario.options.victory_flags
    if tile.victory_point and flags & (VICTORY_POINT_SCORING | REVERSE_CAPTURE_THE_FLAG):
        lines.append('Victory location · Treasure delivery' if flags & REVERSE_CAPTURE_THE_FLAG else 'Victory location')
    if fogged:
        lines.append('Outside current sight')
    if tile.resource >= 0:
        resource = rules.resources[tile.resource]
        if observer or resource.prerequisite < 0 or resource.prerequisite in player.known_technologies:
            resource_name = resource.name
    overlays = tile.active_overlays
    improvements: list[str] = []
    for flag, label in _IMPROVEMENT_LABELS:
        if overlays & flag:
            improvements.append(label)
    if (tile.ruin > 0 if observer else point in knowledge.known_ruins):
        improvements.append('Ruins')
    if improvements:
        lines.append('Improvements: ' + ', '.join(improvements))
    if (not fogged and tile.overlays & (Overlay.AIRFIELD | Overlay.RADAR_TOWER | Overlay.OUTPOST)
            and tile.installation_owner is not None
            and 0 <= tile.installation_owner < len(game.scenario.civilizations)):
        lines.append(f'Installation owner: {game.scenario.civilizations[tile.installation_owner].name}')
    if not fogged and tile.colony >= 0:
        owner = game.scenario.colony_owners(game.world).get(point)
        if owner is not None:
            lines.append(f'Colony owner: {game.scenario.civilizations[owner].name}')
    city = None if fogged else next((city for city in game.cities if (city.x, city.y) == point and city.size), None)
    civilizations = game.scenario.civilizations
    civilization = civilizations[player.civilization if city is None else city.owner]
    coastal = (city is not None and 'Seafaring' in civilization.traits
               and Hydrology.from_world(game.world).coastal(game.world, tile))
    value = tile_yield(tile, player, civilization, rules, center=city, coastal=coastal,
                       river=bool(river_edges(game.world, tile)), base_only=True,
                       for_village=city is not None and game.uses_village_economy(city))
    if observer:
        if city is not None:
            lines.append(f'{city.name} ({civilizations[city.owner].name})')
        units: dict[tuple[int, str], int] = {}
        for unit in game.units:
            if (unit.x, unit.y) == point and unit.hit_points > 0:
                key = (unit.owner, unit.name)
                units[key] = units.get(key, 0) + 1
        for (owner, name), count in units.items():
            lines.append(f'{count} × {name} ({civilizations[owner].name})')
    return TileInformation(terrain, overlay, resource_name, value, tuple(lines))
