"""Text frontend over the same commands and turn events used by Godot."""
from dataclasses import dataclass, field
from pathlib import Path
import shlex

from civ3_ai.civilization_ai import AITradePause, UnitPlan
from civ3_ai.combat_ai import CombatPlan
from civ3_ai.defender_ai import DefensePlan
from civ3_ai.explorer_ai import ExplorationPlan
from civ3_ai.worker_ai import WorkerPlan
from openciv3.bombardment import BombardResult
from openciv3.cities import City
from openciv3.citizen_orders import CitizenAssignment, known_specialists
from openciv3.city_economy import city_food, city_production
from openciv3.corruption import corruption_levels
from openciv3.diplomacy_actions import accepts_contact, declare_war_state, set_right_of_passage_state, sign_peace_state
from openciv3.game_state import GameState
from openciv3.government_transition import available_governments, select_government_state, start_revolution_state
from openciv3.human_cities import CityRequest, HumanCities
from openciv3.human_economy import HumanEconomy
from openciv3.human_research import HumanResearch
from openciv3.human_units import HumanUnits
from openciv3.scenario_model import CITY_ELIMINATION
from openciv3.turn_controller import (
    BarbariansMoved, CivilizationMoved, HumanTurn, RoundAdvanced, TurnController, new_declaration,
)
from openciv3.unit_movement import MoveResult, PathProgress
from openciv3.units import Unit
from openciv3.victory import victory_name
from openciv3.victory_report import visible_victory_statuses
from .turn_notices import (TurnNotice, declaration_notice, military_notice, movement_notices,
                           protection_notices, report_line, round_notices, worker_notices)


TurnReplay = tuple[MoveResult | None, BombardResult | None]


HELP = """Commands:
  status                 Show date, treasury, and current research
  map [X Y]              Show a text map centered at X Y or the selected unit
  units                  List human units and their locations
  cities                 List human cities, population, and production
  select ID              Select a human unit
  move X Y               Move the selected unit toward a map coordinate
  attack X Y             Attack an adjacent enemy, declaring war if required
  bombard X Y            Bombard a target with the selected unit
  fortify / skip         Fortify or skip the selected unit
  found [NAME]           Found a city or village with the selected settler
  work NAME              Start a named worker job
  explore / automate     Toggle exploration or worker automation
  upgrade / pillage      Upgrade or pillage with the selected unit
  join / disband         Join a city or disband the selected unit
  transport [ID]         Board a carrier, or unload without an ID
  rebase X Y             Rebase the selected aircraft
  produce CITY NAME      Select city production; omit NAME to list options
  hurry CITY             Hurry city production after quoting its cost
  economy [SCI LUX]      Show or set science/luxury spending out of 10
  research [NAME]        List or select research
  government [NAME]      List governments or select after a revolution
  revolution             Start a revolution
  war CIVILIZATION       Declare war on a civilization
  plans                  Show the AI's persistent unit-plan types
  auto [TURNS]           Autoplay 1–10000 turns with the normal AI policy
  contacts               Show civilizations met by the human player
  victory                Show victory progress and any declared winner
  launch                 Launch a completed spaceship
  end                    End the human turn and process all other players
  save PATH              Save the active human turn as a compressed .c7py file
  help                   Show this command list
  quit                   Exit without saving"""


def plan_name(plan: UnitPlan) -> str:
    if isinstance(plan, CombatPlan):
        return "CombatPlan"
    if isinstance(plan, DefensePlan):
        return "DefensePlan"
    if isinstance(plan, ExplorationPlan):
        return "ExplorationPlan"
    if isinstance(plan, WorkerPlan):
        return "WorkerPlan"
    return "MissionTask"


@dataclass
class ConsoleSession:
    """A testable command interpreter with no graphical-runtime dependency."""

    controller: TurnController
    _units: HumanUnits | None = field(init=False, default=None)
    _cities: HumanCities | None = field(init=False, default=None)
    _research: HumanResearch | None = field(init=False, default=None)
    _economy: HumanEconomy | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self._units = HumanUnits(self.controller)
        self._cities = HumanCities(self.controller)
        self._research = HumanResearch(self.controller)
        self._economy = HumanEconomy(self.controller)

    def _unit_controls(self) -> HumanUnits:
        assert self._units is not None
        self._units.controller = self.controller
        return self._units

    def _city_controls(self) -> HumanCities:
        assert self._cities is not None
        self._cities.controller = self.controller
        return self._cities

    def _research_controls(self) -> HumanResearch:
        assert self._research is not None
        self._research.controller = self.controller
        return self._research

    def _economy_controls(self) -> HumanEconomy:
        assert self._economy is not None
        self._economy.controller = self.controller
        return self._economy

    @property
    def units(self) -> HumanUnits:
        return self._unit_controls()

    @property
    def cities(self) -> HumanCities:
        return self._city_controls()

    @property
    def research(self) -> HumanResearch:
        return self._research_controls()

    @property
    def economy(self) -> HumanEconomy:
        return self._economy_controls()

    @property
    def game(self) -> GameState:
        return self.controller.game

    def finish_turn(self, command: str) -> str:
        message, _, _ = self.finish_turn_with_replays(command, collect_replays=False)
        return message

    def finish_turn_with_replays(self, command: str, *, collect_replays: bool = True) -> tuple[
        str, list[TurnReplay], list[TurnNotice],
    ]:
        replays: list[TurnReplay] = []
        notices: list[TurnNotice] = []
        known_defeats = len(self.game.civilization_defeats)
        if command in ("trade accept", "trade decline"):
            event = self.controller.respond_to_trade(accept=command == "trade accept")
            if collect_replays:
                replays = self._turn_battles(event)
                notices = self._turn_notices(event, include_declaration=False)
        elif command in ("end", "end interactive"):
            turn = self.game.turn
            waiting = self.controller.human_turn
            if self.game.autopilot_mode and waiting is not None and not waiting.defeated:
                ai = self.controller.ai
                previous = ai.strategy_updates.get(waiting.owner)
                units = self.controller.autoplay_human_turn(turn=turn)
                if collect_replays:
                    declaration = new_declaration(previous, ai.strategy_updates.get(waiting.owner))
                    phase = CivilizationMoved(waiting.owner, units, declaration, tuple(ai.last_completed_jobs))
                    replays = self._turn_battles(phase)
                    notices = self._turn_notices(phase)
            else:
                moved = self.controller.end_human_turn(turn=turn)
                if collect_replays:
                    notices = worker_notices(self.game, moved.jobs)
                    notices.extend(report_line(f"{name} was lost at sea.") for name in moved.shipwrecks)
        else:
            raise ValueError(f"Unknown turn command: {command}")
        message, later, more_notices = self._advance_to_human(command != "end", collect_replays)
        replays.extend(later)
        notices.extend(more_notices)
        if collect_replays:
            game = self.game
            for defeat in game.civilization_defeats[known_defeats:]:
                if game.autopilot_mode and defeat.owner != game.human_player and not defeat.was_at_war_with_human:
                    continue
                name = game.scenario.civilizations[defeat.owner].name
                message_text = (f"{name} has been defeated." if game.observer_mode or defeat.owner != game.human_player
                                else "Your civilization has been defeated.")
                notices.append(military_notice(game, message_text, 0 if defeat.was_at_war_with_human else 2))
        return message, replays, notices

    def _turn_notices(self, event: CivilizationMoved | BarbariansMoved | AITradePause,
                      *, include_declaration: bool = True) -> list[TurnNotice]:
        game = self.game
        notices: list[TurnNotice] = []
        declaration = None
        if isinstance(event, AITradePause):
            declaration = self.controller.pending_declaration
        elif isinstance(event, CivilizationMoved):
            phase: CivilizationMoved = event
            declaration = phase.declaration
            notices.extend(worker_notices(game, phase.jobs))
            for turn in phase.units:
                for movement in turn.moves:
                    notices.extend(movement_notices(game, movement))
                if turn.bombing is not None:
                    notices.extend(protection_notices(game, turn.bombing.protection_wars))
        elif isinstance(event, BarbariansMoved):
            barbarians: BarbariansMoved = event
            for unit in barbarians.units:
                for movement in unit.moves:
                    notices.extend(movement_notices(game, movement))
        if (include_declaration and declaration is not None
                and (not game.autopilot_mode or game.human_player in (declaration.aggressor, declaration.defender))):
            notices.insert(0, declaration_notice(game, declaration))
        return notices

    @staticmethod
    def _turn_battles(
        event: HumanTurn | AITradePause | CivilizationMoved | BarbariansMoved | RoundAdvanced,
    ) -> list[TurnReplay]:
        replays: list[TurnReplay] = []
        if isinstance(event, BarbariansMoved):
            phase: BarbariansMoved = event
            for unit in phase.units:
                for movement in unit.moves:
                    if movement.combat is not None and movement.combat.replay is not None:
                        replays.append((movement, None))
        elif isinstance(event, CivilizationMoved):
            civilization: CivilizationMoved = event
            for turn in civilization.units:
                for movement in turn.moves:
                    if movement.combat is not None and movement.combat.replay is not None:
                        replays.append((movement, None))
                if turn.bombing is not None and turn.bombing.replay is not None:
                    replays.append((None, turn.bombing))

        return replays

    def advance_to_human(self, interactive_trade: bool = False) -> str:
        message, _, _ = self._advance_to_human(interactive_trade, False)
        return message

    def _advance_to_human(
        self, interactive_trade: bool, collect_replays: bool,
    ) -> tuple[str, list[TurnReplay], list[TurnNotice]]:
        messages: list[str] = []
        replays: list[TurnReplay] = []
        notices: list[TurnNotice] = []
        for _ in range(1000):
            event = self.controller.advance()
            if isinstance(event, AITradePause):
                proposer = self.game.scenario.civilizations[event.offer.proposer].name
                if interactive_trade:
                    if collect_replays:
                        notices.extend(self._turn_notices(event))
                    gives = event.offer.gives
                    receives = event.offer.receives
                    messages.append(f"{proposer} proposed a trade; respond with trade accept or trade decline")
                    messages.append(f"They offer {gives.gold} gold, {len(gives.technologies)} technologies, "
                                    f"{len(gives.resources)} resources; they request {receives.gold} gold, "
                                    f"{len(receives.technologies)} technologies, {len(receives.resources)} resources")
                    return "\n".join(messages), replays, notices
                messages.append(f"{proposer} proposed a trade; declined in console mode")
                event = self.controller.respond_to_trade(accept=False, remember_decline=False)
            if collect_replays:
                replays.extend(self._turn_battles(event))
                if isinstance(event, (CivilizationMoved, BarbariansMoved)):
                    notices.extend(self._turn_notices(event))
            if isinstance(event, HumanTurn):
                controls, _ = self._unit_controls().begin_turn_state()
                self._units = controls
                messages.append(f"Human turn {event.turn} ready" + (" (defeated observer)" if event.defeated else ""))
                return "\n".join([*messages, self.status()]), replays, notices
            if isinstance(event, RoundAdvanced):
                messages.append(f"Round complete: turn {event.turn}, year {event.year}")
                for report in event.players:
                    if report.owner != self.game.human_player:
                        continue
                    if collect_replays:
                        notices.extend(round_notices(self.game, report))
                    if report.discovery is not None:
                        name = self.game.scenario.rules.technologies[report.discovery].name
                        messages.append(f"Discovered {name}")
                    messages.extend(loss.message() for loss in report.wonder_race_losses)
                if event.victory is not None:
                    winner = victory_name(self.game, event.victory.owner)
                    messages.append(f"Game over: {winner} wins")
                    if not interactive_trade:
                        return "\n".join(messages), replays, notices
        raise RuntimeError("Turn processing exceeded 1000 phases")

    def status(self) -> str:
        game = self.game
        player = game.players[game.human_player]
        date = game.scenario.options.calendar.display(game.turn)
        research = "None"
        if player.researching is not None:
            research = game.scenario.rules.technologies[player.researching].name
        return (f"{date} | Turn {game.turn} | Treasury {player.gold} gold | "
                f"Research {research} | {len(game.units)} units, {len(game.cities)} cities")

    def unit_list(self) -> str:
        rows = []
        for unit in self.game.units:
            if unit.owner != self.game.human_player:
                continue
            marker = "*" if unit.id == self._unit_controls().selected else " "
            rows.append(f"{marker}{unit.id:4d} {unit.name:24.24s} ({unit.x:3d},{unit.y:3d}) "
                        f"HP {unit.hit_points} moves {unit.movement_remaining:g}")
        return "\n".join(rows) if rows else "No human units"

    def city_list(self) -> str:
        rows = []
        for city in self.game.cities:
            if city.owner != self.game.human_player:
                continue
            target = "Nothing"
            if city.producing_unit is not None:
                target = self.game.scenario.rules.units[city.producing_unit].name
            elif city.producing_building is not None:
                target = self.game.scenario.rules.buildings[city.producing_building].name
            elif city.producing_inflow is not None:
                target = city.producing_inflow.value
            food = city_food(self.game, city)
            production = city_production(self.game, city, corruption_levels(self.game)[city.id])
            rows.append(f"{city.id:4d} {city.name:24.24s} ({city.x:3d},{city.y:3d}) "
                        f"pop {city.size:2d} food {food.surplus:+d} shields {production.useful:+d} | {target}")
        return "\n".join(rows) if rows else "No human cities"

    def select(self, identifier: int) -> str:
        unit = next((item for item in self.game.units if item.id == identifier
                     and item.owner == self.game.human_player), None)
        if unit is None:
            raise ValueError("No human unit with that ID")
        assert self._units is not None
        self._units.selected = identifier
        return f"Selected {unit.name} at ({unit.x},{unit.y})"

    def move(self, x: int, y: int) -> str:
        message, _ = self.move_with_progress(x, y)
        return message

    def move_with_progress(self, x: int, y: int) -> tuple[str, PathProgress]:
        controls = self._unit_controls()
        moved = controls.move_to_state(x, y)
        self.controller = moved[0]
        progress = moved[1]
        messages = [f"Move: {movement.status.name.lower()}" for movement in progress.moves]
        if progress.stopped is not None:
            messages.append(f"Stopped: {progress.stopped.status.name.lower()}")
        current = self._unit_controls().current()
        if current is not None:
            messages.append(f"{current.name} now at ({current.x},{current.y}), moves {current.movement_remaining:g}")
        return ("\n".join(messages) if messages else "No movement performed"), progress

    def research_info(self) -> str:
        player = self.game.players[self.game.human_player]
        lines = [self.status(), "Available: " + ", ".join(
            tech.name for index, tech in enumerate(self.game.scenario.rules.technologies)
            if index in self._research_controls().options(self._research_controls().open()))]
        lines.append("Known: " + ", ".join(tech.name for index, tech in enumerate(self.game.scenario.rules.technologies)
                                           if index in player.known_technologies))
        if player.free_technologies:
            lines.append(f"Free discoveries: {player.free_technologies}; choose one with research NAME")
        return "\n".join(lines)

    def choose_research(self, name: str) -> str:
        request = self._research_controls().open()
        options = self._research_controls().options(request)
        matches = [index for index in options
                   if self.game.scenario.rules.technologies[index].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Technology is not available; use an exact available name")
        controls = self._research_controls()
        self.controller = controls.choose_state(request, matches[0])
        technology = self.game.scenario.rules.technologies[matches[0]].name
        return f"Research target set to {technology}"

    def text_map(self, center_x: int | None = None, center_y: int | None = None) -> str:
        game = self.game
        center: Unit | City | None = self._unit_controls().current()
        if center is None and game.cities:
            center = next((city for city in game.cities if city.owner == game.human_player), None)
        x = center.x if center is not None and center_x is None else center_x
        y = center.y if center is not None and center_y is None else center_y
        if x is None or y is None:
            x, y = 0, 0
        knowledge = game.visibility[game.human_player]
        rows = [f"Text map centered at ({x},{y}); C=city, S=selected, U=human unit, u=other unit, ?=unknown"]
        for row in range(y - 4, y + 5):
            cells = []
            for column in range(x - 10, x + 11):
                tile = game.world.tile_at(column, row)
                if tile is None:
                    cells.append(" ")
                    continue
                point = tile.x, tile.y
                if point not in knowledge.known:
                    cells.append("?")
                elif any(city.x == tile.x and city.y == tile.y for city in game.cities):
                    cells.append("C")
                elif self._unit_controls().selected is not None and any(unit.id == self._unit_controls().selected
                        and (unit.x, unit.y) == point for unit in game.units):
                    cells.append("S")
                elif any(unit.owner == game.human_player and (unit.x, unit.y) == point for unit in game.units):
                    cells.append("U")
                elif point in knowledge.visible and any((unit.x, unit.y) == point for unit in game.units):
                    cells.append("u")
                else:
                    name = game.scenario.rules.terrains[tile.overlay_terrain].name
                    cells.append(name[0].upper() if name else ".")
            rows.append("".join(cells))
        return "\n".join(rows)

    def format_move(self, movement: MoveResult) -> str:
        text = movement.status.name.lower()
        if movement.combat is not None:
            text += f"; combat {movement.combat.outcome.name.lower()} in {movement.combat.rounds} rounds"
            if movement.combat.promotion is not None:
                text += f"; promoted to {movement.combat.promotion.rank}"
        return text

    def attack(self, x: int, y: int) -> str:
        request = self._unit_controls().request_war_move(x, y)
        controls = self._unit_controls()
        if request is None:
            state = controls.move_step_state(x, y)
            self.controller = state[0]
            return self.format_move(state[1])
        controller, result = controls.confirm_war_move_state(request)
        self.controller = controller
        return self.format_move(result)

    def found(self, name: str = "") -> str:
        controls = self._unit_controls()
        request = controls.request_founding()
        updated, city = controls.confirm_founding_state(request, name or request.suggested_name)
        self.controller = updated.controller
        self._units = updated
        name = f"village {city.name}" if city.is_village else city.name
        return f"Founded {name} at ({city.x},{city.y})"

    def work(self, name: str) -> str:
        choices = self._unit_controls().worker_choices()
        if not name:
            return "Available jobs: " + (", ".join(choice.name for choice in choices) or "none")
        matches = [choice for choice in choices if choice.name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Job unavailable; use an exact name from: " + ", ".join(choice.name for choice in choices))
        controls = self._unit_controls()
        result = controls.work_state(matches[0].job)
        self.controller = result[0]
        completion = result[1]
        return matches[0].name + (" completed" if completion is not None else " started")

    def produce(self, identifier: int, name: str = "") -> str:
        controls = self._city_controls()
        request = CityRequest(identifier, self.game.turn)
        city = controls.city(request)
        options = controls.options(request)
        if not name:
            return f"{city.name} production options:\n" + "\n".join(controls.production_labels(request, options))
        matches = [option for option in options if option.name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Production is unavailable; use an exact option name")
        self.controller = controls.choose(request, matches[0])
        return f"{city.name} produces {matches[0].name}"

    def produce_choice(self, identifier: int, turn: int, kind: str, index: int) -> str:
        controls = self._city_controls()
        request = CityRequest(identifier, turn)
        city = controls.city(request)
        for option in controls.options(request):
            if option.kind == kind and option.index == index:
                self.controller = controls.choose(request, option)
                return f"{city.name} produces {option.name}"
        raise ValueError("This item can no longer be produced in this city")

    def hurry_cost_info(self, identifier: int) -> str:
        quote = self._city_controls().hurry_cost(CityRequest(identifier, self.game.turn))
        cost = f"{quote.gold} gold" if quote.gold else f"{quote.population} population"
        warning = quote.completion_warning()
        return f"Hurry cost: {cost}\n{warning}" if warning else f"Hurry cost: {cost}"

    def hurry(self, identifier: int) -> str:
        request = CityRequest(identifier, self.game.turn)
        quote = self._city_controls().hurry_cost(request)
        self.controller = self._city_controls().hurry_state(request, quote)
        cost = f"{quote.gold} gold" if quote.gold else f"{quote.population} population"
        warning = quote.completion_warning()
        return f"Hurried production for {cost}\n{warning}" if warning else f"Hurried production for {cost}"

    def citizen_choices(self, identifier: int, resident_index: int) -> str:
        controls = self._city_controls()
        request = CityRequest(identifier, self.game.turn)
        city = controls.city(request)
        choices = controls.citizen_choices_at(request, resident_index)
        rows = []
        for index, choice in enumerate(choices):
            label = ""
            if choice.tile is not None:
                label = f"tile {choice.tile[0]},{choice.tile[1]}"
            else:
                label = self.game.scenario.rules.citizens[choice.citizen_type].singular_name
            rows.append(f"{index}: {label}")
        return f"{city.name} resident {resident_index} choices:\n" + "\n".join(rows)

    def assign_citizen(self, identifier: int, resident_index: int, choice_index: int) -> str:
        controls = self._city_controls()
        request = CityRequest(identifier, self.game.turn)
        city = controls.city(request)
        choices = controls.citizen_choices_at(request, resident_index)
        if not 0 <= choice_index < len(choices):
            raise ValueError("Invalid citizen assignment")
        self.controller = controls.assign_resident_at_state(request, resident_index, choices[choice_index])
        return f"Assigned {city.name} resident {resident_index}"

    def cycle_specialist(self, identifier: int, resident_index: int) -> str:
        controls = self._city_controls()
        request = CityRequest(identifier, self.game.turn)
        city = controls.city(request)
        if not 0 <= resident_index < len(city.residents):
            raise ValueError("City or resident no longer exists")
        resident = city.residents[resident_index]
        if self.game.scenario.rules.citizens[resident.citizen_type].default_citizen:
            raise ValueError("This resident is working a tile")
        specialists = known_specialists(self.game, city)
        if not specialists:
            raise ValueError("No specialties are available")
        current = next((index for index, kind in enumerate(specialists) if kind == resident.citizen_type), -1)
        next_type = specialists[(current + 1) % len(specialists)]
        self.controller = controls.assign_resident_at_state(request, resident_index, CitizenAssignment(next_type, None))
        return f"Assigned {city.name} resident {resident_index}"

    def economy_info(self) -> str:
        request = self._economy_controls().open()
        forecast = self._economy_controls().forecast(request)
        player = self.game.players[self.game.human_player]
        return (f"Science {player.science_rate}/10, luxury {player.luxury_rate}/10, tax {player.tax_rate}/10 | "
                f"Forecast {forecast.net_gold:+d} gold, {forecast.beakers:+d} science")

    def set_economy(self, science: int, luxury: int) -> str:
        controls = self._economy_controls()
        request = controls.open()
        self.controller = controls.apply_state(request, science, luxury)
        return self.economy_info()

    def governments(self) -> str:
        player = self.game.players[self.game.human_player]
        current = self.game.scenario.rules.governments[player.government].name
        available = [self.game.scenario.rules.governments[index].name
                     for index in available_governments(self.game, self.game.human_player)]
        suffix = f"; anarchy until turn {player.anarchy_until}" if player.anarchy_until else ""
        return f"Current: {current}{suffix}\nAvailable: " + ", ".join(available)

    def choose_government(self, name: str) -> str:
        matches = [index for index in available_governments(self.game, self.game.human_player)
                   if self.game.scenario.rules.governments[index].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Government is not available")
        self.controller.game = select_government_state(self.game, self.game.human_player, matches[0])
        return self.governments()

    def declare_war(self, name: str) -> str:
        matches = [player.civilization for player in self.game.players
                   if not player.barbarian and self.game.scenario.civilizations[player.civilization].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Unknown civilization")
        declaration_state = declare_war_state(self.game, self.game.human_player, matches[0], rng=self.controller.rng)
        self.controller.game = declaration_state[0]
        declaration = declaration_state[1]
        return f"Declared war on {name}; contact refused until turn {declaration.refuse_contact_until_turn}"

    def sign_peace(self, name: str) -> str:
        matches = [player.civilization for player in self.game.players
                   if not player.barbarian and self.game.scenario.civilizations[player.civilization].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Unknown civilization")
        if not accepts_contact(self.game, matches[0], self.game.human_player):
            raise ValueError("The civilization refuses to negotiate")
        self.controller.game = sign_peace_state(self.game, self.game.human_player, matches[0])
        return f"Signed peace with {name}"

    def grant_passage(self, name: str) -> str:
        matches = [player.civilization for player in self.game.players
                   if not player.barbarian and self.game.scenario.civilizations[player.civilization].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Unknown civilization")
        if matches[0] in self.game.diplomacy.passage_grants(self.game.human_player):
            raise ValueError("Right of passage is already granted")
        self.controller.game = set_right_of_passage_state(self.game, self.game.human_player, matches[0], True)
        return f"Granted right of passage with {name}"

    def contacts_report(self) -> str:
        player = self.game.players[self.game.human_player]
        names = sorted(self.game.scenario.civilizations[owner].name
                       + (" (war" if self.game.diplomacy.at_war(self.game.human_player, owner) else " (peace")
                       + ("+passage)" if owner in self.game.diplomacy.passage_grants(self.game.human_player) else ")")
                       for owner in player.contacts
                       if owner != self.game.human_player and not self.game.players[owner].barbarian)
        return "Contacts: " + (", ".join(names) if names else "none")


    def victory_report(self) -> str:
        if self.game.winner is not None:
            winner = victory_name(self.game, self.game.winner.owner)
            kind = self.game.winner.kind.value if self.game.winner.kind is not None else "score"
            return f"Game over: {winner} wins by {kind} on turn {self.game.winner.turn}"
        game = self.game
        owner = game.human_player
        contacts = game.players[owner].contacts
        limit = game.scenario.city_elimination_limit if game.scenario.options.victory_flags & CITY_ELIMINATION else None
        rows = []
        for status in visible_victory_statuses(game, owner):
            name = victory_name(game, status.owner)
            rows.append(f"{name}: area {status.area_percent}%, population {status.population_percent}%, "
                        f"score {status.score}, culture {status.culture}, VP {status.victory_points}, rivals {status.rivals_alive}")
            if limit is not None:
                for member in status.members:
                    if member == owner or member in contacts:
                        civilization = game.scenario.civilizations[member].name
                        rows.append(f"  {civilization} city losses: {game.players[member].cities_lost}/{limit}")
        return "\n".join(rows) if rows else "No living civilizations"

    def autoplay(self, turns: int, interactive_trade: bool = False) -> str:
        if not 1 <= turns <= 10000:
            raise ValueError("Autoplay requires 1–10000 turns")
        reports = 0
        battles = 0
        completed = 0
        messages: list[str] = []
        for _ in range(turns):
            if self.game.game_over:
                break
            turn = self.game.turn
            unit_turns = self.controller.autoplay_human_turn(turn=turn)
            reports += len(unit_turns)
            battles += sum(movement.combat is not None for turn in unit_turns for movement in turn.moves)
            completed += 1
            messages.append(self.advance_to_human(interactive_trade=interactive_trade))
            if interactive_trade and self.controller.ai.pending_trade is not None:
                break
        messages.append(f"Autoplay completed {completed} turns with {reports} unit phases and {battles} human battles")
        messages.append(self.victory_report() if self.game.game_over else self.status())
        return "\n".join(messages)

    def plans(self) -> str:
        grouped: dict[int, list[str]] = {}
        for identifier, plan in self.controller.ai.plans.items():
            unit = next((item for item in self.game.units if item.id == identifier), None)
            if unit is not None:
                grouped.setdefault(unit.owner, []).append(f"{unit.name}#{identifier}: {plan_name(plan)}")
        rows = []
        for owner, plans in sorted(grouped.items()):
            rows.append(f"{self.game.scenario.civilizations[owner].name}: " + ", ".join(plans))
        return "\n".join(rows) if rows else "No persistent AI unit plans"

    def save(self, path: Path) -> None:
        raise ValueError("Saving is unavailable in this console frontend")

    def execute(self, line: str) -> str:
        parts = shlex.split(line)
        if not parts:
            return ""
        command, arguments = parts[0].casefold(), parts[1:]
        if command == "help":
            return HELP
        if command == "status" and not arguments:
            return self.status()
        if command == "units" and not arguments:
            return self.unit_list()
        if command == "cities" and not arguments:
            return self.city_list()
        if command == "plans" and not arguments:
            return self.plans()
        if command == "select" and len(arguments) == 1:
            return self.select(int(arguments[0]))
        if command == "move" and len(arguments) == 2:
            return self.move(int(arguments[0]), int(arguments[1]))
        if command == "attack" and len(arguments) == 2:
            return self.attack(int(arguments[0]), int(arguments[1]))
        if command == "bombard" and len(arguments) == 2:
            controller, bombard_result = self._unit_controls().bombard_state(int(arguments[0]), int(arguments[1]))
            self.controller = controller
            return bombard_result.description
        if command == "rebase" and len(arguments) == 2:
            controls = self._unit_controls()
            rebase_controller, base = controls.rebase_state(int(arguments[0]), int(arguments[1]))
            self.controller = rebase_controller
            return f"Rebased to {base.name}"
        if command == "found":
            return self.found(" ".join(arguments))
        if command == "work":
            return self.work(" ".join(arguments))
        if command in ("explore", "automate") and not arguments:
            controls, message, _ = self._unit_controls().toggle_automation_state(command)
            self.controller = controls.controller
            self._units = controls
            return message
        if command == "upgrade" and not arguments:
            upgraded_controller, message = self._unit_controls().upgrade_state()
            self.controller = upgraded_controller
            return message
        if command == "pillage" and not arguments:
            pillage_controller, message = self._unit_controls().pillage_state()
            self.controller = pillage_controller
            return message
        if command == "join" and not arguments:
            join_controller, city = self._unit_controls().join_city_order()
            self.controller = join_controller
            return f"Joined {city.name}"
        if command == "disband" and not arguments:
            controls = self._unit_controls()
            updated, _ = controls.confirm_disband_state(controls.request_disband())
            self.controller = updated.controller
            self._units = updated
            return "Unit disbanded"
        if command == "transport" and len(arguments) <= 1:
            carrier = int(arguments[0]) if arguments else None
            updated_units, message = self._unit_controls().apply_transport_order_state(carrier)
            self.controller = updated_units.controller
            self._units = updated_units
            return message
        if command == "produce" and arguments:
            return self.produce(int(arguments[0]), " ".join(arguments[1:]))
        if command == "produce-choice" and len(arguments) == 4:
            return self.produce_choice(int(arguments[0]), int(arguments[1]), arguments[2], int(arguments[3]))
        if command == "hurrycost" and len(arguments) == 1:
            return self.hurry_cost_info(int(arguments[0]))
        if command == "hurry" and len(arguments) == 1:
            return self.hurry(int(arguments[0]))
        if command == "citizens" and len(arguments) == 2:
            return self.citizen_choices(int(arguments[0]), int(arguments[1]))
        if command == "citizen" and len(arguments) == 3:
            return self.assign_citizen(int(arguments[0]), int(arguments[1]), int(arguments[2]))
        if command == "cycle-specialist" and len(arguments) == 2:
            return self.cycle_specialist(int(arguments[0]), int(arguments[1]))
        if command == "economy" and not arguments:
            return self.economy_info()
        if command == "economy" and len(arguments) == 2:
            return self.set_economy(int(arguments[0]), int(arguments[1]))
        if command == "government" and not arguments:
            return self.governments()
        if command == "government" and arguments:
            return self.choose_government(" ".join(arguments))
        if command == "revolution" and not arguments:
            revolution_state = start_revolution_state(self.game, self.game.human_player, rng=self.controller.rng)
            self.controller.game = revolution_state[0]
            duration = revolution_state[1]
            return f"Revolution started; anarchy lasts {duration} turns"
        if command == "war" and arguments:
            return self.declare_war(" ".join(arguments))
        if command == "peace" and arguments:
            return self.sign_peace(" ".join(arguments))
        if command == "passage" and arguments:
            return self.grant_passage(" ".join(arguments))
        if command == "contacts" and not arguments:
            return self.contacts_report()
        if command == "victory" and not arguments:
            return self.victory_report()
        if command == "launch" and not arguments:
            controller, victory = self.controller.launch_human_spaceship_state(turn=self.game.turn)
            self.controller = controller
            return f"Spaceship launched by {victory_name(self.game, victory.owner)}"
        if command == "trade" and len(arguments) == 1 and arguments[0] in ("accept", "decline"):
            return self.finish_turn(f"trade {arguments[0]}")
        if command == "auto" and len(arguments) <= 1:
            return self.autoplay(int(arguments[0]) if arguments else 1)
        if command == "map" and len(arguments) == 2:
            return self.text_map(int(arguments[0]), int(arguments[1]))
        if command == "map" and not arguments:
            return self.text_map()
        if command == "fortify" and not arguments:
            unit = self._unit_controls().current()
            if unit is None:
                raise ValueError("Select a unit first")
            controls = self._unit_controls()
            self.controller = controls.fortify_state()
            return f"{unit.name} fortified"
        if command == "skip" and not arguments:
            unit = self._unit_controls().current()
            if unit is None:
                raise ValueError("Select a unit first")
            controls = self._unit_controls()
            self.controller = controls.skip_state()
            return f"{unit.name} skipped"
        if command == "research" and not arguments:
            return self.research_info()
        if command == "research" and arguments:
            return self.choose_research(" ".join(arguments))
        if command == "end" and not arguments:
            return self.finish_turn("end")
        if command == "save" and len(arguments) == 1:
            self.save(Path(arguments[0]))
            return f"Saved {arguments[0]}"
        if command in ("quit", "exit") and not arguments:
            return "quit"
        raise ValueError("Unknown command or wrong arguments; enter help")
