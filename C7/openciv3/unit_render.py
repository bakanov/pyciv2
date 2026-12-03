"""Visible unit stacks and sprite placement, independent of Godot."""
from collections.abc import Set
from dataclasses import dataclass

from .combat_strength import CombatRole, combat_strength
from .game_state import GameState
from .map_view import MapCamera
from .pedia import PediaIcons, UnitArt, art_name
from .standalone import replacement_art
from .unit_entry import can_attack_unit, has_hidden_nationality
from .unit_rules import UnitPrototype
from .units import Unit


@dataclass(frozen=True)
class UnitDraw:
    unit: int
    owner: int
    art: str
    x: float
    y: float
    stack_size: int


def unit_icon_index(prototype: UnitPrototype, pedia: PediaIcons | None, *, era: str) -> int:
    for key, index in prototype.icon_variants:
        if key == era:
            return index
    if pedia is not None:
        return pedia.unit_icon(prototype.civilopedia_entry, prototype.icon, era=era)
    return prototype.icon


def displayed_unit_owner(game: GameState, unit: Unit, *, observer: bool = False) -> int:
    if not observer and unit.owner != game.human_player and has_hidden_nationality(game, unit):
        return 0
    return unit.owner


def original_unit_art(game: GameState, unit: Unit, pedia: PediaIcons) -> str:
    prototype = game.scenario.rules.units[unit.prototype]
    era = game.scenario.era_identifier(game.players[unit.owner].era)
    return original_prototype_art(prototype, pedia, era,
                                  captive=unit.nationality != unit.owner)


def original_prototype_art(prototype: UnitPrototype, pedia: PediaIcons, era: str, *, captive: bool = False) -> str:
    variants = dict(prototype.animation_variants)
    art_override = UnitArt(prototype.animation_name, variants) if prototype.animation_name else None
    return art_name(pedia, prototype.civilopedia_entry, era=era,
                    captive_worker=prototype.worker_strength > 0 and captive,
                    art_override=art_override)


def unit_draws(game: GameState, camera: MapCamera, pedia: PediaIcons, *,
               selected: int | None = None, standalone: bool = False, observer: bool = False,
               moving_unit: int | None = None, running_units: Set[int] = frozenset(),
               covered: Set[tuple[int, int]] = frozenset()) -> list[UnitDraw]:
    stacks: dict[tuple[int, int], list[Unit]] = {}
    visible = game.visibility[game.human_player].visible
    for unit in game.units:
        if (unit.id != moving_unit and unit.hit_points > 0 and (observer or (unit.x, unit.y) in visible)
                and (unit.transported_by is None or observer or unit.owner == game.human_player)):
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
            running = next((unit for unit in candidates if unit.id in running_units), None)
            chosen[point] = running or max(candidates, key=lambda unit: (
                opponent is not None and can_attack_unit(game, opponent, unit),
                combat_strength(game, unit, CombatRole.DEFENSE) * unit.hit_points))
    result: list[UnitDraw] = []
    names: dict[int, str] = {}
    for tile, x, y in camera.visible_tiles(game.world):
        point = (tile.x, tile.y)
        displayed = chosen.get(point)
        if displayed is None or (x, y) in covered:
            continue
        unit = displayed
        if unit.id not in names:
            names[unit.id] = (replacement_art(game.scenario.rules.units[unit.prototype].name) if standalone
                              else original_unit_art(game, unit, pedia))
        sx, sy = camera.screen_position(x, y)
        owner = displayed_unit_owner(game, unit, observer=observer)
        result.append(UnitDraw(unit.id, owner, names[unit.id], sx, sy, len(stacks[point])))
    return result
