"""Describe between-turn events without a dependency on the Godot interface."""

from openciv3.diplomacy_actions import WarDeclaration
from openciv3.game_state import GameState
from openciv3.turn_phases import PlayerRound
from openciv3.unit_movement import MoveResult
from openciv3.worker_jobs import JobCompletion


TurnNotice = tuple[str, str, int, int, tuple[int, int] | None]


def report_line(message: str) -> TurnNotice:
    return "report", message, 0, 0, None


def military_notice(game: GameState, message: str, mood: int,
                    point: tuple[int, int] | None = None) -> TurnNotice:
    return "military", message, game.players[game.human_player].era, mood, point


def declaration_notice(game: GameState, war: WarDeclaration) -> TurnNotice:
    civilizations = game.scenario.civilizations
    target = "you" if war.defender == game.human_player and not game.observer_mode else civilizations[war.defender].name
    return military_notice(game, f"{civilizations[war.aggressor].name} declared war on {target}.", 2)


def protection_notices(game: GameState, wars: tuple[WarDeclaration, ...]) -> list[TurnNotice]:
    human = game.human_player
    civilizations = game.scenario.civilizations
    notices: list[TurnNotice] = []
    for war in wars:
        if war.defender == human:
            notices.append(report_line(f"{civilizations[war.aggressor].name} declared war on you under a mutual protection pact."))
        elif war.aggressor == human:
            notices.append(report_line(f"Your mutual protection pact brought you to war with {civilizations[war.defender].name}."))
    return notices


def movement_notices(game: GameState, movement: MoveResult) -> list[TurnNotice]:
    notices = protection_notices(game, movement.protection_wars)
    if movement.combat is not None:
        notices.extend(protection_notices(game, movement.combat.protection_wars))
        if movement.combat.golden_age_started == game.human_player:
            notices.append(report_line("Your civilization has entered a Golden Age."))
    capture = movement.city_captured
    if capture is not None and game.human_player in (capture.captor, capture.former_owner):
        captor = game.scenario.civilizations[capture.captor].name
        notices.append(("map", f"{captor} captured {capture.city_name}.", 0, 0, capture.position))
    raid = movement.raid
    if raid is not None and raid.city_owner == game.human_player:
        notices.append(military_notice(
            game, f"Barbarians raided {raid.city_name} and took {raid.gold_taken} gold.", 1, raid.position))
    return notices


def worker_notices(game: GameState, jobs: tuple[JobCompletion, ...]) -> list[TurnNotice]:
    awards: dict[int, int] = {}
    for job in jobs:
        city = job.shield_city
        if city is not None and job.shields > 0:
            awards[city] = awards.get(city, 0) + job.shields
    return [("map", f"Clearing forest added {awards[city.id]} shields to {city.name}.", 0, 0, (city.x, city.y))
            for city in game.cities if city.owner == game.human_player and city.id in awards]


def round_notices(game: GameState, report: PlayerRound) -> list[TurnNotice]:
    rules = game.scenario.rules
    cities = {city.id: city.name for city in game.cities if city.owner == report.owner}
    lines: list[str] = []
    book = game.harbor_trade
    if book is not None and report.owner == game.human_player:
        dispatches = [event.message for event in book.market_events if event.turn == game.turn
                      and report.owner in event.recipients and event.kind != 'hosting_fee']
        lines.extend(f'Trade advisor · {message}' for message in dispatches)
        receipts = [entry.message for entry in book.entries if entry.turn == game.turn
                    and report.owner in entry.parties and entry.message not in dispatches]
        lines.extend(f'Harbor Exchange · {receipt}' for receipt in receipts[:3])
        if len(receipts) > 3:
            lines.append(f'{len(receipts) - 3} more market settlements are in the Harbor Exchange ledger.')
    if report.discovery is not None:
        lines.append(f"Discovered {rules.technologies[report.discovery].name}.")
    lines.extend(loss.message() for loss in report.wonder_race_losses)
    for city, building in report.buildings_created:
        if city in cities:
            lines.append(f"{cities[city]} completed {rules.buildings[building].name}.")
    if report.library_advances:
        advances = ", ".join(rules.technologies[index].name for index in report.library_advances)
        lines.append(f"A wonder granted {advances}.")
    if report.golden_age_started:
        lines.append("Your civilization has entered a Golden Age.")
    for city in report.expanded:
        if city in cities:
            lines.append(f"{cities[city]} expanded its borders.")
    units = [unit.name for unit in game.units if unit.id in report.units_created and unit.owner == report.owner]
    if units:
        lines.append("New units: " + ", ".join(units) + ".")
    lines.extend(f"{name} was lost to starvation." for name in report.destroyed_city_names)
    treasury = report.treasury
    if treasury.removed_units:
        lines.append(f"Unit support costs forced the disbanding of {len(treasury.removed_units)} unit(s).")
    if treasury.science_cuts or treasury.luxury_cuts:
        lines.append("Your treasury redirected spending to taxes.")
    notices = [report_line(line) for line in lines]
    date = game.scenario.options.calendar.display(game.turn)
    notices.append(("round", f"{date} · Turn {game.turn}\nTreasury change {treasury.net_gold:+d} gold", 0, 0, None))
    return notices
