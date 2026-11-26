"""Tile inspection that respects exploration and resource knowledge."""
from dataclasses import replace

from .game_state import GameState
from .scenario_model import VICTORY_POINT_SCORING
from .world import Overlay

_IMPROVEMENT_LABELS = (
    (Overlay.ROAD, 'Road'), (Overlay.RAILROAD, 'Railroad'), (Overlay.MINE, 'Mine'),
    (Overlay.IRRIGATION, 'Irrigation'), (Overlay.FORTRESS, 'Fortress'),
    (Overlay.BARRICADE, 'Barricade'), (Overlay.AIRFIELD, 'Airfield'),
    (Overlay.RADAR_TOWER, 'Radar tower'), (Overlay.OUTPOST, 'Outpost'),
    (Overlay.BARBARIAN_CAMP, 'Barbarian camp'), (Overlay.POLLUTION, 'Pollution'),
    (Overlay.CRATERS, 'Craters'),
)
from .yields import tile_yield


def tile_information(game: GameState, x: int, y: int) -> str:
    tile = game.world.tile_at(x, y)
    knowledge = game.visibility[game.human_player]
    if tile is None or (tile.x, tile.y) not in knowledge.known:
        return 'No information available'
    point = (tile.x, tile.y)
    rules = game.scenario.rules
    player = game.players[game.human_player]
    fogged = point not in knowledge.visible
    if fogged:
        tile = replace(tile, overlay_terrain=knowledge.known_terrain.get(point, tile.overlay_terrain),
                       overlays=knowledge.known_overlays.get(point, Overlay(0)), resource=-1)
    lines = [rules.terrains[tile.base_terrain].name]
    if tile.victory_point and game.scenario.options.victory_flags & VICTORY_POINT_SCORING:
        lines.append('Victory location')
    if tile.overlay_terrain != tile.base_terrain:
        lines.append(rules.terrains[tile.overlay_terrain].name)
    if fogged:
        lines.append('Outside current sight')
    if tile.resource >= 0:
        resource = rules.resources[tile.resource]
        if resource.prerequisite < 0 or resource.prerequisite in player.known_technologies:
            lines.append(f'Resource: {resource.name}')
    improvements = [label for flag, label in _IMPROVEMENT_LABELS if tile.overlays & flag]
    if point in knowledge.known_ruins:
        improvements.append('Ruins')
    if improvements:
        lines.append('Improvements: ' + ', '.join(improvements))
    if (point in knowledge.visible and tile.overlays & (Overlay.AIRFIELD | Overlay.RADAR_TOWER | Overlay.OUTPOST)
            and tile.installation_owner is not None
            and 0 <= tile.installation_owner < len(game.scenario.civilizations)):
        lines.append(f'Installation owner: {game.scenario.civilizations[tile.installation_owner].name}')
    if not fogged and tile.colony >= 0:
        owner = game.scenario.colony_owners(game.world).get(point)
        if owner is not None:
            lines.append(f'Colony owner: {game.scenario.civilizations[owner].name}')
    value = tile_yield(tile, player, game.scenario.civilizations[game.human_player], rules)
    lines.append(f'Food: {value.food}    Shields: {value.shields}    Commerce: {value.commerce}')
    return '\n'.join(lines)
