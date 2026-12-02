"""Read-only victory report, with rival rankings limited to known civilizations."""
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable
from .scenario_model import (
    CITY_ELIMINATION, MASS_REGICIDE, REGICIDE_MODES, REVERSE_CAPTURE_THE_FLAG, VICTORY_POINT_SCORING, WONDER_VICTORY,
)
from .building_rules import BuildingEffect
from .unit_rules import UnitAbility
from .victory import (
    CULTURAL_VICTORY, VictoryStatus, held_victory_locations, victory_alliance, victory_name, victory_rank, victory_statuses,
)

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


def visible_victory_statuses(game: 'GameState', owner: int) -> tuple[VictoryStatus, ...]:
    """Return the viewer's standing and rivals whose standings they can see."""
    if not 0 <= owner < len(game.players):
        raise ValueError('Victory status requires an included civilization')
    contacts = game.players[owner].contacts
    alliance = victory_alliance(game, owner)
    return tuple(
        value for value in victory_statuses(game, report_owner=owner)
        if owner in value.members or (
            contacts.issuperset(value.members) and (alliance is None or victory_alliance(game, value.owner) != alliance))
    )


def victory_report(game: 'GameState', owner: int) -> VictoryReport:
    statuses = visible_victory_statuses(game, owner)
    status = next((value for value in statuses if owner in value.members), None)
    if status is None:
        raise ValueError('Victory status requires an included civilization')
    player = game.players[owner]
    rivals = [value for value in statuses if value is not status]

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
    if player.defeated:
        sections.append(VictorySection('Defeated', ()))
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
    if game.scenario.options.victory_flags & REGICIDE_MODES:
        prototypes = game.scenario.rules.units
        rulers = Counter(unit.owner for unit in game.units
                         if unit.hit_points > 0 and prototypes[unit.prototype].abilities & UnitAbility.KING)
        title = 'Mass Regicide' if game.scenario.options.victory_flags & MASS_REGICIDE else 'Regicide'
        sections.append(VictorySection(title, (
            ('Eliminate rival rulers', '', 'Your rulers remaining', str(sum(rulers[member] for member in status.members)),
             *rank(lambda rival: sum(rulers[member] for member in rival.members))),
        )))
    if game.scenario.options.victory_flags & CITY_ELIMINATION:
        closest = max((game.players[member] for rival in rivals for member in rival.members),
                      key=lambda candidate: candidate.cities_lost, default=None)
        rival_loss = ('', '') if closest is None else (
            game.scenario.civilizations[closest.civilization].name, str(closest.cities_lost))
        sections.append(VictorySection('City Elimination', (
            ('Cities lost to conquest', str(game.scenario.city_elimination_limit),
             'Your losses:', str(player.cities_lost), *rival_loss),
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
    time_rows: list[Row] = [
        ('Turn in game:', str(game.scenario.options.turn_limit), '', '', 'Current turn:', str(game.turn)),
    ]
    score_role = 'Tie-breaker at time limit'
    if points is not None:
        point_rival = max(rivals, key=lambda rival: victory_rank(rival, count_victory_points=True), default=None)
        rival_points = ('', '') if point_rival is None else (
            victory_name(game, point_rival.owner), str(point_rival.victory_points)
        )
        flags = game.scenario.options.victory_flags
        point_limit = str(points.limit) if flags & (VICTORY_POINT_SCORING | REVERSE_CAPTURE_THE_FLAG) else ''
        rows: list[Row] = [
            ('Victory points', point_limit, 'Your points:', str(status.victory_points), *rival_points),
        ]
        if flags & VICTORY_POINT_SCORING and points.location:
            held = sum(holder in status.members for holder in held_victory_locations(game).values())
            rows.append(('Victory locations', f'{points.location} per round', 'Your locations held:', str(held), '', ''))
        capture = game.scenario.flag_capture_rules
        if capture is not None and capture.deliver_to_location:
            rows.append(('Treasure delivery', f'{capture.points} points', 'Deliver to a victory location', '', '', ''))
        if flags & WONDER_VICTORY:
            wonders = {index for index, building in enumerate(game.scenario.rules.buildings)
                       if building.effects & BuildingEffect.WONDER}
            rows.append(('Great wonders', str(len(wonders)), 'Completed worldwide:',
                         str(len(wonders & game.great_wonders_built)), '', ''))
        sections.append(VictorySection('Victory Points', tuple(rows)))
        time_rows.append(('At the turn limit', '', 'Highest victory points win', '', '', ''))
        score_role = 'Tie-breaker for equal victory points'
    sections.extend((
        VictorySection('Time Limits', tuple(time_rows)),
        VictorySection('Score', (
            ('', '', 'Turn Score:', str(status.current_turn_score), *rank(lambda s: s.current_turn_score)),
            (score_role, '', 'Current score:', str(status.score), *rank(lambda s: s.score)),
        )),
    ))
    name = game.scenario.civilizations[owner].name if player.defeated else victory_name(game, owner)
    return VictoryReport(name, tuple(sections))
