"""Text frontend over the same commands and turn events used by Godot."""
from collections.abc import Iterable
from pathlib import Path
import shlex
from typing import TextIO

from civ3_ai.civilization_ai import AITradePause
from openciv3.cities import City
from openciv3.city_economy import city_food, city_production
from openciv3.corruption import corruption_levels
from openciv3.diplomacy_actions import declare_war
from openciv3.game_state import GameState
from openciv3.government_transition import available_governments, select_government, start_revolution
from openciv3.human_cities import CityRequest, HumanCities
from openciv3.human_economy import HumanEconomy
from openciv3.human_research import HumanResearch
from openciv3.human_units import HumanUnits
from openciv3.savegame import save
from openciv3.turn_controller import HumanTurn, RoundAdvanced, TurnController
from openciv3.unit_movement import MoveResult
from openciv3.units import Unit
from openciv3.victory import victory_name, victory_statuses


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
  found [NAME]           Found a city with the selected settler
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
  victory                Show victory progress and any declared winner
  launch                 Launch a completed spaceship
  end                    End the human turn and process all other players
  save PATH              Save the active human turn as a compressed .c7py file
  help                   Show this command list
  quit                   Exit without saving"""


class ConsoleSession:
    """A testable command interpreter with no graphical-runtime dependency."""

    def __init__(self, controller: TurnController) -> None:
        self.controller = controller
        self.units = HumanUnits(controller)
        self.cities = HumanCities(controller)
        self.research = HumanResearch(controller)
        self.economy = HumanEconomy(controller)

    @property
    def game(self) -> GameState:
        return self.controller.game

    def advance_to_human(self) -> str:
        messages: list[str] = []
        for _ in range(1000):
            event = self.controller.advance()
            if isinstance(event, AITradePause):
                proposer = self.game.scenario.civilizations[event.offer.proposer].name
                messages.append(f"{proposer} proposed a trade; declined in console mode")
                event = self.controller.respond_to_trade(accept=False)
            if isinstance(event, HumanTurn):
                unit = self.units.begin_turn()
                if unit is not None:
                    self.units.selected = unit.id
                messages.append(f"Human turn {event.turn} ready" + (" (defeated observer)" if event.defeated else ""))
                return "\n".join([*messages, self.status()])
            if isinstance(event, RoundAdvanced):
                messages.append(f"Round complete: turn {event.turn}, year {event.year}")
                for report in event.players:
                    if report.owner == self.game.human_player and report.discovery is not None:
                        name = self.game.scenario.rules.technologies[report.discovery].name
                        messages.append(f"Discovered {name}")
                if event.victory is not None:
                    winner = self.game.scenario.civilizations[event.victory.owner].name
                    messages.append(f"Game over: {winner} wins")
                    return "\n".join(messages)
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
            marker = "*" if unit.id == self.units.selected else " "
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
        self.units.selected = identifier
        return f"Selected {unit.name} at ({unit.x},{unit.y})"

    def move(self, x: int, y: int) -> str:
        progress = self.units.move_to(x, y)
        messages = [f"Move: {move.status.name.lower()}" for move in progress.moves]
        if progress.stopped is not None:
            messages.append(f"Stopped: {progress.stopped.status.name.lower()}")
        current = self.units.current()
        if current is not None:
            messages.append(f"{current.name} now at ({current.x},{current.y}), moves {current.movement_remaining:g}")
        return "\n".join(messages) if messages else "No movement performed"

    def research_info(self) -> str:
        player = self.game.players[self.game.human_player]
        lines = [self.status(), "Available: " + ", ".join(
            tech.name for index, tech in enumerate(self.game.scenario.rules.technologies)
            if index in self.research.options(self.research.open()))]
        if player.free_technologies:
            lines.append(f"Free discoveries: {player.free_technologies}; choose one with research NAME")
        return "\n".join(lines)

    def choose_research(self, name: str) -> str:
        request = self.research.open()
        options = self.research.options(request)
        matches = [index for index in options
                   if self.game.scenario.rules.technologies[index].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Technology is not available; use an exact available name")
        self.research.choose(request, matches[0])
        technology = self.game.scenario.rules.technologies[matches[0]].name
        return f"Research target set to {technology}"

    def text_map(self, center_x: int | None = None, center_y: int | None = None) -> str:
        game = self.game
        center: Unit | City | None = self.units.current()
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
                elif self.units.selected is not None and any(unit.id == self.units.selected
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

    def format_move(self, move: MoveResult) -> str:
        text = move.status.name.lower()
        if move.combat is not None:
            text += f"; combat {move.combat.outcome.name.lower()} in {move.combat.rounds} rounds"
            if move.combat.promotion is not None:
                text += f"; promoted to {move.combat.promotion.rank}"
        return text

    def attack(self, x: int, y: int) -> str:
        request = self.units.request_war_move(x, y)
        result = self.units.confirm_war_move(request) if request is not None else self.units.move_step(x, y)
        return self.format_move(result)

    def found(self, name: str = "") -> str:
        request = self.units.request_founding()
        city = self.units.confirm_founding(request, name or request.suggested_name)
        return f"Founded {city.name} at ({city.x},{city.y})"

    def work(self, name: str) -> str:
        choices = self.units.worker_choices()
        if not name:
            return "Available jobs: " + (", ".join(choice.name for choice in choices) or "none")
        matches = [choice for choice in choices if choice.name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Job unavailable; use an exact name from: " + ", ".join(choice.name for choice in choices))
        completion = self.units.work(matches[0].job)
        return matches[0].name + (" completed" if completion is not None else " started")

    def produce(self, identifier: int, name: str = "") -> str:
        request = CityRequest(identifier, self.game.turn)
        city = self.cities.city(request)
        options = self.cities.options(request)
        if not name:
            return f"{city.name} production options:\n" + "\n".join(self.cities.production_labels(request, options))
        matches = [option for option in options if option.name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Production is unavailable; use an exact option name")
        self.cities.choose(request, matches[0])
        return f"{city.name} produces {matches[0].name}"

    def hurry(self, identifier: int) -> str:
        request = CityRequest(identifier, self.game.turn)
        quote = self.cities.hurry_cost(request)
        self.cities.hurry(request, quote)
        cost = f"{quote.gold} gold" if quote.gold else f"{quote.population} population"
        return f"Hurried production for {cost}"

    def economy_info(self) -> str:
        request = self.economy.open()
        forecast = self.economy.forecast(request)
        player = self.game.players[self.game.human_player]
        return (f"Science {player.science_rate}/10, luxury {player.luxury_rate}/10, tax {player.tax_rate}/10 | "
                f"Forecast {forecast.net_gold:+d} gold, {forecast.beakers:+d} science")

    def set_economy(self, science: int, luxury: int) -> str:
        self.economy.apply(self.economy.open(), science, luxury)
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
        select_government(self.game, self.game.human_player, matches[0])
        return self.governments()

    def declare_war(self, name: str) -> str:
        matches = [player.civilization for player in self.game.players
                   if not player.barbarian and self.game.scenario.civilizations[player.civilization].name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Unknown civilization")
        declaration = declare_war(self.game, self.game.human_player, matches[0], rng=self.controller.rng)
        return f"Declared war on {name}; contact refused until turn {declaration.refuse_contact_until_turn}"

    def victory_report(self) -> str:
        if self.game.winner is not None:
            winner = victory_name(self.game, self.game.winner.owner)
            kind = self.game.winner.kind.value if self.game.winner.kind is not None else "score"
            return f"Game over: {winner} wins by {kind} on turn {self.game.winner.turn}"
        rows = []
        for status in victory_statuses(self.game):
            name = victory_name(self.game, status.owner)
            rows.append(f"{name}: area {status.area_percent}%, population {status.population_percent}%, "
                        f"score {status.score}, culture {status.culture}, VP {status.victory_points}, rivals {status.rivals_alive}")
        return "\n".join(rows) if rows else "No living civilizations"

    def autoplay(self, turns: int) -> str:
        if not 1 <= turns <= 10000:
            raise ValueError("Autoplay requires 1–10000 turns")
        reports = 0
        battles = 0
        completed = 0
        messages: list[str] = []
        for _ in range(turns):
            if self.game.game_over:
                break
            unit_turns = self.controller.autoplay_human_turn(turn=self.game.turn)
            reports += len(unit_turns)
            battles += sum(move.combat is not None for turn in unit_turns for move in turn.moves)
            completed += 1
            messages.append(self.advance_to_human())
        messages.append(f"Autoplay completed {completed} turns with {reports} unit phases and {battles} human battles")
        messages.append(self.victory_report() if self.game.game_over else self.status())
        return "\n".join(messages)

    def plans(self) -> str:
        grouped: dict[int, list[str]] = {}
        for identifier, plan in self.controller.ai.plans.items():
            unit = next((item for item in self.game.units if item.id == identifier), None)
            if unit is not None:
                grouped.setdefault(unit.owner, []).append(f"{unit.name}#{identifier}: {type(plan).__name__}")
        rows = []
        for owner, plans in sorted(grouped.items()):
            rows.append(f"{self.game.scenario.civilizations[owner].name}: " + ", ".join(plans))
        return "\n".join(rows) if rows else "No persistent AI unit plans"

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
            bombard_result = self.units.bombard(int(arguments[0]), int(arguments[1]))
            return bombard_result.description
        if command == "rebase" and len(arguments) == 2:
            base = self.units.rebase(int(arguments[0]), int(arguments[1]))
            return f"Rebased to {base.name}"
        if command == "found":
            return self.found(" ".join(arguments))
        if command == "work":
            return self.work(" ".join(arguments))
        if command == "explore" and not arguments:
            return self.units.toggle_exploration()
        if command == "automate" and not arguments:
            return self.units.toggle_worker_automation()
        if command == "upgrade" and not arguments:
            return self.units.upgrade()
        if command == "pillage" and not arguments:
            return self.units.pillage()
        if command == "join" and not arguments:
            city = self.units.join_city()
            return f"Joined {city.name}"
        if command == "disband" and not arguments:
            self.units.confirm_disband(self.units.request_disband())
            return "Unit disbanded"
        if command == "transport" and len(arguments) <= 1:
            carrier = int(arguments[0]) if arguments else None
            return self.units.apply_transport_order(carrier)
        if command == "produce" and arguments:
            return self.produce(int(arguments[0]), " ".join(arguments[1:]))
        if command == "hurry" and len(arguments) == 1:
            return self.hurry(int(arguments[0]))
        if command == "economy" and not arguments:
            return self.economy_info()
        if command == "economy" and len(arguments) == 2:
            return self.set_economy(int(arguments[0]), int(arguments[1]))
        if command == "government" and not arguments:
            return self.governments()
        if command == "government" and arguments:
            return self.choose_government(" ".join(arguments))
        if command == "revolution" and not arguments:
            duration = start_revolution(self.game, self.game.human_player, rng=self.controller.rng)
            return f"Revolution started; anarchy lasts {duration} turns"
        if command == "war" and arguments:
            return self.declare_war(" ".join(arguments))
        if command == "victory" and not arguments:
            return self.victory_report()
        if command == "launch" and not arguments:
            victory = self.controller.launch_human_spaceship(turn=self.game.turn)
            return f"Spaceship launched by {victory_name(self.game, victory.owner)}"
        if command == "auto" and len(arguments) <= 1:
            return self.autoplay(int(arguments[0]) if arguments else 1)
        if command == "map" and len(arguments) in (0, 2):
            return self.text_map(*(int(value) for value in arguments))
        if command == "fortify" and not arguments:
            unit = self.units.current()
            if unit is None:
                raise ValueError("Select a unit first")
            self.units.fortify()
            return f"{unit.name} fortified"
        if command == "skip" and not arguments:
            unit = self.units.current()
            if unit is None:
                raise ValueError("Select a unit first")
            self.units.skip()
            return f"{unit.name} skipped"
        if command == "research" and not arguments:
            return self.research_info()
        if command == "research" and arguments:
            return self.choose_research(" ".join(arguments))
        if command == "end" and not arguments:
            self.controller.end_human_turn(turn=self.game.turn)
            return self.advance_to_human()
        if command == "save" and len(arguments) == 1:
            save(self.controller, Path(arguments[0]))
            return f"Saved {arguments[0]}"
        if command in ("quit", "exit") and not arguments:
            return "quit"
        raise ValueError("Unknown command or wrong arguments; enter help")

    def run(self, source: TextIO, output: TextIO, *, initial: Iterable[str] = (), interactive: bool = True) -> None:
        output.write(self.advance_to_human() + "\n" + HELP + "\n")
        output.flush()

        def process(line: str) -> bool:
            try:
                result = self.execute(line)
            except (ValueError, OSError) as error:
                result = f"Error: {error}"
            output.write(result + "\n")
            output.flush()
            return result == "quit"

        for line in initial:
            output.write(f"civ3> {line}\n")
            if process(line):
                return
        if not interactive:
            return
        while True:
            output.write("civ3> ")
            output.flush()
            line = source.readline()
            if not line:
                return
            if process(line):
                return
