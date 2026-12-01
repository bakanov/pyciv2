"""Visible unit stacks and sprite placement, independent of Godot."""
from dataclasses import dataclass

from .combat_strength import CombatRole, combat_strength
from .game_state import GameState
from .map_view import MapCamera
from .pedia import PediaIcons, UnitArt, art_name
from .standalone import replacement_art
from .units import Unit


@dataclass(frozen=True)
class UnitDraw:
    unit: int
    owner: int
    art: str
    x: float
    y: float
    stack_size: int


def unit_draws(game: GameState, camera: MapCamera, pedia: PediaIcons, *,
               selected: int | None = None, standalone: bool = False) -> list[UnitDraw]:
    stacks: dict[tuple[int, int], list[Unit]] = {}
    visible = game.visibility[game.human_player].visible
    for unit in game.units:
        if (unit.hit_points > 0 and (unit.x, unit.y) in visible
                and (unit.transported_by is None or unit.owner == game.human_player)):
            stacks.setdefault((unit.x, unit.y), []).append(unit)
    chosen: dict[tuple[int, int], Unit] = {}
    opponent = next((unit for unit in game.units if unit.id == selected), None)
    for point, stack in stacks.items():
        selected_unit = next((unit for unit in stack if unit.id == selected), None)
        candidates = [unit for unit in stack if unit.transported_by is None]
        if selected_unit is not None:
            chosen[point] = selected_unit
        elif len(candidates) == 1:
            chosen[point] = candidates[0]
        elif candidates:
            chosen[point] = max(candidates, key=lambda unit: (
                opponent is not None and game.diplomacy.at_war(opponent.owner, unit.owner),
                combat_strength(game, unit, CombatRole.DEFENSE) * unit.hit_points))
    result: list[UnitDraw] = []
    names: dict[int, str] = {}
    for tile, x, y in camera.visible_tiles(game.world):
        point = (tile.x, tile.y)
        displayed = chosen.get(point)
        if displayed is None:
            continue
        unit = displayed
        if unit.id not in names:
            prototype = game.scenario.rules.units[unit.prototype]
            era = game.players[unit.owner].era
            era_name = game.scenario.era_identifier(era)
            variants = {}
            for key, value in prototype.animation_variants:
                variants[key] = value
            art_override = UnitArt(prototype.animation_name, variants) if prototype.animation_name else None
            names[unit.id] = (replacement_art(prototype.name) if standalone else
                art_name(pedia, prototype.civilopedia_entry, era=era_name,
                         captive_worker=prototype.worker_strength > 0 and unit.nationality != unit.owner,
                         art_override=art_override))
        sx, sy = camera.screen_position(x, y)
        result.append(UnitDraw(unit.id, unit.owner, names[unit.id], sx, sy, len(stacks[point])))
    return result
