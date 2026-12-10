"""Native campaign using packaged rules and the complete game engine."""
from dataclasses import replace
from pathlib import Path
from random import Random

from civ3_ai.civilization_ai import AITradePause
from openciv3.city_economy import city_food, city_production
from openciv3.city_founding import found_city_state
from openciv3.corruption import corruption_levels
from openciv3.game_state import GameState
from openciv3.json_io import read_object
from openciv3.json_rules import decode_standalone_scenario
from openciv3.standalone import standalone_ruleset
from openciv3.turn_controller import HumanTurn, RoundAdvanced, TurnController


TURNS: int = 10


def advance_to_human(controller: TurnController) -> TurnController:
    controller = replace(controller)
    for _ in range(10):
        event = controller.advance()
        if isinstance(event, AITradePause):
            event = controller.respond_to_trade(accept=False, remember_decline=False)
        if isinstance(event, HumanTurn):
            print("Human turn " + str(event.turn) + " ready")
            return controller
        if isinstance(event, RoundAdvanced):
            print("Round complete: turn " + str(event.turn) + ", year " + str(event.year))
            for report in event.players:
                if report.owner == controller.game.human_player and report.discovery is not None:
                    print("Discovered " + controller.game.scenario.rules.technologies[report.discovery].name)
    raise RuntimeError("Turn processing exceeded its phase budget")


def main() -> int:
    rules_path = Path("GameModes/civ3/ruleset.json")
    definition, sizes = decode_standalone_scenario(standalone_ruleset(read_object(rules_path)), rules_path)
    definition.world_size = sizes[0]
    definition.selected_civilization = definition.playable[0].name
    definition.selected_difficulty = definition.difficulties[0].name
    game = GameState.from_scenario(definition)
    controller = TurnController(game, Random(game.seed))
    controller = advance_to_human(controller)
    for unit in game.units:
        print("Start unit " + str(unit.id) + ": " + unit.name + " at " + str(unit.x) + "," + str(unit.y)
              + ", movement " + str(unit.movement_remaining) + ", fortified " + ("yes" if unit.fortified else "no"))
    game, founded = found_city_state(game, game.units[0], "Rome", rng=controller.rng)
    technology = next(index for index, item in enumerate(game.scenario.rules.technologies) if item.name == "Pottery")
    game.players[game.human_player].researching = technology
    game.players[game.human_player].science_rate = 10
    game.players[game.human_player].tax_rate = 0
    controller.game = game
    print("Founded " + founded.name + "; researching Pottery")
    for _ in range(TURNS):
        if game.game_over:
            break
        controller.autoplay_human_turn(turn=game.turn)
        if game.turn == 0 and controller.ai.last_game is not None:
            for unit in controller.ai.last_game.units:
                print("After AI " + str(unit.id) + ": " + str(unit.x) + "," + str(unit.y))
                if unit.settler_mission is not None and unit.settler_mission.destination is not None:
                    print("Destination " + str(unit.settler_mission.destination[0]) + "," + str(unit.settler_mission.destination[1]))
        controller = advance_to_human(controller)
        if game.turn == 0:
            for unit in controller.game.units:
                print("After round " + str(unit.id) + ": " + str(unit.x) + "," + str(unit.y))
                if unit.settler_mission is not None and unit.settler_mission.destination is not None:
                    print("Destination " + str(unit.settler_mission.destination[0]) + "," + str(unit.settler_mission.destination[1]))
        game = controller.game
    player = game.players[game.human_player]
    print("Turn: " + str(game.turn))
    print("Civilization: " + game.scenario.civilizations[player.civilization].name)
    print("Treasury: " + str(player.gold))
    print("Research beakers: " + str(player.beakers) + ", turns: " + str(player.turns_researched)
          + ", science: " + str(player.science_rate))
    if player.researching is not None:
        print("Research target: " + game.scenario.rules.technologies[player.researching].name)
    print("Known technologies: " + str(len(player.known_technologies)))
    print("Units: " + str(len(game.units)))
    print("Cities: " + str(len(game.cities)))
    corruption = corruption_levels(game)
    for city in game.cities:
        if city.owner == game.human_player:
            food = city_food(game, city)
            production = city_production(game, city, corruption[city.id])
            print(city.name + ": population " + str(city.size) + ", food " + str(food.surplus)
                  + ", shields " + str(production.useful))
            print("Food stored: " + str(city.food_stored) + ", owned tiles: " + str(len(game.ownership)))
            for resident in city.residents:
                if resident.tile_worked is not None:
                    print("Worked tile: " + str(resident.tile_worked[0]) + "," + str(resident.tile_worked[1]))
    return 0


if __name__ == "__main__":
    main()
