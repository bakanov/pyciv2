"""Scenario prizes that are escorted to capitals or victory locations."""
from collections.abc import Sequence
from dataclasses import dataclass

from .game_state import GameState
from .scenario_model import CAPTURE_THE_UNIT, REVERSE_CAPTURE_THE_FLAG
from .unit_rules import UnitAbility, UnitDomain, UnitStrategy
from .units import Unit
from .victory import VictoryResult
from .visibility import update_visibility


def is_treasure(game: GameState, unit: Unit) -> bool:
    flags = game.scenario.options.victory_flags
    return bool(flags & (CAPTURE_THE_UNIT | REVERSE_CAPTURE_THE_FLAG)
                and game.scenario.rules.units[unit.prototype].strategies & UnitStrategy.FLAG)


def can_escort_treasure(game: GameState, unit: Unit) -> bool:
    kind = game.scenario.rules.units[unit.prototype]
    return (unit.hit_points > 0 and not game.players[unit.owner].barbarian and kind.domain == UnitDomain.LAND
            and kind.attack > 0 and not kind.abilities & UnitAbility.IMMOBILE)


def seizable_treasure(game: GameState, escort: Unit, *, hostile_only: bool = False) -> Unit | None:
    rules = game.scenario.flag_capture_rules
    if (rules is None or escort.transported_by is not None or not can_escort_treasure(game, escort)
            or any(unit.transported_by == escort.id and is_treasure(game, unit) for unit in game.units)):
        return None
    return next((unit for unit in game.units if unit.id != escort.id and (unit.x, unit.y) == (escort.x, escort.y)
                 and unit.hit_points > 0 and unit.transported_by is None and is_treasure(game, unit)
                 and (rules.capture_any_flag and unit.owner == escort.owner and not hostile_only
                      or unit.owner != escort.owner and game.diplomacy.at_war(escort.owner, unit.owner))), None)


def seize_treasure(game: GameState, escort: Unit, *, hostile_only: bool = False) -> Unit | None:
    prize = seizable_treasure(game, escort, hostile_only=hostile_only)
    if prize is None:
        return None
    previous_owner = prize.owner
    prize.owner = escort.owner
    prize.transported_by = escort.id
    prize.fortified = True
    if previous_owner != prize.owner:
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility, only_owner=previous_owner)
    return prize


@dataclass(frozen=True)
class TreasureDelivery:
    count: int
    gold: int
    points: int
    destination: str = 'the capital'
    prize: str = 'Treasure'
    victory: VictoryResult | None = None

    def notice(self) -> str:
        cargo = self.prize if self.count == 1 else f'{self.count} treasures'
        return f'{cargo} delivered to {self.destination} for {self.gold} gold and {self.points} victory points'


def deliver_treasure(game: GameState, carrier: Unit, passengers: Sequence[Unit]) -> TreasureDelivery | None:
    if not passengers:
        return None
    rules = game.scenario.flag_capture_rules
    if rules is None:
        return None
    point = carrier.x, carrier.y
    capital = next((city for city in game.cities if city.owner == carrier.owner and city.capital and city.size > 0), None)
    if rules.deliver_to_location:
        site = game.world.tile_at(*point)
        if site is None or not site.victory_point:
            return None
        city = next((city for city in game.cities if (city.x, city.y) == point), None)
        destination = city.name if city is not None else game.scenario.rules.terrains[site.overlay_terrain].name
    else:
        if capital is None or (capital.x, capital.y) != point:
            return None
        destination = 'the capital'
    if game.players[carrier.owner].barbarian:
        return None
    prizes = [unit for unit in passengers if is_treasure(game, unit) and unit.owner == carrier.owner]
    if not prizes:
        return None
    from .unit_lifecycle import remove_units

    points = 0 if game.game_over else rules.points * len(prizes)
    gold = rules.gold * len(prizes)
    player = game.players[carrier.owner]
    remove_units(game, prizes)
    player.gold += gold
    player.victory_points += points
    if rules.respawn_flag_units:
        from .city_lifecycle import relocate_capital
        from .city_production import create_city_unit

        # Some authored starts have a city and a prize but no Palace flag.
        capital = capital if capital is not None else relocate_capital(game, carrier.owner)
        if capital is not None:
            for prize in prizes:
                create_city_unit(game, capital, prize.prototype)
    return TreasureDelivery(len(prizes), gold, points, destination, prizes[0].name)
