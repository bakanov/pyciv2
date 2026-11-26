"""Read-only victory report, with rival rankings limited to known civilizations."""
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable
from .scenario_model import CITY_ELIMINATION, VICTORY_POINT_SCORING, WONDER_VICTORY
from .building_rules import BuildingEffect
from .victory import CULTURAL_VICTORY, VictoryStatus, held_victory_locations, victory_name, victory_statuses

if TYPE_CHECKING:
    from .game_state import GameState

Row = tuple[str, str, str, str, str, str]


@dataclass(frozen=True)
class VictorySection:
    title: str
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class VictoryReport:
    civilization: str
    sections: tuple[VictorySection, ...]


def victory_report(game: 'GameState', owner: int) -> VictoryReport:
    statuses = victory_statuses(game)
    status = next((value for value in statuses if owner in value.members), None)
    if status is None:
        raise ValueError('Victory status requires a living, included civilization')
    contacts = game.players[owner].contacts
    rivals = [value for value in statuses if value is not status and contacts.issuperset(value.members)]

    def rank(value: Callable[[VictoryStatus], int | None]) -> tuple[str, str]:
        available = [(rival, value(rival)) for rival in rivals]
        valid = [(rival, score) for rival, score in available if score is not None]
        if not valid:
            return '', ''
        rival, score = max(valid, key=lambda item: item[1])
        return victory_name(game, rival.owner), str(score)

    def number(value: int | None) -> str:
        return '' if value is None else str(value)

    sections: list[VictorySection] = []
    if game.winner is not None:
        winner = game.winner
        name = victory_name(game, winner.owner)
        kind = winner.kind.value.replace('_', ' ').capitalize() if winner.kind is not None else ''
        sections.append(VictorySection('Result', (
            ('Winner', name, '', kind, '', number(winner.turn)),
        )))
    if game.scenario.options.victory_flags & 1:
        area, population = game.scenario.domination_limits
        sections.append(VictorySection('Domination', (
            ('% of world area:', str(area), 'Your % of world area:', number(status.area_percent), *rank(lambda s: s.area_percent)),
            ('% of world population:', str(population), 'Your % of world population:', number(status.population_percent), *rank(lambda s: s.population_percent)),
        )))
    if game.scenario.options.victory_flags & 8:
        sections.append(VictorySection('Conquest', (
            ('Eliminate all rivals', '', '', '', 'Rivals still alive:', str(status.rivals_alive)),
        )))
    if game.scenario.options.victory_flags & CITY_ELIMINATION:
        sections.append(VictorySection('City Elimination', (
            ('Cities lost to conquest', str(game.scenario.city_elimination_limit),
             'Your losses:', str(game.players[owner].cities_lost), '', ''),
        )))
    if game.scenario.options.victory_flags & CULTURAL_VICTORY:
        city_limit, empire_limit = game.scenario.cultural_limits
        sections.append(VictorySection('Cultural Victory', (
            ('One city', str(city_limit), 'Your highest city culture:', str(status.largest_city_culture),
             *rank(lambda value: value.largest_city_culture)),
            ('Empire · at least twice each rival', str(empire_limit), 'Your total culture:', str(status.culture),
             *rank(lambda value: value.culture)),
        )))
    points = game.scenario.victory_point_rules
    if points is not None:
        rows: list[Row] = [
            ('Victory points', str(points.limit), 'Your points:', str(status.victory_points),
             *rank(lambda value: value.victory_points)),
        ]
        if game.scenario.options.victory_flags & VICTORY_POINT_SCORING and points.location:
            held = sum(holder in status.members for holder in held_victory_locations(game).values())
            rows.append(('Victory locations', f'{points.location} per round', 'Your locations held:', str(held), '', ''))
        if game.scenario.options.victory_flags & WONDER_VICTORY:
            wonders = {index for index, building in enumerate(game.scenario.rules.buildings)
                       if building.effects & BuildingEffect.WONDER}
            rows.append(('Great wonders', str(len(wonders)), 'Completed worldwide:',
                         str(len(wonders & game.great_wonders_built)), '', ''))
        sections.append(VictorySection('Victory Points', tuple(rows)))
    sections.extend((
        VictorySection('Time Limits', (
            ('Turn in game:', str(game.scenario.options.turn_limit), '', '', 'Current turn:', str(game.turn)),
        )),
        VictorySection('Score', (
            ('', '', 'Turn Score:', str(status.current_turn_score), *rank(lambda s: s.current_turn_score)),
            ('Tie-breaker at time limit', '', 'Current score:', str(status.score), *rank(lambda s: s.score)),
        )),
    ))
    return VictoryReport(victory_name(game, owner), tuple(sections))
